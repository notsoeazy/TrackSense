"""TrackSense recorder: display work is isolated from serial acquisition and run files."""
from collections import deque
import argparse
import datetime
import math
from pathlib import Path
import queue
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

from capture import (
    DEFAULT_OUTPUT,
    SerialWorker,
    deduplicate_run_name,
    next_run_number,
    next_suggested_run_name,
)
from location_map import LocationMap

ANNOTATION_BUTTONS = (
    ('[1] Pothole · point', 'pothole', ('1', 'KP_1')),
    ('[2] Speed Bump · point', 'speed_bump', ('2', 'KP_2')),
    ('[3] Normal Road · start', 'normal', ('3', 'KP_3')),
    ('[4] Bad Road · start', 'bad_road', ('4', 'KP_4')),
)
TEXT_INPUT_CLASSES = ('Entry', 'TEntry', 'Text', 'TCombobox')


class RecorderGUI:
    def __init__(self, root, output=DEFAULT_OUTPUT):
        self.root, self.output = root, Path(output).resolve()
        self.worker = None
        self.latest = {}
        self.closing = self.busy = False
        self.traces = (deque(maxlen=5000), deque(maxlen=5000))
        self.preview_epoch = None
        self.preview_sequence = None
        self.preview_visible = None
        self.report = None
        self.report_window = None
        self.log_window = None
        self.gps_log_window = None
        self.gps_log_window_text = None
        self.last_gps_log_seq = 0
        self.flash_timers = {}
        self.condition_revision = 0
        self.next_annotation_req = 0
        self.pending_id_clears = {}
        self.last_feedback = tk.StringVar(value="Ready")
        root.title('TrackSense · Research recorder')
        root.geometry(f'1180x{min(880, max(700, root.winfo_screenheight()-90))}')
        root.minsize(880, 700)
        root.protocol('WM_DELETE_WINDOW', self.close)
        style = ttk.Style(root)
        style.theme_use('clam')
        style.configure('TFrame', background='#f3f5f8')
        style.configure('TLabel', background='#f3f5f8', foreground='#19283b', font=('Segoe UI', 10))
        style.configure('Title.TLabel', font=('Segoe UI', 19, 'bold'))
        style.configure('Speed.TLabel', font=('Segoe UI', 18, 'bold'), foreground='#185cbd')
        style.configure('Muted.TLabel', foreground='#536174')
        style.configure('TButton', padding=(10, 5), font=('Segoe UI', 10))
        style.configure('Compact.TButton', padding=(8, 1), font=('Segoe UI', 9))
        style.configure('Action.TButton', background='#185cbd', foreground='white')
        style.map('Action.TButton', background=[('disabled', '#d7dce4'), ('active', '#124b9d')], foreground=[('disabled', '#657286')])
        style.configure('Label.TButton', padding=(10, 8), font=('Segoe UI', 12, 'bold'))
        style.configure('ActiveLabel.TButton', padding=(10, 8), font=('Segoe UI', 12, 'bold'), background='#185cbd', foreground='white')
        style.map('ActiveLabel.TButton', background=[('disabled', '#d7dce4'), ('active', '#124b9d')], foreground=[('disabled', '#657286')])
        style.configure('TLabelframe', background='#f3f5f8')
        style.configure('TLabelframe.Label', background='#f3f5f8', font=('Segoe UI', 10, 'bold'))
        style.configure('TCheckbutton', background='#f3f5f8', font=('Segoe UI', 10))
        self.port = tk.StringVar()
        self.name = tk.StringVar(value=next_suggested_run_name(self.output))
        self.prompt_run_name = tk.BooleanVar(value=True)
        self.notes, self.condition = tk.StringVar(), tk.StringVar()
        self.condition.trace_add('write', self._on_condition_change)
        self.auto_clear_id = tk.BooleanVar(value=True)
        self.sync_graph_limits = tk.BooleanVar(value=True)
        self.graph_fixed_limits = tk.BooleanVar(value=False)
        self.accel_limit_g = tk.DoubleVar(value=4.0)
        self.gyro_limit_dps = tk.DoubleVar(value=250.0)
        self.graph_limits_window = None
        self.graph_limits_text = tk.StringVar(value='Graph limits: Auto (L=R synced)')
        self.gps_log_paused = tk.BooleanVar(value=False)
        self.attested = tk.BooleanVar()
        self.allow_no_gps = tk.BooleanVar(value=False)
        self.allow_partial_imu = tk.BooleanVar(value=False)
        self.allow_uncalibrated = tk.BooleanVar(value=False)
        self.connection_text = tk.StringVar(value='Disconnected')
        self.sensor_text = tk.StringVar(value='Left IMU: waiting     Right IMU: waiting')
        self.gps_text = tk.StringVar(value='GPS: waiting · latitude — · longitude —')
        self.gps_log_status = tk.StringVar(value='Waiting for NMEA sentences from GPS module (38400 baud)…')
        self.speed_text = tk.StringVar(value='— km/h')
        self.calibration_text = tk.StringVar(value='Capture a stationary baseline before recording.')
        self.annotation_text = tk.StringVar(value='No active section · unmarked data remain unlabeled')
        self.quality_text = tk.StringVar(value='Not recording')
        self.status_text = tk.StringVar(value=f'Datasets: {self.output}')
        self.left_text, self.right_text = tk.StringVar(value='Left: waiting'), tk.StringVar(value='Right: waiting')
        self.preview_text = tk.StringVar(value='375 Hz nominal per IMU · full-rate plot samples · up to 20 FPS')

        outer = ttk.Frame(root, padding=(14, 8))
        outer.pack(fill='both', expand=True)
        outer.columnconfigure(0, weight=1)
        outer.rowconfigure(3, weight=1)
        heading = ttk.Frame(outer)
        heading.grid(row=0, column=0, sticky='ew')
        ttk.Label(heading, text='TrackSense', style='Title.TLabel').pack(side='left')
        ttk.Label(heading, text='  Research recorder · original counts saved', style='Muted.TLabel').pack(side='left')
        ttk.Label(heading, textvariable=self.speed_text, style='Speed.TLabel').pack(side='right')
        connection = ttk.Frame(outer)
        connection.grid(row=1, column=0, sticky='ew', pady=(4, 2))
        ttk.Label(connection, text='Serial port').pack(side='left', padx=(0, 6))
        self.ports = ttk.Combobox(connection, textvariable=self.port, width=26, state='readonly')
        self.ports.pack(side='left', padx=(0, 6))
        self.refresh_button = ttk.Button(connection, text='Refresh', command=self.refresh_ports)
        self.refresh_button.pack(side='left', padx=(0, 6))
        self.connect_button = ttk.Button(connection, text='Connect', command=self.connect)
        self.connect_button.pack(side='left')
        ttk.Label(connection, textvariable=self.connection_text, style='Muted.TLabel').pack(side='right')
        gps_bar = ttk.Frame(outer)
        gps_bar.grid(row=2, column=0, sticky='ew', pady=(2, 5))
        ttk.Label(gps_bar, textvariable=self.gps_text, style='Muted.TLabel').pack(side='left')
        self.gps_log_button = ttk.Button(gps_bar, text='GPS Log', style='Compact.TButton', command=self.show_gps_log)
        self.gps_log_button.pack(side='right')
        self.tabs = ttk.Notebook(outer)
        self.tabs.grid(row=3, column=0, sticky='nsew')
        self.live_tab = ttk.Frame(self.tabs, padding=8)
        recording_tab = ttk.Frame(self.tabs, padding=12)
        self.location_tab = ttk.Frame(self.tabs, padding=8)
        self.tabs.add(self.live_tab, text='Live Sensors')
        self.tabs.add(recording_tab, text='Recording setup')
        self.tabs.add(self.location_tab, text='Location')
        self.live_tab.columnconfigure(0, weight=1)
        self.live_tab.rowconfigure(2, weight=1)
        live_header = ttk.Frame(self.live_tab)
        live_header.grid(row=0, column=0, sticky='ew')
        ttk.Label(live_header, textvariable=self.sensor_text).pack(side='left')
        self.graph_limits_button = ttk.Button(
            live_header, text='Graph Limits…', style='Compact.TButton', command=self.show_graph_limits
        )
        self.graph_limits_button.pack(side='right')
        self.sync_limits_check = ttk.Checkbutton(
            live_header, text='Sync L/R limits', variable=self.sync_graph_limits,
            command=self._on_graph_limit_change
        )
        self.sync_limits_check.pack(side='right', padx=(0, 8))
        ttk.Label(live_header, textvariable=self.graph_limits_text, style='Muted.TLabel').pack(side='right', padx=(0, 10))
        numeric = ttk.Frame(self.live_tab)
        numeric.grid(row=1, column=0, sticky='ew', pady=(3, 4))
        for i, text in enumerate((self.left_text, self.right_text)):
            numeric.columnconfigure(i, weight=1)
            ttk.Label(numeric, textvariable=text, font=('Consolas', 10)).grid(row=0, column=i, sticky='w')
        plots = ttk.Frame(self.live_tab)
        plots.grid(row=2, column=0, sticky='nsew')
        self.canvases = []
        for i, title in enumerate(('Left · acceleration (g)', 'Right · acceleration (g)',
                                   'Left · gyro (°/s)', 'Right · gyro (°/s)')):
            frame = ttk.LabelFrame(plots, text=title, padding=3)
            frame.grid(row=i//2, column=i%2, sticky='nsew', padx=3, pady=2)
            plots.columnconfigure(i%2, weight=1)
            plots.rowconfigure(i//2, weight=1)
            canvas = tk.Canvas(frame, height=70, background='white', highlightthickness=0)
            canvas.pack(fill='both', expand=True)
            canvas.bind('<Configure>', lambda _: self.render_graphs())
            self.canvases.append(canvas)
        ttk.Label(self.live_tab, textvariable=self.preview_text, style='Muted.TLabel').grid(row=3, column=0, sticky='w', pady=(3, 0))

        recording_tab.columnconfigure(1, weight=1)
        ttk.Label(recording_tab, text='Run name').grid(row=0, column=0, sticky='w', pady=4)
        name_row = ttk.Frame(recording_tab)
        name_row.grid(row=0, column=1, sticky='ew', pady=4)
        name_row.columnconfigure(0, weight=1)
        self.name_entry = ttk.Entry(name_row, textvariable=self.name)
        self.name_entry.grid(row=0, column=0, sticky='ew', padx=(0, 8))
        self.prompt_name_check = ttk.Checkbutton(name_row, text='Prompt on Start', variable=self.prompt_run_name)
        self.prompt_name_check.grid(row=0, column=1, sticky='e')
        ttk.Label(recording_tab, text='Notes (optional)').grid(row=1, column=0, sticky='w', padx=(0, 10))
        self.notes_entry = ttk.Entry(recording_tab, textvariable=self.notes)
        self.notes_entry.grid(row=1, column=1, sticky='ew', pady=4)
        self.check = ttk.Checkbutton(recording_tab, variable=self.attested,
                                    text='Level ground · engine off · fixed mounts · forward axes aligned')
        self.check.grid(row=2, column=0, columnspan=2, sticky='w', pady=(12, 6))
        controls = ttk.Frame(recording_tab)
        controls.grid(row=3, column=0, columnspan=2, sticky='w')
        self.calibrate_button = ttk.Button(controls, text='Capture stationary baseline · 20 s', command=self.calibrate)
        self.calibrate_button.pack(side='left', padx=(0, 8))
        self.apply_baseline_button = ttk.Button(controls, text='Apply previous baseline', command=self.apply_previous_baseline)
        self.apply_baseline_button.pack(side='left', padx=(0, 8))
        self.confirm_button = ttk.Button(controls, text='Confirm IMU + GPS', command=self.confirm)
        self.confirm_button.pack(side='left', padx=(0, 8))
        self.report_button = ttk.Button(controls, text='View baseline report', command=self.show_report)
        self.report_button.pack(side='left')
        overrides = ttk.LabelFrame(recording_tab, text='Recording overrides (optional · flagged in run.json)', padding=(8, 4))
        overrides.grid(row=4, column=0, columnspan=2, sticky='ew', pady=(10, 4))
        self.allow_no_gps_check = ttk.Checkbutton(
            overrides, variable=self.allow_no_gps, text='Allow without GPS', command=self.sync_options)
        self.allow_no_gps_check.pack(side='left', padx=(0, 14))
        self.allow_partial_imu_check = ttk.Checkbutton(
            overrides, variable=self.allow_partial_imu, text='Allow single IMU', command=self.sync_options)
        self.allow_partial_imu_check.pack(side='left', padx=(0, 14))
        self.allow_uncalibrated_check = ttk.Checkbutton(
            overrides, variable=self.allow_uncalibrated, text='Allow without calibration', command=self.sync_options)
        self.allow_uncalibrated_check.pack(side='left')
        ttk.Label(recording_tab, textvariable=self.calibration_text, wraplength=800).grid(row=5, column=0, columnspan=2, sticky='w', pady=8)
        ttk.Label(recording_tab, text='1  Capture baseline → review report → confirm IMU + GPS (or Apply previous baseline after an unexpected stop)\n'
                  '2  Start Run → view live signals and tap labels below\n'
                  '3  Stop Run to finish normally. USB loss automatically saves an interrupted run.\n\n'
                  'The preview uses the saved baseline after calibration. Original counts are always recorded.',
                  style='Muted.TLabel', wraplength=800).grid(row=6, column=0, columnspan=2, sticky='nw')
        self.map_view = LocationMap(self.location_tab)
        self.map_view.pack(fill='both', expand=True)
        gps_log_frame = ttk.LabelFrame(self.location_tab, text='GPS module raw output (NMEA)', padding=4)
        gps_log_frame.pack(fill='x', pady=(6, 0))
        gps_header = ttk.Frame(gps_log_frame)
        gps_header.pack(fill='x', pady=(0, 3))
        ttk.Label(gps_header, textvariable=self.gps_log_status, style='Muted.TLabel').pack(side='left')
        ttk.Button(gps_header, text='Pop out', style='Compact.TButton', command=self.show_gps_log).pack(side='right')
        ttk.Button(gps_header, text='Clear', style='Compact.TButton', command=self.clear_gps_log).pack(side='right', padx=(0, 6))
        ttk.Checkbutton(gps_header, text='Pause', variable=self.gps_log_paused).pack(side='right', padx=(0, 8))
        gps_text_row = ttk.Frame(gps_log_frame)
        gps_text_row.pack(fill='both', expand=True)
        gps_scroll = ttk.Scrollbar(gps_text_row)
        gps_scroll.pack(side='right', fill='y')
        self.gps_log_text = tk.Text(gps_text_row, height=6, font=('Consolas', 9), state='disabled',
                                    background='#172433', foreground='#c7f0d8', wrap='char',
                                    yscrollcommand=gps_scroll.set)
        self.gps_log_text.pack(fill='both', expand=True)
        gps_scroll.configure(command=self.gps_log_text.yview)

        labels = ttk.LabelFrame(outer, text='Annotations · available while viewing any tab · Keys: 1–4, Space, Z (Esc/Enter exits text box)', padding=(8, 5))
        labels.grid(row=4, column=0, sticky='ew', pady=(6, 4))
        self.label_buttons = []
        for i, (text, label, _) in enumerate(ANNOTATION_BUTTONS):
            labels.columnconfigure(i, weight=1)
            button = ttk.Button(labels, text=text, style='Label.TButton', command=lambda value=label: self.annotate(value))
            button.grid(row=0, column=i, sticky='ew', padx=3)
            self.label_buttons.append(button)
        extras = ttk.Frame(labels)
        extras.grid(row=1, column=0, columnspan=4, sticky='ew', pady=(4, 2))
        self.end_button = ttk.Button(extras, text='[Space] End Section', command=lambda: self.annotate('end'))
        self.end_button.pack(side='left', padx=(0, 6))
        self.undo_button = ttk.Button(extras, text='[Z] Undo Last Label', command=lambda: self.send('undo'))
        self.undo_button.pack(side='left', padx=(0, 10))
        ttk.Label(extras, text='Defect ID').pack(side='left', padx=(0, 4))
        self.condition_entry = ttk.Entry(extras, textvariable=self.condition, width=12)
        self.condition_entry.pack(side='left')
        self.auto_clear_check = ttk.Checkbutton(extras, text='Auto-clear ID', variable=self.auto_clear_id)
        self.auto_clear_check.pack(side='left', padx=(6, 0))
        ttk.Label(extras, textvariable=self.annotation_text, style='Muted.TLabel').pack(side='left', padx=10)
        recording = ttk.Frame(outer)
        recording.grid(row=5, column=0, sticky='ew', pady=(0, 4))
        ttk.Label(recording, text='Run').pack(side='left', padx=(0, 4))
        self.quick_name_entry = ttk.Entry(recording, textvariable=self.name, width=16)
        self.quick_name_entry.pack(side='left', padx=(0, 8))
        self.start_button = ttk.Button(recording, text='Start Run', style='Action.TButton', command=self.start)
        self.start_button.pack(side='left', padx=(0, 8))
        self.stop_button = ttk.Button(recording, text='Stop Run', command=self.stop)
        self.stop_button.pack(side='left', padx=(0, 10))
        self.quick_apply_baseline_button = ttk.Button(
            recording, text='Apply previous baseline', command=self.apply_previous_baseline
        )
        self.quick_apply_baseline_button.pack(side='right', padx=(8, 0))
        self.quality_label = ttk.Label(recording, textvariable=self.quality_text, wraplength=520)
        self.quality_label.pack(side='left', fill='x', expand=True)
        log_frame = ttk.LabelFrame(outer, text='Activity · logged means device acknowledgement received', padding=3)
        log_frame.grid(row=6, column=0, sticky='ew')
        scrollbar = ttk.Scrollbar(log_frame)
        scrollbar.pack(side='right', fill='y')
        self.log_text = tk.Text(log_frame, height=3, font=('Consolas', 9), state='disabled',
                                background='#172433', foreground='#e1eaf5', wrap='word', yscrollcommand=scrollbar.set)
        self.log_text.pack(fill='both', expand=True)
        self.compact_log = ttk.Frame(log_frame)
        ttk.Button(self.compact_log, text='Open activity log', command=self.show_log).pack(side='right')
        ttk.Label(self.compact_log, textvariable=self.last_feedback, wraplength=700).pack(side='left', fill='x', expand=True)
        self.log_scrollbar = scrollbar
        scrollbar.configure(command=self.log_text.yview)
        ttk.Label(outer, textvariable=self.status_text, style='Muted.TLabel', wraplength=1000).grid(row=7, column=0, sticky='w', pady=(4, 0))
        root.bind('<Configure>', lambda event: self.adapt_layout() if event.widget == root else None, add='+')
        self.tabs.bind('<<NotebookTabChanged>>', lambda _: self.sync_visibility())
        root.bind('<Unmap>', lambda event: self.sync_visibility() if event.widget == root else None, add='+')
        root.bind('<Map>', lambda event: self.sync_visibility() if event.widget == root else None, add='+')
        self.shortcut_tag = f'TrackSenseShortcuts.{id(self)}'
        root.bind_class(self.shortcut_tag, '<KeyPress>', self.on_keypress)
        root.bind_class(self.shortcut_tag, '<KeyRelease-space>', self.on_space_release)
        self._install_shortcut_tag(root)
        self.refresh_ports()
        self.refresh_state()
        self.log('Ready. Connect the ESP32; no internet is required for recording.')
        root.after(50, self.poll)

    def refresh_ports(self):
        from serial.tools import list_ports
        values = [p.device for p in sorted(list_ports.comports(),
                                          key=lambda p: (p.vid is None, p.device))]
        self.ports['values'] = values
        if values and self.port.get() not in values:
            self.port.set(values[0])

    def connect(self):
        if self.worker and self.worker.is_alive():
            if self.latest.get('recording'):
                messagebox.showinfo('Recording', 'Stop the run before disconnecting.', parent=self.root)
                return
            self.worker.submit('disconnect')
            self.connection_text.set('Disconnecting…')
            return
        if not self.port.get():
            messagebox.showinfo('Choose serial port', 'Connect the ESP32, refresh ports and choose its USB serial port.', parent=self.root)
            return
        self.latest = {}
        self.report = None
        self.preview_visible = None
        self.map_view.clear()
        self.clear_gps_log(reset_seq=True)
        self.gps_log_status.set('Connecting — waiting for NMEA sentences from GPS module (38400 baud)…')
        self.attested.set(False)
        for trace in self.traces:
            trace.clear()
        self.worker = SerialWorker(
            self.port.get(), self.output,
            allow_no_gps=self.allow_no_gps.get(),
            allow_partial_imu=self.allow_partial_imu.get(),
            allow_uncalibrated=self.allow_uncalibrated.get(),
        )
        self.worker.start()
        self.connection_text.set('Connecting…')
        self.refresh_state()

    def sync_options(self):
        self.send('options',
                  allow_no_gps=self.allow_no_gps.get(),
                  allow_partial_imu=self.allow_partial_imu.get(),
                  allow_uncalibrated=self.allow_uncalibrated.get())
        self.refresh_state()

    def send(self, action, **details):
        if self.worker and self.worker.is_alive():
            self.worker.submit(action, **details)
            return True
        return False

    def calibrate(self):
        if self.attested.get():
            self.report = None
            if self.report_window and self.report_window.winfo_exists():
                self.report_window.destroy()
            self.send('calibrate')

    def apply_previous_baseline(self):
        self.send('apply_previous_baseline')

    def confirm(self):
        self.send('confirm', attested=self.attested.get())

    def start(self):
        chosen = self.name.get()
        if self.prompt_run_name.get():
            entered = simpledialog.askstring(
                'Start Run',
                'Enter run name (Enter to accept suggested name):',
                initialvalue=chosen,
                parent=self.root,
            )
            if entered is None:
                return
            chosen = entered
        resolved = deduplicate_run_name(self.output, chosen)
        self.name.set(resolved)
        self.busy = True
        self.send('start', name=resolved, notes=self.notes.get())
        self.refresh_state()

    def stop(self):
        self.busy = True
        self.send('stop')
        self.status_text.set('Finishing files and waiting for marker acknowledgements…')
        self.refresh_state()

    def _on_condition_change(self, *_):
        self.condition_revision += 1

    def annotate(self, label):
        req_id = None
        rev = self.condition_revision
        if label in ('pothole', 'speed_bump'):
            self.next_annotation_req += 1
            req_id = self.next_annotation_req
        sent = self.send('annotate', label=label, condition=self.condition.get(), request_id=req_id)
        if sent and req_id is not None:
            self.pending_id_clears[req_id] = rev
        return sent

    def _install_shortcut_tag(self, widget):
        tags = widget.bindtags()
        if self.shortcut_tag not in tags:
            widget.bindtags((self.shortcut_tag,) + tags)
        for child in widget.winfo_children():
            self._install_shortcut_tag(child)

    def _clear_shortcut_bindings(self):
        self.root.unbind_class(self.shortcut_tag, '<KeyPress>')
        self.root.unbind_class(self.shortcut_tag, '<KeyRelease-space>')

    def flash_button(self, label, duration_ms=220):
        prev = self.flash_timers.pop(label, None)
        if prev is not None:
            self.root.after_cancel(prev)
        def finish():
            self.flash_timers.pop(label, None)
            if not self.closing:
                self.refresh_state()
        self.flash_timers[label] = self.root.after(duration_ms, finish)
        self.refresh_state()

    def clear_flashes(self):
        for timer in self.flash_timers.values():
            self.root.after_cancel(timer)
        self.flash_timers.clear()

    def _in_text_input(self):
        focused = self.root.focus_get()
        return focused is not None and focused.winfo_class() in TEXT_INPUT_CLASSES

    def _shortcuts_active(self):
        state = self.latest
        return bool(state.get('recording') and not state.get('stopping') and not self.busy)

    def on_space_release(self, event):
        if event.widget.winfo_toplevel() != self.root or self._in_text_input():
            return None
        if self._shortcuts_active():
            return 'break'
        return None

    def on_keypress(self, event):
        if event.widget.winfo_toplevel() != self.root:
            return None
        if self._in_text_input():
            if event.keysym in ('Escape', 'Return', 'KP_Enter'):
                self.root.focus_set()
                return 'break'
            return None
        # Ignore modified shortcuts (Ctrl/Alt/Meta).
        if event.state & (0x0004 | 0x0008 | 0x0080):
            return None
        if not self._shortcuts_active():
            return None
        state = self.latest
        keysym = event.keysym
        for _, label, keys in ANNOTATION_BUTTONS:
            if keysym in keys:
                self.annotate(label)
                return 'break'
        if keysym == 'space':
            if state.get('active_section'):
                self.annotate('end')
            return 'break'
        if keysym in ('z', 'Z'):
            if state.get('undo_available'):
                self.send('undo')
            return 'break'
        return None

    @staticmethod
    def enable(widget, enabled):
        widget.configure(state='normal' if enabled else 'disabled')

    def refresh_state(self):
        state = self.latest
        alive = bool(self.worker and self.worker.is_alive())
        recording = bool(state.get('recording'))
        stopped = not recording and not self.busy
        labels = recording and not state.get('stopping') and not self.busy
        self.enable(self.connect_button, not self.busy and not recording and not self.closing)
        self.connect_button.configure(text='Disconnect' if alive else 'Connect')
        self.enable(self.refresh_button, not alive)
        self.ports.configure(state='disabled' if alive else 'readonly')
        self.enable(self.name_entry, stopped)
        self.enable(self.quick_name_entry, stopped)
        self.enable(self.prompt_name_check, stopped)
        self.enable(self.notes_entry, stopped)
        self.enable(self.check, stopped and not state.get('calibrating'))
        self.enable(self.allow_no_gps_check, stopped and not state.get('calibrating'))
        self.enable(self.allow_partial_imu_check, stopped and not state.get('calibrating'))
        self.enable(self.allow_uncalibrated_check, stopped and not state.get('calibrating'))
        self.enable(self.calibrate_button, alive and stopped and state.get('sensors_ready') and
                    self.attested.get() and not state.get('calibrating'))
        can_apply = bool(alive and stopped and state.get('device_ready') and
                         state.get('has_previous_baseline') and not state.get('calibrating'))
        self.enable(self.apply_baseline_button, can_apply)
        self.enable(self.quick_apply_baseline_button, can_apply)
        confirm_label = ('Confirm IMU + GPS'
                         if (not self.allow_no_gps.get() or state.get('gps_stationary_ready'))
                         else 'Confirm IMU (no GPS)')
        self.confirm_button.configure(text=confirm_label)
        self.enable(self.confirm_button, alive and stopped and state.get('can_confirm') and self.attested.get())
        self.enable(self.start_button, alive and stopped and state.get('can_start'))
        self.enable(self.stop_button, labels)
        if not labels and self.flash_timers:
            self.clear_flashes()
        active = state.get('active_section')
        for i, button in enumerate(self.label_buttons):
            self.enable(button, labels)
            btn_label = ANNOTATION_BUTTONS[i][1]
            highlighted = (active and active['label'] == btn_label) or (btn_label in self.flash_timers)
            button.configure(style='ActiveLabel.TButton' if highlighted else 'Label.TButton')
        self.enable(self.end_button, labels and state.get('active_section'))
        self.enable(self.undo_button, labels and state.get('undo_available'))
        self.enable(self.report_button, self.report is not None)

    @staticmethod
    def _append_log_widget(widget, line):
        widget.configure(state='normal')
        widget.insert('end', line)
        lines = int(widget.index('end-1c').split('.')[0])
        if lines > 500:
            widget.delete('1.0', f'{lines-500}.0')
        widget.see('end')
        widget.configure(state='disabled')

    def log(self, message):
        stamp = datetime.datetime.now().strftime('%H:%M:%S')
        line = f'{stamp}  {message}\n'
        self.last_feedback.set(f'{stamp}  {message}')
        self._append_log_widget(self.log_text, line)
        if self.log_window and self.log_window.winfo_exists():
            self._append_log_widget(self.log_window_text, line)

    def show_log(self):
        if self.log_window and self.log_window.winfo_exists():
            self.log_window.lift()
            return
        window = self.log_window = tk.Toplevel(self.root)
        window.title('TrackSense activity log')
        window.geometry('850x320')
        bar = ttk.Scrollbar(window)
        bar.pack(side='right', fill='y')
        self.log_window_text = tk.Text(window, wrap='word', background='#172433', foreground='#e1eaf5', yscrollcommand=bar.set)
        self.log_window_text.pack(fill='both', expand=True)
        bar.configure(command=self.log_window_text.yview)
        self.log_window_text.insert('end', self.log_text.get('1.0', 'end-1c'))
        self.log_window_text.configure(state='disabled')

    def clear_gps_log(self, reset_seq=False):
        if reset_seq:
            self.last_gps_log_seq = 0
        for widget in (self.gps_log_text, self.gps_log_window_text):
            if widget is not None and widget.winfo_exists():
                widget.configure(state='normal')
                widget.delete('1.0', 'end')
                widget.configure(state='disabled')

    def show_gps_log(self):
        if self.gps_log_window and self.gps_log_window.winfo_exists():
            self.gps_log_window.lift()
            return
        window = self.gps_log_window = tk.Toplevel(self.root)
        window.title('TrackSense GPS / NMEA log')
        window.geometry('860x360')
        header = ttk.Frame(window, padding=(8, 6))
        header.pack(fill='x')
        ttk.Label(header, textvariable=self.gps_log_status, style='Muted.TLabel').pack(side='left')
        ttk.Button(header, text='Clear', style='Compact.TButton', command=self.clear_gps_log).pack(side='right')
        ttk.Checkbutton(header, text='Pause', variable=self.gps_log_paused).pack(side='right', padx=(0, 8))
        body = ttk.Frame(window, padding=(8, 0, 8, 8))
        body.pack(fill='both', expand=True)
        bar = ttk.Scrollbar(body)
        bar.pack(side='right', fill='y')
        self.gps_log_window_text = tk.Text(body, font=('Consolas', 9), wrap='char',
                                           background='#172433', foreground='#c7f0d8', yscrollcommand=bar.set)
        self.gps_log_window_text.pack(fill='both', expand=True)
        bar.configure(command=self.gps_log_window_text.yview)
        existing = self.gps_log_text.get('1.0', 'end-1c')
        if existing:
            self.gps_log_window_text.insert('end', existing + '\n')
            self.gps_log_window_text.see('end')
        self.gps_log_window_text.configure(state='disabled')

    def update_gps_log(self, state):
        nmea_count = state.get('gps_nmea_count', 0)
        err_count = state.get('gps_error_count', 0)
        sats = state.get('gps_satellites')
        sat_part = f' · {sats} sats' if sats is not None else ''
        if state.get('gps_live'):
            self.gps_log_status.set(f'GPS fix active · {nmea_count} NMEA · {err_count} errors{sat_part}')
        elif state.get('gps_rx_live'):
            self.gps_log_status.set(f'Module detected (no fix yet) · {nmea_count} NMEA · {err_count} errors{sat_part}')
        elif err_count and not nmea_count:
            self.gps_log_status.set(f'Garbled GPS data ({err_count} errors) — check 38400 baud and TX→GPIO18')
        elif nmea_count:
            self.gps_log_status.set(f'GPS stream stale · {nmea_count} NMEA · {err_count} errors')
        else:
            self.gps_log_status.set('No NMEA sentences received yet — check GPS power, GND, TX→GPIO18, and 38400 baud')
        entries = state.get('gps_log') or ()
        new_lines = []
        for seq, text in entries:
            if seq > self.last_gps_log_seq:
                self.last_gps_log_seq = seq
                new_lines.append(text + '\n')
        if not new_lines or self.gps_log_paused.get():
            return
        chunk = ''.join(new_lines)
        self._append_log_widget(self.gps_log_text, chunk)
        if self.gps_log_window and self.gps_log_window.winfo_exists():
            self._append_log_widget(self.gps_log_window_text, chunk)

    def adapt_layout(self):
        compact = self.root.winfo_height() < 800
        self.quality_label.configure(wraplength=max(260, self.root.winfo_width()-560))
        if compact:
            self.log_text.pack_forget()
            self.log_scrollbar.pack_forget()
            self.compact_log.pack(fill='x')
        else:
            self.compact_log.pack_forget()
            self.log_scrollbar.pack(side='right', fill='y')
            self.log_text.pack(fill='both', expand=True)

    def sync_visibility(self):
        visible = bool(self.root.winfo_viewable() and self.root.state() != 'iconic')
        live = visible and self.tabs.select() == str(self.live_tab)
        if live != self.preview_visible:
            self.preview_visible = live
            for trace in self.traces:
                trace.clear()
            self.preview_sequence = None
            self.preview_epoch = None
            self.send('preview', enabled=live)
        map_active = visible and self.tabs.select() == str(self.location_tab)
        if map_active != self.map_view.active.is_set():
            self.map_view.set_active(map_active)

    def show_report(self):
        if not self.report:
            return
        if self.report_window and self.report_window.winfo_exists():
            self.report_window.lift()
            return
        report = self.report
        window = self.report_window = tk.Toplevel(self.root)
        window.title('Stationary baseline report')
        x = max(0, self.root.winfo_rootx()+(self.root.winfo_width()-830)//2)
        y = max(0, self.root.winfo_rooty()+(self.root.winfo_height()-590)//2)
        window.geometry(f'830x590+{x}+{y}')
        window.transient(self.root)
        content = ttk.Frame(window, padding=16)
        content.pack(fill='both', expand=True)
        outcome = 'BASELINE PASSED' if report['passed'] else 'BASELINE FAILED / INTERRUPTED'
        ttk.Label(content, text=outcome, style='Title.TLabel').pack(anchor='w')
        ttk.Label(content, text=f"Duration {report['duration_s']:.2f} s · gaps {report['sequence_gaps']} · "
                  f"queue drops {report['queue_drops']} · acquisition faults {report['acquisition_faults']}").pack(anchor='w', pady=6)
        ttk.Label(content, textvariable=self.gps_text, wraplength=780).pack(anchor='w', pady=(0, 4))
        table = ttk.Treeview(content, columns=('left', 'right'), height=10)
        table.heading('#0', text='Metric')
        table.column('#0', width=220)
        for side in ('left', 'right'):
            table.heading(side, text=side.title()+' IMU')
            table.column(side, width=260)
        calibrated_sides = set(report.get('sides', ('left', 'right')))
        def vector(m, key):
            return ' / '.join(f'{v:+.4f}' for v in m[key]) if key in m else 'Unavailable'
        entries = [('Valid samples', lambda m: str(m['sample_count'])),
                   ('Estimated read rate (Hz)', lambda m: f"{m['observed_hz']:.2f} Hz" if m['observed_hz'] else 'Unavailable'),
                   ('Coverage vs nominal 375 Hz', lambda m: f"{m['coverage']:.1%}"),
                   ('Acceleration mean XYZ (g)', lambda m: vector(m, 'accel_mean_g')),
                   ('Gravity magnitude (g)', lambda m: f"{m['gravity_g']:.4f}" if 'gravity_g' in m else 'Unavailable'),
                   ('Gyro bias XYZ (°/s)', lambda m: vector(m, 'gyro_bias_dps')),
                   ('Acceleration std XYZ (g)', lambda m: vector(m, 'accel_std_g')),
                   ('Gyro std XYZ (°/s)', lambda m: vector(m, 'gyro_std_dps')),
                   ('Fault rows / max FIFO bytes', lambda m: f"{m['read_faults']} / {m['max_fifo_bytes']}")]
        for idx, (title, formatter) in enumerate(entries):
            row_values = [
                formatter(report.get(side, {})) if side in calibrated_sides
                else ('Not present (skipped)' if idx == 0 else '—')
                for side in ('left', 'right')
            ]
            table.insert('', 'end', text=title, values=row_values)
        table.pack(fill='x', pady=6)
        details = tk.Text(content, height=6, wrap='word', font=('Segoe UI', 10))
        details.pack(fill='both', expand=True, pady=6)
        limits = report['limits']
        if report['passed']:
            side_summary = '' if len(calibrated_sides) == 2 else f" ({', '.join(sorted(calibrated_sides))} IMU only)"
            gps_note = 'GPS confirmation is optional while Allow without GPS is enabled.' if self.allow_no_gps.get() else 'GPS confirmation is a separate step.'
            lead = f'Baseline accepted{side_summary}. {gps_note}\n'
        else:
            lead = '\n'.join(report['errors']) + '\n'
        details.insert('end', lead +
                       f"Limits: gravity {limits['gravity_min_g']}–{limits['gravity_max_g']} g; accel std ≤ {limits['accel_std_g']} g; "
                       f"gyro std ≤ {limits['gyro_std_dps']} °/s; gyro bias ≤ {limits['gyro_bias_dps']} °/s; coverage ≥ {limits['minimum_coverage']:.0%}.\n"
                       'Original counts remain unchanged. Baseline/profile are saved with each run. This does not calibrate GPS, yaw or accelerometer scale.')
        details.configure(state='disabled')
        buttons = ttk.Frame(content)
        buttons.pack(fill='x')
        ttk.Button(buttons, text='Continue' if report['passed'] else 'Close', command=window.destroy).pack(side='right')
        def retry():
            window.destroy()
            self.tabs.select(1)
            if str(self.calibrate_button['state']) == 'normal':
                self.calibrate()
        button = ttk.Button(buttons, text='Repeat baseline' if report['passed'] else 'Retry baseline', command=retry)
        button.pack(side='right', padx=8)
        self.enable(button, bool(self.worker and self.worker.is_alive() and self.latest.get('sensors_ready') and
                                 not self.latest.get('recording') and self.attested.get()))

    def draw(self, values):
        for i, text in enumerate((self.left_text, self.right_text)):
            current = values[i] if values else None
            side = 'Left' if i == 0 else 'Right'
            if current:
                text.set(f'{side} accel g: X {current[0]:+.3f} Y {current[1]:+.3f} Z {current[2]:+.3f}\n'
                         f'Gyro °/s: X {current[3]:+.2f} Y {current[4]:+.2f} Z {current[5]:+.2f}')
            else:
                text.set(f'{side}: waiting for valid data')
        if values is None:
            for trace in self.traces:
                trace.clear()
            self.render_graphs()

    def accept_preview(self, batch):
        if not self.preview_visible:
            return
        if batch['epoch'] != self.preview_epoch:
            self.preview_epoch = batch['epoch']
            self.preview_sequence = None
            for trace in self.traces:
                trace.clear()
        for seq, lt, rt, left, right, lok, rok in batch['rows']:
            if self.preview_sequence is not None and seq != self.preview_sequence+1:
                for trace, tick in zip(self.traces, (lt, rt)):
                    trace.append((tick/1e6, None))
            self.preview_sequence = seq
            for trace, tick, values, flag in zip(self.traces, (lt, rt), (left, right), (lok, rok)):
                if flag == 0:
                    continue
                stamp = tick/1e6
                if trace and stamp-trace[-1][0] > .02:
                    trace.append((stamp, None))
                trace.append((stamp, values if flag == 1 else None))
        self.render_graphs()

    def _on_graph_limit_change(self):
        if self.graph_fixed_limits.get():
            acc = max(0.5, float(self.accel_limit_g.get()))
            gyr = max(10.0, float(self.gyro_limit_dps.get()))
            self.graph_limits_text.set(f'Graph limits: Fixed ±{acc:g} g / ±{gyr:g} °/s (L=R)')
        else:
            mode = 'L=R synced' if self.sync_graph_limits.get() else 'Independent'
            self.graph_limits_text.set(f'Graph limits: Auto ({mode})')
        self.render_graphs()

    def show_graph_limits(self):
        if self.graph_limits_window and self.graph_limits_window.winfo_exists():
            self.graph_limits_window.lift()
            return
        win = self.graph_limits_window = tk.Toplevel(self.root)
        win.title('Live Graph Y-Axis Limits')
        win.resizable(False, False)
        win.transient(self.root)
        body = ttk.Frame(win, padding=12)
        body.pack(fill='both', expand=True)

        mode_var = tk.StringVar(value='fixed' if self.graph_fixed_limits.get() else 'auto')
        acc_var = tk.StringVar(value=f'{self.accel_limit_g.get():g}')
        gyr_var = tk.StringVar(value=f'{self.gyro_limit_dps.get():g}')
        sync_var = tk.BooleanVar(value=self.sync_graph_limits.get())

        ttk.Radiobutton(body, text='Auto scale', variable=mode_var, value='auto').grid(row=0, column=0, columnspan=2, sticky='w')
        ttk.Checkbutton(body, text='Keep Left and Right on identical Y-axis limits', variable=sync_var).grid(
            row=1, column=0, columnspan=2, sticky='w', padx=(18, 0), pady=(2, 8)
        )
        ttk.Radiobutton(body, text='Fixed symmetric limits (same for Left & Right):', variable=mode_var, value='fixed').grid(
            row=2, column=0, columnspan=2, sticky='w', pady=(0, 4)
        )
        ttk.Label(body, text='Accel ± (g):').grid(row=3, column=0, sticky='w', padx=(18, 6), pady=3)
        acc_combo = ttk.Combobox(body, textvariable=acc_var, values=('2', '4', '8', '16', '30'), width=10)
        acc_combo.grid(row=3, column=1, sticky='w', pady=3)
        ttk.Label(body, text='Gyro ± (°/s):').grid(row=4, column=0, sticky='w', padx=(18, 6), pady=3)
        gyr_combo = ttk.Combobox(body, textvariable=gyr_var, values=('50', '100', '250', '500', '1000', '2000'), width=10)
        gyr_combo.grid(row=4, column=1, sticky='w', pady=3)

        def apply_limits():
            self.sync_graph_limits.set(sync_var.get())
            if mode_var.get() == 'fixed':
                try:
                    acc = float(acc_var.get())
                    gyr = float(gyr_var.get())
                    if acc <= 0 or gyr <= 0:
                        raise ValueError
                except ValueError:
                    messagebox.showwarning('Invalid limits', 'Enter positive numbers for Accel (g) and Gyro (°/s).', parent=win)
                    return
                self.accel_limit_g.set(acc)
                self.gyro_limit_dps.set(gyr)
                self.graph_fixed_limits.set(True)
            else:
                self.graph_fixed_limits.set(False)
            self._on_graph_limit_change()
            win.destroy()

        btns = ttk.Frame(body)
        btns.grid(row=5, column=0, columnspan=2, sticky='e', pady=(10, 0))
        ttk.Button(btns, text='Cancel', command=win.destroy).pack(side='right')
        ttk.Button(btns, text='Apply', style='Action.TButton', command=apply_limits).pack(side='right', padx=(0, 6))

    def _graph_y_bounds(self, i):
        offset = 0 if i < 2 else 3
        if self.graph_fixed_limits.get():
            limit = max(0.5, float(self.accel_limit_g.get())) if offset == 0 else max(10.0, float(self.gyro_limit_dps.get()))
            return -limit, limit
        if self.sync_graph_limits.get():
            traces = self.traces
        else:
            traces = (self.traces[i % 2],)
        readings = [v for tr in traces for _, values in tr if values for v in values[offset:offset+3]]
        lo, hi = min([0.]+readings), max([1. if offset == 0 else .1]+readings)
        margin = max((hi-lo)*.1, .05)
        return lo-margin, hi+margin

    def render_graphs(self):
        if not self.preview_visible:
            return
        end = max((trace[-1][0] for trace in self.traces if trace), default=0.)
        for trace in self.traces:
            while trace and trace[0][0] < end-10:
                trace.popleft()
        for i, canvas in enumerate(self.canvases):
            trace = self.traces[i%2]
            offset = 0 if i < 2 else 3
            canvas.delete('all')
            width, height = max(canvas.winfo_width(), 100), max(canvas.winfo_height(), 60)
            left, top, pw, ph = 48, 17, max(width-60, 20), max(height-37, 15)
            lo, hi = self._graph_y_bounds(i)
            for fraction in (0., .5, 1.):
                y = top+fraction*ph
                canvas.create_line(left, y, left+pw, y, fill='#e5eaf1')
                canvas.create_text(left-4, y, text=f'{hi-fraction*(hi-lo):.2f}', anchor='e', fill='#536174', font=('Segoe UI', 8))
                x = left+fraction*pw
                canvas.create_text(x, height-8, text=f'{-10+10*fraction:.0f} s', fill='#536174', font=('Segoe UI', 8))
            for axis, color in enumerate(('#2368c4', '#228466', '#cb7621')):
                canvas.create_text(left+axis*46, 7, text='XYZ'[axis], fill=color, anchor='w', font=('Segoe UI', 8, 'bold'))
                segment, bucket = [], []
                last_pixel = None
                def flush_bucket():
                    if bucket:
                        # Keep extrema in time order rather than averaging away impacts.
                        chosen = sorted({min(range(len(bucket)), key=lambda k: bucket[k][1]),
                                         max(range(len(bucket)), key=lambda k: bucket[k][1])})
                        for k in chosen:
                            x, value = bucket[k]
                            clamped = max(lo, min(hi, value))
                            segment.extend((left+x, top+(hi-clamped)/(hi-lo)*ph))
                        bucket.clear()
                def flush_segment():
                    flush_bucket()
                    if len(segment) >= 4:
                        canvas.create_line(*segment, fill=color, width=1.5)
                    elif segment:
                        x, y = segment
                        canvas.create_oval(x-1, y-1, x+1, y+1, fill=color, outline=color)
                    segment.clear()
                for stamp, values in trace:
                    if values is None:
                        flush_segment()
                        last_pixel = None
                        continue
                    x = max(0, min(pw, (stamp-(end-10))/10*pw))
                    pixel = int(x)
                    if last_pixel is not None and pixel != last_pixel:
                        flush_bucket()
                    bucket.append((x, values[offset+axis]))
                    last_pixel = pixel
                flush_segment()

    def update_preview(self, state):
        self.sensor_text.set(f"Left IMU: {'live' if state.get('left_ok') else 'waiting/error'}     "
                             f"Right IMU: {'live' if state.get('right_ok') else 'waiting/error'}")
        gps = state.get('gps')
        if gps and state.get('gps_live'):
            self.speed_text.set(f"{gps['speed']:.1f} km/h")
            sat_part = f" · {state['gps_satellites']} sats" if state.get('gps_satellites') is not None else ''
            self.gps_text.set(f"GPS: valid · latitude {gps['lat']:.6f} · longitude {gps['lon']:.6f} · {gps['speed']:.1f} km/h{sat_part}"+
                              (f" · received {state['gps_age_s']:.1f} s ago" if state.get('gps_age_s') is not None else ''))
        else:
            self.speed_text.set('— km/h')
            nmea_count = state.get('gps_nmea_count', 0)
            err_count = state.get('gps_error_count', 0)
            sats = state.get('gps_satellites')
            if state.get('gps_rx_live'):
                sat_part = f" · {sats} sats" if sats is not None else ''
                self.gps_text.set(f"GPS: module detected (no fix yet · {nmea_count} NMEA{sat_part}) · latitude — · longitude —")
            elif err_count and not nmea_count:
                self.gps_text.set(f"GPS: garbled data ({err_count} errors · check 38400 baud) · latitude — · longitude —")
            else:
                self.gps_text.set('GPS: waiting / invalid / stale · latitude — · longitude —')
        self.update_gps_log(state)
        self.map_view.update_fix(gps, state.get('gps_live'))
        self.preview_text.set('X blue · Y green · Z orange · 10 s history · nominal 375 Hz/IMU · up to 20 FPS · '+
                              ('baseline corrected' if state.get('calibration_ready') else 'uncorrected')+' · original counts saved')
        message = state.get('calibration_message', 'Waiting for live data')
        if state.get('calibration_ready') and not state.get('confirmed'):
            message = state.get('confirmation_message', message)
        self.calibration_text.set(message)
        active = state.get('active_section')
        if active:
            start = active.get('start_device_us')
            elapsed = max(0., ((state.get('device_us') or 0)-start)/1e6) if start is not None else None
            self.annotation_text.set(f"Active: {active['label'].replace('_', ' ')} · "+
                                     (f"{elapsed:.1f} s" if elapsed is not None else 'awaiting timestamp'))
        else:
            self.annotation_text.set('No active section · '+state.get('last_annotation', 'unmarked data remain unlabeled'))
        q = state.get('quality', {})
        if state.get('recording'):
            tags = []
            if state.get('run_calibrated') is False:
                tags.append('UNCALIBRATED')
            elif state.get('run_baseline_reused'):
                tags.append('REUSED BASELINE')
            run_imus = state.get('run_active_imus') or ()
            if len(run_imus) == 1:
                tags.append(f'{run_imus[0].upper()} ONLY')
            if not state.get('gps_live'):
                tags.append('NO GPS')
            prefix = f"REC [{' · '.join(tags)}]" if tags else 'REC'
            self.quality_text.set(f"{prefix} · {q.get('duration_s', 0):.0f} s · {q.get('sample_rows', 0):,} rows · "
                                  f"gaps {q.get('sequence_gaps', 0)} · drops {q.get('queue_drops_during_run', 0)} · IMU errors {q.get('rows_with_bus_error', 0)} · "
                                  f"L/R {q.get('left_observed_hz') or 0:.1f}/{q.get('right_observed_hz') or 0:.1f} Hz · "
                                  f"GPS {q.get('sample_gps_coverage', 0):.0%}")
        elif not self.busy:
            if state.get('can_start'):
                tags = []
                if not state.get('will_use_calibration'):
                    tags.append('uncalibrated')
                elif state.get('baseline_reused'):
                    tags.append('reused baseline')
                active_imus = state.get('active_sides') or ()
                if len(active_imus) == 1:
                    tags.append(f'{active_imus[0].title()} IMU only')
                if not state.get('gps_ready'):
                    tags.append('no GPS')
                self.quality_text.set('Ready to start' + (f" ({' · '.join(tags)})" if tags else ''))
            else:
                self.quality_text.set(state.get('start_message') or 'Calibrate and confirm before starting')
        values = state.get('values')
        self.draw([value if state.get(f'{side}_ok') else None
                   for side, value in zip(('left', 'right'), values)] if values else None)

    def handle_event(self, event, value):
        if event == 'connected':
            self.connection_text.set(f'Connected · {value}')
            self.log(f'Connected to {value}')
        elif event == 'log':
            self.log(value)
        elif event == 'marker_acknowledged':
            req_rev = self.pending_id_clears.pop(value.get('request_id'), None)
            if value.get('action') == 'mark' and value.get('label') in ('pothole', 'speed_bump'):
                if self.auto_clear_id.get() and req_rev is not None and self.condition_revision == req_rev:
                    self.condition.set('')
                self.flash_button(value['label'])
        elif event == 'calibration_finished':
            self.report = value
            self.log(('Baseline passed; review report and confirm' if self.allow_no_gps.get()
                      else 'Baseline passed; review report and confirm GPS')
                     if value['passed'] else 'Baseline failed: '+'; '.join(value['errors']))
            self.show_report()
        elif event == 'baseline_applied':
            self.report = value
        elif event == 'options_synced':
            if 'allow_uncalibrated' in value:
                self.allow_uncalibrated.set(bool(value['allow_uncalibrated']))
            if 'allow_partial_imu' in value:
                self.allow_partial_imu.set(bool(value['allow_partial_imu']))
        elif event == 'started':
            self.busy = False
            self.pending_id_clears.clear()
            self.status_text.set(f'Saving: {value}')
            self.log(f'Recording started: {value}')
        elif event == 'finished':
            self.busy = False
            self.latest['recording'] = False
            self.pending_id_clears.clear()
            q = value['quality']
            self.status_text.set(f"Saved {value['status']}: {value['path']}")
            self.log(f"Saved {value['status']}: {q['sample_rows']} rows → {value['path']} · {value.get('reason', '')}")
            self.name.set(next_suggested_run_name(self.output, value.get('name')))
            if value.get('status') == 'complete':
                self.condition.set('')
            if not self.closing:
                imus = ', '.join(value.get('active_imus_at_start', ['left', 'right']))
                if not value.get('calibrated_at_start', True):
                    calibrated = 'no (uncalibrated)'
                elif value.get('baseline_reused'):
                    calibrated = 'yes (reused baseline)'
                else:
                    calibrated = 'yes'
                gps_start = 'yes' if value.get('gps_ready_at_start', True) else 'no'
                messagebox.showinfo('Run saved', f"Status: {value['status']}\n"
                                    f"IMUs at start: {imus} · Calibrated: {calibrated} · GPS at start: {gps_start}\n"
                                    f"Rows: {q['sample_rows']:,}\nGaps: {q['sequence_gaps']}\n"
                                    f"L/R rate: {q.get('left_observed_hz') or 0:.1f}/{q.get('right_observed_hz') or 0:.1f} Hz\n"
                                    f"IMU error rows: {q['rows_with_bus_error']}\nGPS coverage: {q['sample_gps_coverage']:.1%}\n"
                                    f"Unacknowledged markers: {len(value['unacknowledged_markers'])}\n\n"
                                    f"{value['path']}\n\nReview annotations and quality before accepting for training.", parent=self.root)
        elif event in {'warning', 'error'}:
            self.busy = False
            self.status_text.set(str(value))
            self.log(f'{event.upper()}: {value}')
            if not self.closing:
                (messagebox.showerror if event == 'error' else messagebox.showwarning)('TrackSense', str(value), parent=self.root)
        elif event == 'disconnected':
            self.latest = {}
            self.busy = False
            self.pending_id_clears.clear()
            self.preview_visible = None
            self.map_view.clear()
            self.speed_text.set('— km/h')
            self.log('Disconnected. Check the saved-run result above; reconnect requires a new baseline.')
            self.connection_text.set('Disconnected · recalibrate after reconnecting')
            self.sensor_text.set('Left IMU: disconnected     Right IMU: disconnected')
            self.gps_text.set('GPS: disconnected · latitude — · longitude —')
            self.gps_log_status.set('Disconnected. Connect to view live GPS NMEA output.')
            self.calibration_text.set('Reconnect and calibrate before the next run.')
            self.draw(None)

    def poll(self):
        self.sync_visibility()
        if self.worker:
            try:
                self.accept_preview(self.worker.preview_batches.get_nowait())
            except queue.Empty:
                pass
            updated = False
            try:
                while True:
                    self.latest = self.worker.snapshots.get_nowait()
                    updated = True
            except queue.Empty:
                pass
            if updated:
                self.update_preview(self.latest)
            try:
                while True:
                    self.handle_event(*self.worker.events.get_nowait())
            except queue.Empty:
                pass
        self.refresh_state()
        if self.closing and not (self.worker and self.worker.is_alive()):
            self.clear_flashes()
            self._clear_shortcut_bindings()
            self.map_view.close()
            self.root.destroy()
            return
        self.root.after(50, self.poll)

    def close(self):
        if self.closing:
            return
        if self.latest.get('recording') and not messagebox.askyesno(
                'Finish recording?', 'Stop, save the current run and close TrackSense?', parent=self.root):
            return
        self.closing = True
        self.clear_flashes()
        if self.worker and self.worker.is_alive():
            self.worker.submit('disconnect')
            self.status_text.set('Saving before closing; leave the application open…')
        else:
            self._clear_shortcut_bindings()
            self.map_view.close()
            self.root.destroy()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=DEFAULT_OUTPUT,
                        help='Dataset runs directory (default is independent of terminal location)')
    args = parser.parse_args()
    root = tk.Tk()
    RecorderGUI(root, args.output)
    root.mainloop()


if __name__ == '__main__':
    main()
