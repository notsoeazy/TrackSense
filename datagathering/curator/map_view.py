"""Offline-safe OpenStreetMap viewer for TrackSense run tracks and window locations."""
from __future__ import annotations

from collections import OrderedDict
import math
import os
from pathlib import Path
import queue
import sys
import threading
import time
import tkinter as tk
from tkinter import ttk
import webbrowser

LAPTOP_DIR = Path(__file__).resolve().parents[1] / "laptop"
if str(LAPTOP_DIR) not in sys.path:
    sys.path.insert(0, str(LAPTOP_DIR))

from location_map import fetch_tiles, tile_position  # noqa: E402

CLASS_COLORS = {
    "pothole": "#d62828",
    "speed_bump": "#e86f00",
    "bad_road": "#b07d00",
    "normal": "#2a9d8f",
}


class TrackMapView(ttk.Frame):
    """Displays a run's GPS polyline, window pins, and the currently selected window."""

    def __init__(self, parent):
        super().__init__(parent)
        self.active = threading.Event()
        self.closed = threading.Event()
        self.jobs: queue.Queue = queue.Queue(maxsize=1)
        self.results: queue.Queue = queue.Queue(maxsize=32)
        self.generation = 0
        self.cancelled = threading.Event()
        self.images: OrderedDict = OrderedDict()
        self.requested: set = set()
        self.zoom = 16
        self.center: tuple[float, float] | None = None
        self.track: list[tuple[float, float]] = []
        self.markers: list[dict] = []
        self.selected: dict | None = None
        self.failed = False
        self.pending_since: float | None = None
        self.last_view = None
        self.drag = None
        self.thread: threading.Thread | None = None
        self.cache = Path(os.environ.get("LOCALAPPDATA", Path.home() / ".cache")) / "TrackSense" / "tiles"

        tools = ttk.Frame(self)
        tools.pack(fill="x", pady=(0, 6))
        ttk.Button(tools, text="+", width=3, command=lambda: self.change_zoom(1)).pack(side="left")
        ttk.Button(tools, text="−", width=3, command=lambda: self.change_zoom(-1)).pack(side="left", padx=4)
        ttk.Button(tools, text="Center on selected", command=self.center_on_selected).pack(side="left", padx=(0, 4))
        ttk.Button(tools, text="Fit run track", command=self.fit_track).pack(side="left", padx=(0, 4))
        ttk.Button(tools, text="Retry map", command=self.retry).pack(side="left", padx=(0, 8))
        self.status = tk.StringVar(value="Select a run and window to inspect its GPS location.")
        ttk.Label(tools, textvariable=self.status).pack(side="left", padx=4)

        self.detail_text = tk.StringVar(value="Selected window: —")
        ttk.Label(self, textvariable=self.detail_text, font=("Consolas", 10)).pack(anchor="w", pady=(0, 4))

        self.canvas = tk.Canvas(self, background="#eaf0f5", highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<ButtonPress-1>", self.start_drag)
        self.canvas.bind("<B1-Motion>", self.move_drag)
        self.canvas.bind("<Configure>", lambda _: self.redraw())

        footer = ttk.Frame(self)
        footer.pack(fill="x", pady=(4, 0))
        ttk.Label(
            footer,
            text="Pins: Red = Pothole · Orange = Speed Bump · Amber = Bad Road · Teal = Normal Road · Blue halo = Selected",
            style="Muted.TLabel",
        ).pack(side="left")
        credit = ttk.Label(footer, text="© OpenStreetMap contributors", cursor="hand2")
        credit.pack(side="right")
        credit.bind("<Button-1>", lambda _: webbrowser.open("https://www.openstreetmap.org/copyright"))

        self.scheduler = self.winfo_toplevel()
        self.after_id = self.scheduler.after(200, self.poll)

    def set_active(self, active: bool):
        if active:
            self.active.set()
            if self.thread is None:
                self.thread = threading.Thread(
                    target=fetch_tiles,
                    args=(self.jobs, self.results, self.active, self.closed),
                    daemon=True,
                    name="tracksense-curator-map",
                )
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

    def set_run_track(self, track_points: list[tuple[float, float]], markers: list[dict]):
        self.track = list(track_points)
        self.markers = [m for m in markers if m.get("latitude") is not None and m.get("longitude") is not None]
        self.selected = None
        self.detail_text.set("Selected window: —")
        self.fit_track()

    def set_selected_window(self, window: dict | None, *, recenter: bool = True):
        self.selected = window
        if window and window.get("latitude") is not None and window.get("longitude") is not None:
            spd = window.get("mean_speed_kmh")
            spd_str = f"{spd:.1f} km/h ({window.get('speed_band', '')})" if spd is not None else "no GPS speed"
            self.detail_text.set(
                f"{window['window_id']} · {window['domain'].upper()} · {window['label'].replace('_', ' ')} · "
                f"lat {window['latitude']:.6f}, lon {window['longitude']:.6f} · speed {spd_str}"
            )
            if recenter:
                self.center = (float(window["latitude"]), float(window["longitude"]))
        elif window:
            self.detail_text.set(
                f"{window['window_id']} · {window['domain'].upper()} · {window['label'].replace('_', ' ')} · "
                f"No valid GPS coordinates for this window"
            )
        else:
            self.detail_text.set("Selected window: —")
        if self.active.is_set():
            self.redraw()

    def center_on_selected(self):
        if self.selected and self.selected.get("latitude") is not None and self.selected.get("longitude") is not None:
            self.center = (float(self.selected["latitude"]), float(self.selected["longitude"]))
            self.redraw()

    def fit_track(self):
        if not self.track:
            self.center = None
            self.redraw()
            return
        lats = [p[0] for p in self.track]
        lons = [p[1] for p in self.track]
        self.center = ((min(lats) + max(lats)) / 2.0, (min(lons) + max(lons)) / 2.0)
        span = max(max(lats) - min(lats), max(lons) - min(lons), 1e-4)
        self.zoom = max(12, min(17, int(round(math.log2(0.45 / span)))))
        self.redraw()

    def retry(self):
        self.failed = False
        self.pending_since = None
        self.last_view = None
        self.requested.clear()
        self.redraw()

    def change_zoom(self, delta: int):
        self.zoom = max(2, min(19, self.zoom + delta))
        self.redraw()

    def start_drag(self, event):
        if self.center:
            self.drag = (event.x, event.y, *tile_position(*self.center, self.zoom))

    def move_drag(self, event):
        if not self.drag:
            return
        x, y, cx, cy = self.drag
        tx = cx - (event.x - x) / 256
        ty = cy - (event.y - y) / 256
        n = 2 ** self.zoom
        self.center = (
            math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * max(0, min(n, ty)) / n)))),
            (tx / n * 360 + 180) % 360 - 180,
        )
        self.redraw()

    def redraw(self):
        if not self.active.is_set() or self.closed.is_set():
            return
        c = self.canvas
        c.delete("all")
        width, height = max(c.winfo_width(), 400), max(c.winfo_height(), 200)
        if not self.center:
            self.status.set("No GPS coordinates available in this run.")
            c.create_text(width / 2, height / 2, text="No GPS coordinates in this run.", fill="#536174")
            return

        cx, cy = tile_position(*self.center, self.zoom)
        origin_x, origin_y = cx * 256 - width / 2, cy * 256 - height / 2

        needed = []
        visible_keys = []
        if not self.failed:
            for x in range(math.floor(origin_x / 256), math.floor((origin_x + width) / 256) + 1):
                for y in range(math.floor(origin_y / 256), math.floor((origin_y + height) / 256) + 1):
                    if not 0 <= y < 2 ** self.zoom:
                        continue
                    key = (self.zoom, x % (2 ** self.zoom), y)
                    visible_keys.append(key)
                    if key in self.images:
                        c.create_image(x * 256 - origin_x, y * 256 - origin_y, image=self.images[key], anchor="nw")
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
                self.jobs.put_nowait((self.generation, needed, self.cancelled, self.cache))
                self.requested.update(needed)
            if not needed:
                self.pending_since = None

        def to_px(lat: float, lon: float) -> tuple[float, float]:
            tx, ty = tile_position(lat, lon, self.zoom)
            return tx * 256 - origin_x, ty * 256 - origin_y

        # Draw run GPS polyline.
        if len(self.track) >= 2:
            coords = []
            for lat, lon in self.track:
                coords.extend(to_px(lat, lon))
            c.create_line(*coords, fill="#185cbd", width=3, smooth=False)

        # Draw window markers (non-selected first).
        sel_id = self.selected.get("window_id") if self.selected else None
        for m in self.markers:
            if m.get("window_id") == sel_id:
                continue
            x, y = to_px(float(m["latitude"]), float(m["longitude"]))
            color = CLASS_COLORS.get(m.get("label", ""), "#536174")
            r = 5 if m.get("source_kind") == "point" else 3
            outline = "#ffffff" if m.get("status") == "approved" else "#19283b"
            c.create_oval(x - r, y - r, x + r, y + r, fill=color, outline=outline, width=1.5)

        # Draw selected window prominently on top.
        if self.selected and self.selected.get("latitude") is not None and self.selected.get("longitude") is not None:
            sx, sy = to_px(float(self.selected["latitude"]), float(self.selected["longitude"]))
            color = CLASS_COLORS.get(self.selected.get("label", ""), "#185cbd")
            c.create_oval(sx - 13, sy - 13, sx + 13, sy + 13, outline="#185cbd", width=3)
            c.create_oval(sx - 7, sy - 7, sx + 7, sy + 7, fill=color, outline="#ffffff", width=2)
            spd = self.selected.get("mean_speed_kmh")
            spd_tag = f" · {spd:.1f} km/h" if spd is not None else ""
            c.create_text(
                sx, sy - 22,
                text=f"{self.selected['label'].replace('_', ' ').title()}{spd_tag}",
                fill="#19283b",
                font=("Segoe UI", 9, "bold"),
            )

        if self.failed:
            self.status.set("Offline basemap unavailable — showing GPS track & pins (click Retry map when online)")
        elif needed:
            self.status.set("Loading map tiles…")
        else:
            self.status.set(f"Zoom {self.zoom} · {len(self.markers)} geotagged windows · drag to pan")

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
        if self.active.is_set() and self.pending_since is not None and time.monotonic() - self.pending_since > 5:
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
