"""Optional OSM viewport; network/cache work never runs on Tk or acquisition threads."""
from collections import OrderedDict
import math
import os
from pathlib import Path
import queue
import struct
import threading
import time
import tkinter as tk
from tkinter import ttk
from urllib.request import Request, urlopen
import webbrowser


def tile_position(lat, lon, zoom):
    lat = max(-85.05112878, min(85.05112878, lat))
    n = 2**zoom
    return (lon+180)/360*n, (1-math.asinh(math.tan(math.radians(lat)))/math.pi)/2*n


def fetch_tiles(jobs, results, active, closed):
    while not closed.is_set():
        try:
            generation, keys, cancelled, cache = jobs.get(timeout=.2)
        except queue.Empty:
            continue
        for key in keys:
            if not active.is_set() or closed.is_set() or cancelled.is_set():
                break
            try:
                path = cache/('%d-%d-%d.png' % key)
                cached = path.exists() and time.time()-path.stat().st_mtime < 7*86400
                if cached:
                    data = path.read_bytes()
                else:
                    request = Request('https://tile.openstreetmap.org/%d/%d/%d.png' % key,
                                      headers={'User-Agent': 'TrackSenseResearchRecorder/1.0'})
                    with urlopen(request, timeout=3) as response:
                        data = response.read(1_000_001)
                if (len(data) < 24 or len(data) > 1_000_000 or
                        not data.startswith(b'\x89PNG\r\n\x1a\n') or
                        struct.unpack('>II', data[16:24]) != (256, 256)):
                    raise ValueError('Invalid 256×256 PNG map tile')
                if not cached:
                    cache.mkdir(parents=True, exist_ok=True)
                    temporary = path.with_suffix('.tmp')
                    temporary.write_bytes(data)
                    temporary.replace(path)
                result = (generation, key, data)
            except Exception:
                result = (generation, key, None)
            while not closed.is_set():
                try:
                    results.put(result, timeout=.2)
                    break
                except queue.Full:
                    if not active.is_set():
                        break
            if result[2] is None:
                break


class LocationMap(ttk.Frame):
    def __init__(self, parent):
        super().__init__(parent)
        self.active = threading.Event()
        self.closed = threading.Event()
        self.jobs = queue.Queue(maxsize=1)
        self.results = queue.Queue(maxsize=32)
        self.generation = 0
        self.cancelled = threading.Event()
        self.images = OrderedDict()
        self.requested = set()
        self.zoom = 16
        self.center = self.position = None
        self.follow = True
        self.valid = False
        self.failed = False
        self.pending_since = None
        self.last_view = None
        self.drag = None
        self.thread = None
        self.cache = Path(os.environ.get('LOCALAPPDATA', Path.home()/'.cache'))/'TrackSense'/'tiles'
        tools = ttk.Frame(self)
        tools.pack(fill='x', pady=(0, 6))
        ttk.Button(tools, text='+', width=3, command=lambda: self.change_zoom(1)).pack(side='left')
        ttk.Button(tools, text='−', width=3, command=lambda: self.change_zoom(-1)).pack(side='left', padx=4)
        ttk.Button(tools, text='Center on vehicle', command=self.recenter).pack(side='left')
        ttk.Button(tools, text='Retry map', command=self.retry).pack(side='left', padx=6)
        self.status = tk.StringVar(value='Map loads only while this tab is visible. GPS does not need internet.')
        ttk.Label(tools, textvariable=self.status).pack(side='left', padx=8)
        self.canvas = tk.Canvas(self, background='#eaf0f5', highlightthickness=0)
        self.canvas.pack(fill='both', expand=True)
        self.canvas.bind('<ButtonPress-1>', self.start_drag)
        self.canvas.bind('<B1-Motion>', self.move_drag)
        self.canvas.bind('<Configure>', lambda _: self.redraw())
        credit = ttk.Label(self, text='© OpenStreetMap contributors · online tiles disclose the viewed area', cursor='hand2')
        credit.pack(anchor='e', pady=4)
        credit.bind('<Button-1>', lambda _: webbrowser.open('https://www.openstreetmap.org/copyright'))
        self.scheduler = self.winfo_toplevel()
        self.after_id = self.scheduler.after(200, self.poll)

    def set_active(self, active):
        if active:
            self.active.set()
            if self.thread is None:
                self.thread = threading.Thread(target=fetch_tiles, args=(self.jobs, self.results, self.active, self.closed),
                                               daemon=True, name='tracksense-map')
                self.thread.start()
            self.redraw()
        else:
            self.active.clear()
            self.generation += 1
            self.cancelled.set()
            self.cancelled = threading.Event()
            self.requested.clear()
            self.last_view = None
            self.pending_since = None

    def update_fix(self, gps, valid):
        self.valid = bool(valid)
        if valid:
            self.position = (gps['lat'], gps['lon'])
            if self.follow:
                self.center = self.position
        if self.active.is_set():
            self.redraw()

    def clear(self):
        self.position = self.center = None
        self.valid = False
        self.last_view = None
        self.pending_since = None
        self.generation += 1
        self.cancelled.set()
        self.cancelled = threading.Event()
        self.requested.clear()
        self.canvas.delete('all')
        self.status.set('Waiting for a valid GPS fix')

    def retry(self):
        self.failed = False
        self.pending_since = None
        self.last_view = None
        self.requested.clear()
        self.redraw()

    def recenter(self):
        self.follow = True
        self.center = self.position
        self.redraw()

    def change_zoom(self, delta):
        self.zoom = max(2, min(19, self.zoom+delta))
        self.redraw()

    def start_drag(self, event):
        if self.center:
            self.drag = (event.x, event.y, *tile_position(*self.center, self.zoom))

    def move_drag(self, event):
        if not self.drag:
            return
        self.follow = False
        x, y, cx, cy = self.drag
        tx, ty = cx-(event.x-x)/256, cy-(event.y-y)/256
        n = 2**self.zoom
        self.center = (math.degrees(math.atan(math.sinh(math.pi*(1-2*max(0,min(n,ty))/n)))),
                       (tx/n*360+180)%360-180)
        self.redraw()

    def redraw(self):
        if not self.active.is_set() or self.closed.is_set():
            return
        c = self.canvas
        c.delete('all')
        if not self.center or self.failed:
            if self.failed and self.position:
                message = (f"Map tiles offline (no Wi-Fi) · GPS live at {self.position[0]:.6f}, {self.position[1]:.6f}. "
                           "Confirm IMU + GPS and recording work normally without a map.")
            else:
                message = ('Map unavailable / offline. GPS and recording continue. Use Retry map.' if self.failed
                           else 'Waiting for GPS coordinates. Recording does not need a map.')
            self.status.set(message)
            c.create_text(max(c.winfo_width(), 400)/2, max(c.winfo_height(), 200)/2,
                          text=message, width=460, fill='#536174')
            return
        width, height = max(c.winfo_width(), 1), max(c.winfo_height(), 1)
        cx, cy = tile_position(*self.center, self.zoom)
        origin_x, origin_y = cx*256-width/2, cy*256-height/2
        needed, visible_keys = [], []
        for x in range(math.floor(origin_x/256), math.floor((origin_x+width)/256)+1):
            for y in range(math.floor(origin_y/256), math.floor((origin_y+height)/256)+1):
                if not 0 <= y < 2**self.zoom:
                    continue
                key = (self.zoom, x%(2**self.zoom), y)
                visible_keys.append(key)
                if key in self.images:
                    c.create_image(x*256-origin_x, y*256-origin_y, image=self.images[key], anchor='nw')
                else:
                    needed.append(key)
        view = (self.zoom, tuple(visible_keys))
        if view != self.last_view:
            self.last_view = view
            self.generation += 1
            self.cancelled.set()
            self.cancelled = threading.Event()
            self.requested.clear()
        fresh = [key for key in needed if key not in self.requested]
        if fresh:
            if self.pending_since is None:
                self.pending_since = time.monotonic()
            try:
                self.jobs.get_nowait()
            except queue.Empty:
                pass
            # Include all missing viewport tiles if replacing an unstarted request.
            self.jobs.put_nowait((self.generation, needed, self.cancelled, self.cache))
            self.requested.update(needed)
        if not needed:
            self.pending_since = None
        if self.position:
            px, py = tile_position(*self.position, self.zoom)
            x, y = px*256-origin_x, py*256-origin_y
            c.create_oval(x-8, y-8, x+8, y+8, fill='#185cbd' if self.valid else '#8a94a2', outline='white', width=3)
            c.create_text(x, y-20, text='Current GPS' if self.valid else 'Last known · stale', fill='#19283b')
        self.status.set('Loading map…' if needed else ('Live GPS · drag to pan' if self.valid else 'Last known location · GPS unavailable'))

    def poll(self):
        dirty = False
        for _ in range(24):
            try:
                generation, key, data = self.results.get_nowait()
            except queue.Empty:
                break
            if generation != self.generation:
                continue
            self.pending_since = time.monotonic()
            if data is None:
                self.failed = True
            else:
                try:
                    self.images[key] = tk.PhotoImage(master=self, data=data)
                    self.images.move_to_end(key)
                    while len(self.images) > 128:
                        self.images.popitem(last=False)
                except tk.TclError:
                    self.failed = True
            dirty = True
        if self.active.is_set() and self.pending_since is not None and time.monotonic()-self.pending_since > 5:
            # DNS can outlive a socket timeout; stop waiting in the UI as well.
            self.failed = True
            self.pending_since = None
            self.generation += 1
            self.cancelled.set()
            self.cancelled = threading.Event()
            dirty = True
        if dirty:
            self.redraw()
        if not self.closed.is_set():
            self.after_id = self.scheduler.after(200, self.poll)

    def close(self):
        if self.closed.is_set():
            return
        self.closed.set()
        self.active.clear()
        self.scheduler.after_cancel(self.after_id)

    def destroy(self):
        self.close()
        super().destroy()
