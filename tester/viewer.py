"""TrackSense 3D orientation tester; CPU-rendered perspective view using Tkinter."""
import copy
import math
from pathlib import Path
import queue
import tkinter as tk
from tkinter import filedialog, ttk

from geometry import Camera, rotate
from stream import ViewerWorker

CORNERS = [(x, y, z) for z in (-.12, .12) for y in (-.65, .65) for x in (-1.1, 1.1)]
FACES = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1),
         (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
AXES = ((1., 0., 0.), (0., 1., 0.), (0., 0., 1.))
COLORS = ('#f06464', '#58cc91', '#6ca9ff')
ANCHORS = ((-2.2, 0., .3), (2.2, 0., .3))
SCENE_UNITS_PER_METRE = 3.


class Scene(tk.Canvas):
    def __init__(self, parent):
        super().__init__(parent, background='#101b2d', highlightthickness=0, takefocus=True)
        self.camera = Camera()
        self.sensors = [None, None]
        self.drag = None
        self.acceleration_visible = True
        self.visible = 'Both'
        self.bind('<Configure>', lambda _e: self.draw())
        for button in (1, 2, 3):
            self.bind(f'<ButtonPress-{button}>', lambda e, b=button: self.begin_drag(e, b))
            self.bind(f'<B{button}-Motion>', self.move_drag)
            self.bind(f'<ButtonRelease-{button}>', lambda _e: setattr(self, 'drag', None))
        self.bind('<MouseWheel>', lambda e: self.wheel(e.delta/120))
        self.bind('<Button-4>', lambda _e: self.wheel(1))
        self.bind('<Button-5>', lambda _e: self.wheel(-1))
        self.bind('<Left>', lambda _e: self.orbit(-15, 0))
        self.bind('<Right>', lambda _e: self.orbit(15, 0))
        self.bind('<Up>', lambda _e: self.orbit(0, -15))
        self.bind('<Down>', lambda _e: self.orbit(0, 15))
        self.bind('<Shift-Left>', lambda _e: self.pan(-25, 0))
        self.bind('<Shift-Right>', lambda _e: self.pan(25, 0))
        self.bind('<Shift-Up>', lambda _e: self.pan(0, -25))
        self.bind('<Shift-Down>', lambda _e: self.pan(0, 25))
        self.bind('<plus>', lambda _e: self.wheel(1))
        self.bind('<equal>', lambda _e: self.wheel(1))
        self.bind('<minus>', lambda _e: self.wheel(-1))
        self.bind('<h>', lambda _e: self.home())

    def begin_drag(self, event, button):
        self.focus_set()
        self.drag = (event.x, event.y, button)

    def move_drag(self, event):
        if self.drag is None:
            return
        x, y, button = self.drag
        dx, dy = event.x-x, event.y-y
        if button in (2, 3) or event.state & 0x0001:
            self.camera.pan(dx, dy, self.winfo_height())
        else:
            self.camera.orbit(dx, dy)
        self.drag = (event.x, event.y, button)
        self.draw()

    def orbit(self, dx, dy):
        self.camera.orbit(dx, dy)
        self.draw()

    def pan(self, dx, dy):
        self.camera.pan(dx, dy, self.winfo_height())
        self.draw()

    def wheel(self, steps):
        self.camera.zoom(steps)
        self.draw()

    def select(self, name):
        self.visible = name
        self.home()

    def home(self):
        self.camera.home()
        if self.visible != 'Both':
            self.camera.target = self.sensor_center(0 if self.visible == 'Left' else 1)
            self.camera.distance = 6.5
        else:
            centers = [self.sensor_center(i) for i in range(2)]
            self.camera.target = [(a+b)/2-origin for a, b, origin in zip(*centers, (0., 0., .3))]
            radius = math.dist(*centers)/2+1.35
            self.camera.distance = max(11., radius/math.sin(math.radians(20)))
        self.draw()

    def sensor_center(self, index):
        sensor = self.sensors[index]
        position = sensor.get('position_m', [0., 0., 0.]) if sensor else [0., 0., 0.]
        return [a+SCENE_UNITS_PER_METRE*b for a, b in zip(ANCHORS[index], position)]

    def axis(self, name):
        self.camera.axis(name)
        self.draw()

    def project(self, point):
        return self.camera.project(point, self.winfo_width(), self.winfo_height())

    def line(self, a, b, *, color, width=1, arrow=False, label=None, tags=()):
        p, q = self.project(a), self.project(b)
        if p is None or q is None:
            return
        self.create_line(*p[:2], *q[:2], fill=color, width=width,
                         arrow='last' if arrow else 'none', tags=tags)
        if label:
            self.create_text(q[0]+7, q[1]-8, text=label, fill=color, anchor='w', tags=tags)

    def draw(self):
        self.delete('all')
        w, h = self.winfo_width(), self.winfo_height()
        if w < 2 or h < 2:
            return
        for i in range(-6, 7):
            self.line((i, -6, -.35), (i, 6, -.35), color='#233449')
            self.line((-6, i, -.35), (6, i, -.35), color='#233449')
        for axis, color, name in zip(AXES, COLORS, ('World X', 'World Y', 'World Z')):
            self.line((0, 0, -.35), [2.*a+(-.35 if j == 2 else 0.) for j, a in enumerate(axis)],
                      color=color, width=2, arrow=True, label=name)
        polygons = []
        boards = []
        for index, (side, sensor) in enumerate(zip(('Left', 'Right'), self.sensors)):
            if self.visible != 'Both' and side != self.visible:
                continue
            q = sensor['q'] if sensor else [1., 0., 0., 0.]
            healthy = bool(sensor and sensor['valid'])
            center = self.sensor_center(index)
            if sensor and sensor.get('xyz_enabled'):
                origin = self.project(ANCHORS[index])
                if origin:
                    self.create_oval(origin[0]-3, origin[1]-3, origin[0]+3, origin[1]+3,
                                     outline='#f8db7b', tags=('xyz_origin',))
                self.line(ANCHORS[index], center, color='#8b9fb6', tags=('xyz_displacement',))
            vertices = [[a+b for a, b in zip(rotate(q, corner), center)] for corner in CORNERS]
            for face in FACES:
                points = [self.project(vertices[index]) for index in face]
                if any(p is None for p in points):
                    continue
                base = (37, 153, 126) if healthy else (66, 80, 99)
                brightness = .65+face[0]*.045
                color = '#'+''.join(f'{min(255, int(v*brightness)):02x}' for v in base)
                polygons.append((sum(p[2] for p in points)/4, points, color, side))
            boards.append((side, center, q, sensor, healthy))
        for _depth, points, color, side in sorted(polygons, reverse=True, key=lambda p:p[0]):
            self.create_polygon(*(value for p in points for value in p[:2]), fill=color,
                                outline='#a0b2c5', width=1, tags=('board', side))
        for side, center, q, sensor, healthy in boards:
            for axis, color, name in zip(AXES, COLORS, ('X', 'Y', 'Z')):
                endpoint = [a+b for a, b in zip(center, rotate(q, [v*1.8 for v in axis]))]
                self.line(center, endpoint, color=color, width=3, arrow=True, label=f'{side} {name}', tags=('body_axis',))
            if healthy and self.acceleration_visible:
                # shortcut: cap vector length at 3 g for visibility; numeric measurements stay unchanged.
                accel = sensor['accel']
                magnitude = math.sqrt(sum(x*x for x in accel))
                scale = min(1., 3/max(magnitude, 1e-12))
                vector = rotate(q, [a*scale for a in accel])
                self.line(center, [a+b for a,b in zip(center,vector)], color='#ffe49a',
                          width=2, arrow=True, label='specific force', tags=('acceleration',))
            label = self.project([center[0], center[1], center[2]-.9])
            if label:
                state = 'orientation estimate' if healthy else 'waiting / stale'
                self.create_text(label[0], label[1], text=f'{side} IMU · {state}', fill='#d6e2ef',
                                 font=('Segoe UI', 11, 'bold'), tags=('sensor_label',))
        xyz_visible = any(s and s.get('xyz_enabled') for s in self.sensors)
        legend = ('EXPERIMENTAL XYZ · estimates drift · models enlarged; 3 scene units = 1 m estimated'
                  if xyz_visible else 'Orientation view · XYZ off · sensor layout is illustrative')
        self.create_text(16, 14, text=legend,
                         fill='#c0cfdf', anchor='nw', tags=('legend',))
        self.create_text(16, h-14, text='Drag: orbit   Shift/right/middle drag: pan   Wheel: zoom   H: home',
                         fill='#a9bdcf', anchor='sw', tags=('legend',))


class ViewerWindow:
    def __init__(self, root):
        self.root = root
        self.worker = None
        self.latest = None
        self.frozen = False
        self.closing = False
        self.frame_count = 0
        self.source_finished = False
        root.title('TrackSense · 3D IMU tester')
        root.geometry(f'1100x{min(850, max(650, root.winfo_screenheight()-100))}')
        root.minsize(1050, 700)
        root.protocol('WM_DELETE_WINDOW', self.close)
        style = ttk.Style(root)
        style.theme_use('clam')
        style.configure('TFrame', background='#eef2f7')
        style.configure('TLabel', background='#eef2f7', foreground='#253750', font=('Segoe UI', 10))
        style.configure('Title.TLabel', font=('Segoe UI', 20, 'bold'))
        style.configure('TButton', padding=(9, 6), font=('Segoe UI', 10))
        style.configure('TCheckbutton', background='#eef2f7')
        self.port = tk.StringVar()
        self.source_text = tk.StringVar(value='Disconnected · connect an IMU stream or open a recording')
        self.status_text = tk.StringVar(value='Six-axis estimate: roll/pitch use gravity; yaw is relative and will drift.')
        self.notice_text = tk.StringVar()
        self.calibration_text = tk.StringVar(value='Gyro calibration is optional for viewing; recommended before inspection.')
        self.xyz_text = tk.StringVar(value='Experimental XYZ: calibrate gyro, then keep still 2 s before a 5 s movement estimate.')
        self.readouts = [tk.StringVar(value=f'{side} IMU · waiting') for side in ('Left', 'Right')]
        self.show_acceleration = tk.BooleanVar(value=True)
        self.selected = tk.StringVar(value='Both')
        outer = ttk.Frame(root, padding=(16, 12))
        outer.pack(fill='both', expand=True)
        ttk.Label(outer, text='3D IMU tester', style='Title.TLabel').pack(anchor='w')
        ttk.Label(outer, text='Inspect two independent sensor orientations · no GPS required').pack(anchor='w', pady=(0, 8))
        connection = ttk.Frame(outer)
        connection.pack(fill='x')
        ttk.Label(connection, text='Serial port').pack(side='left', padx=(0, 6))
        self.ports = ttk.Combobox(connection, textvariable=self.port, state='readonly', width=24)
        self.ports.pack(side='left', padx=(0, 6))
        self.refresh_button = ttk.Button(connection, text='Refresh', command=self.refresh_ports)
        self.refresh_button.pack(side='left', padx=(0, 6))
        self.connect_button = ttk.Button(connection, text='Connect', command=self.connect)
        self.connect_button.pack(side='left', padx=(0, 6))
        self.open_button = ttk.Button(connection, text='Open recording…', command=self.open_recording)
        self.open_button.pack(side='left')
        ttk.Label(outer, textvariable=self.source_text).pack(anchor='w', pady=(5, 8))
        tools = ttk.Frame(outer)
        tools.pack(fill='x', pady=(0, 8))
        self.calibrate_button = ttk.Button(tools, text='Calibrate gyro · 20 s', command=lambda:self.command('calibrate'))
        self.calibrate_button.pack(side='left', padx=(0, 6))
        self.heading_button = ttk.Button(tools, text='Reset relative yaw', command=lambda:self.command('heading'))
        self.heading_button.pack(side='left', padx=(0, 6))
        self.freeze_button = ttk.Button(tools, text='Freeze display', command=self.freeze)
        self.freeze_button.pack(side='left', padx=(0, 10))
        ttk.Label(tools, textvariable=self.calibration_text, wraplength=450).pack(side='left')
        motion = ttk.Frame(outer)
        motion.pack(fill='x', pady=(0, 8))
        self.xyz_button = ttk.Button(motion, text='Start XYZ estimate', command=self.toggle_xyz)
        self.xyz_button.pack(side='left', padx=(0, 6))
        self.xyz_clear_button = ttk.Button(motion, text='Reset XYZ', command=self.clear_xyz)
        self.xyz_clear_button.pack(side='left', padx=(0, 10))
        ttk.Label(motion, textvariable=self.xyz_text, wraplength=720).pack(side='left')
        views = ttk.Frame(outer)
        views.pack(fill='x', pady=(0, 8))
        ttk.Label(views, text='Camera').pack(side='left', padx=(0, 6))
        self.axis_buttons = {}
        for name in ('+X', '-X', '+Y', '-Y', '+Z', '-Z'):
            button = ttk.Button(views, text=name, width=3, command=lambda n=name:self.scene.axis(n))
            button.pack(side='left', padx=2)
            self.axis_buttons[name] = button
        self.home_button = ttk.Button(views, text='Home', command=lambda:self.scene.home())
        self.home_button.pack(side='left', padx=5)
        ttk.Button(views, text='Zoom +', command=lambda:self.scene.wheel(1)).pack(side='left', padx=2)
        ttk.Button(views, text='Zoom −', command=lambda:self.scene.wheel(-1)).pack(side='left', padx=2)
        ttk.Label(views, text='Show').pack(side='left', padx=(10, 4))
        selector = ttk.Combobox(views, textvariable=self.selected, values=('Both', 'Left', 'Right'), width=7, state='readonly')
        selector.pack(side='left')
        selector.bind('<<ComboboxSelected>>', lambda _e:self.scene.select(self.selected.get()))
        ttk.Checkbutton(views, text='Acceleration', variable=self.show_acceleration,
                        command=self.toggle_acceleration).pack(side='right')
        self.scene = Scene(outer)
        self.scene.pack(fill='both', expand=True)
        self.scene.visible = 'Both'
        readouts = ttk.Frame(outer)
        readouts.pack(fill='x', pady=8)
        for text in self.readouts:
            ttk.Label(readouts, textvariable=text, width=55, wraplength=480).pack(side='left', fill='x', expand=True)
        ttk.Label(outer, textvariable=self.status_text, wraplength=1050).pack(anchor='w')
        ttk.Label(outer, textvariable=self.notice_text, foreground='#94442c', wraplength=1050).pack(anchor='w')
        self.refresh_ports()
        self.update_buttons()
        root.after(33, self.poll)

    def refresh_ports(self):
        from serial.tools import list_ports
        ports = [p.device for p in sorted(list_ports.comports(),
                                         key=lambda p: (p.vid is None, p.device))]
        self.ports['values'] = ports
        if ports and self.port.get() not in ports:
            self.port.set(ports[0])

    def connect(self):
        if self.worker and self.worker.is_alive():
            self.worker.stop.set()
            self.source_text.set('Stopping stream…')
            return
        if not self.port.get():
            self.status_text.set('Choose the ESP32 serial port first. Close Arduino Serial Monitor and the recorder GUI.')
            return
        self.start_worker(ViewerWorker(port=self.port.get()))

    def open_recording(self):
        path = filedialog.askopenfilename(parent=self.root, title='Open a TrackSense recording.csv',
                                          filetypes=[('Recording CSV', '*.csv')])
        if path:
            self.start_worker(ViewerWorker(recording=path))

    def start_worker(self, worker):
        if self.worker and self.worker.is_alive():
            self.status_text.set('Disconnect or stop the current source first.')
            return
        self.latest = None
        self.frozen = False
        self.source_finished = False
        self.scene.sensors = [None, None]
        self.freeze_button.configure(text='Freeze display')
        self.worker = worker
        self.worker.start()
        self.source_text.set('Opening source…')
        self.notice_text.set('')
        self.status_text.set('Waiting for samples. Camera inspection is available immediately.')
        self.scene.draw()
        self.update_buttons()

    def command(self, command):
        if self.worker and self.worker.is_alive():
            self.worker.commands.put(command)

    def freeze(self):
        self.frozen = not self.frozen
        self.freeze_button.configure(text='Resume display' if self.frozen else 'Freeze display')
        self.status_text.set('Display frozen; camera remains movable and acquisition continues.' if self.frozen else
                             'Live display resumed. Camera movement does not change sensor orientation.')
        if not self.frozen and self.latest:
            self.display(self.latest)

    def toggle_acceleration(self):
        self.scene.acceleration_visible = self.show_acceleration.get()
        self.scene.draw()

    def toggle_xyz(self):
        if self.latest and self.latest.get('xyz_active'):
            self.command('xyz_stop')
        else:
            if self.frozen:
                self.freeze()
            self.command('xyz_start')

    def clear_xyz(self):
        if self.frozen:
            self.freeze()
        self.command('xyz_clear')

    def display(self, snapshot):
        self.scene.sensors = copy.deepcopy(snapshot['sensors'])
        for name, sensor, text in zip(('Left', 'Right'), snapshot['sensors'], self.readouts):
            if not sensor or not sensor.get('has_measurement'):
                status = sensor['status'] if sensor else 'waiting for sensor data'
                text.set(f'{name} · {status}\nNo measured samples')
                continue
            r, p, y = sensor['angles']
            ax, ay, az = sensor['accel']
            gx, gy, gz = sensor['gyro']
            px, py, pz = [100*v for v in sensor.get('position_m', [0., 0., 0.])]
            text.set(f'{name} · {sensor["status"]}{" (last values)" if not sensor["valid"] else ""}\n'
                     f'Roll {r:+.1f}°  Pitch {p:+.1f}°  Yaw {y:+.1f}° (relative)\n'
                     f'a [g]: {ax:+.3f}, {ay:+.3f}, {az:+.3f}\n'
                     f'ω raw [°/s]: {gx:+.2f}, {gy:+.2f}, {gz:+.2f}\n'
                     f'XYZ estimated [cm]: {px:+.1f}, {py:+.1f}, {pz:+.1f}')
        self.scene.draw()
        self.frame_count += 1

    def update_buttons(self):
        alive = bool(self.worker and self.worker.is_alive())
        self.connect_button.configure(text='Stop / Disconnect' if alive else 'Connect', state='normal')
        self.refresh_button.configure(state='disabled' if alive else 'normal')
        self.open_button.configure(state='disabled' if alive else 'normal')
        self.ports.configure(state='disabled' if alive else 'readonly')
        state = self.latest or {}
        sensors = state.get('sensors', [])
        ready = any(s['ready'] for s in sensors) and all(s['valid'] for s in sensors if s['ready'])
        xyz_active = state.get('xyz_active', False)
        self.calibrate_button.configure(state='normal' if alive and self.worker.port and ready and not state.get('calibrating') and not xyz_active else 'disabled')
        self.heading_button.configure(state='normal' if alive and ready and not state.get('calibrating') and not xyz_active else 'disabled')
        self.freeze_button.configure(state='normal' if self.latest else 'disabled')
        live = alive and self.worker.port
        can_start_xyz = live and ready and state.get('gyro_calibrated') and not state.get('calibrating')
        self.xyz_button.configure(text='Stop XYZ estimate' if xyz_active else 'Start XYZ estimate',
                                  state='normal' if live and (xyz_active or can_start_xyz) else 'disabled')
        self.xyz_clear_button.configure(state='normal' if live and not state.get('calibrating') else 'disabled')

    def poll(self):
        if self.worker:
            try:
                while True:
                    self.latest = self.worker.snapshots.get_nowait()
                    self.calibration_text.set(self.latest['calibration_text'])
                    self.xyz_text.set(self.latest['xyz_status'])
                    if not self.frozen:
                        self.display(self.latest)
                    if not self.frozen:
                        self.status_text.set(f"Gaps {self.latest['gaps']} · rejected {self.latest['rejected']} · "
                                             f"missed slots {self.latest['missed_slots']} · queue drops {self.latest['queue_drops']} · "
                                             f"pose gap resets {sum(s['gap_resets'] for s in self.latest['sensors'])} · "
                                             'Yaw drifts · XYZ is an experimental short-burst estimate.')
            except queue.Empty:
                pass
            try:
                while True:
                    event, value = self.worker.events.get_nowait()
                    if event == 'source':
                        self.source_text.set(value)
                    elif event in ('error', 'notice'):
                        self.notice_text.set(value)
                    elif event == 'stopped':
                        self.source_finished = True
                        for sensor in self.scene.sensors:
                            if sensor:
                                sensor['valid'] = False
                                sensor['status'] = 'stream stopped; last pose'
                        if self.latest:
                            for sensor in self.latest['sensors']:
                                sensor['valid'] = False
                                sensor['status'] = 'stream stopped; last pose'
                        self.display({'sensors': self.scene.sensors})
                        if self.worker.port:
                            self.source_text.set('Disconnected · last pose retained; no live data')
            except queue.Empty:
                pass
        self.update_buttons()
        if self.closing and not (self.worker and self.worker.is_alive()):
            self.root.destroy()
            return
        self.root.after(33, self.poll)

    def close(self):
        if self.closing:
            return
        self.closing = True
        if self.worker and self.worker.is_alive():
            self.worker.stop.set()
            self.source_text.set('Closing serial connection…')
        else:
            self.root.destroy()


def main():
    root = tk.Tk()
    ViewerWindow(root)
    root.mainloop()


if __name__ == '__main__':
    main()
