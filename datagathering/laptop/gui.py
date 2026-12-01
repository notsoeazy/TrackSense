"""TrackSense desktop recorder for Linux and Windows; run with Python 3.11 or newer."""
from collections import deque
import argparse
from pathlib import Path
import queue
import tkinter as tk
from tkinter import messagebox, ttk

from capture import DEFAULT_OUTPUT, SerialWorker, next_run_number


class RecorderGUI:
    def __init__(self, root, output=DEFAULT_OUTPUT):
        self.root = root
        self.output = Path(output).resolve()
        self.worker = None
        self.latest = {}
        self.closing = False
        self.busy = False
        self.traces = (deque(maxlen=150), deque(maxlen=150))
        root.title('TrackSense · Data gathering')
        root.geometry(f'980x{min(790, max(700, root.winfo_screenheight()-90))}')
        root.minsize(880, 700)
        root.protocol('WM_DELETE_WINDOW', self.close)
        style = ttk.Style(root)
        style.theme_use('clam')
        style.configure('TFrame', background='#f3f5f8')
        style.configure('TLabel', background='#f3f5f8', foreground='#19283b', font=('Segoe UI', 10))
        style.configure('Title.TLabel', font=('Segoe UI', 22, 'bold'))
        style.configure('Muted.TLabel', foreground='#536174')
        style.configure('TButton', padding=(12, 6), font=('Segoe UI', 10))
        style.configure('Action.TButton', background='#185cbd', foreground='white')
        style.map('Action.TButton', background=[('disabled', '#d7dce4'), ('active', '#124b9d')],
                  foreground=[('disabled', '#657286')])
        style.configure('Label.TButton', padding=(12, 10), font=('Segoe UI', 12, 'bold'))
        style.configure('TLabelframe', background='#f3f5f8')
        style.configure('TLabelframe.Label', background='#f3f5f8', foreground='#263b54', font=('Segoe UI', 10, 'bold'))
        style.configure('TCheckbutton', background='#f3f5f8', font=('Segoe UI', 10))
        self.port = tk.StringVar()
        self.name = tk.StringVar(value=f'Run {next_run_number(self.output)}')
        self.notes = tk.StringVar()
        self.condition = tk.StringVar()
        self.attested = tk.BooleanVar()
        self.connection_text = tk.StringVar(value='Disconnected')
        self.sensor_text = tk.StringVar(value='Left IMU: waiting     Right IMU: waiting')
        self.gps_text = tk.StringVar(value='GPS: waiting for a valid fix · latitude — · longitude —')
        self.calibration_text = tk.StringVar(value='Park level, engine off, and align both forward axes before calibrating.')
        self.annotation_text = tk.StringVar(value='Start a run to add labels. Unmarked intervals remain unlabeled.')
        self.quality_text = tk.StringVar(value='Not recording')
        self.status_text = tk.StringVar(value=f'Datasets: {self.output}')
        self.left_text = tk.StringVar(value='No data')
        self.right_text = tk.StringVar(value='No data')

        outer = ttk.Frame(root, padding=(20, 10))
        outer.pack(fill='both', expand=True)
        outer.columnconfigure(0, weight=1)
        ttk.Label(outer, text='TrackSense', style='Title.TLabel').grid(row=0, column=0, sticky='w')
        ttk.Label(outer, text='Continuous USB recording · two IMUs + GNSS', style='Muted.TLabel').grid(row=1, column=0, sticky='w', pady=(0, 10))
        connection = ttk.Frame(outer)
        connection.grid(row=2, column=0, sticky='ew')
        ttk.Label(connection, text='Serial port').pack(side='left', padx=(0, 8))
        self.ports = ttk.Combobox(connection, textvariable=self.port, width=32, state='readonly')
        self.ports.pack(side='left', padx=(0, 6))
        self.refresh_button = ttk.Button(connection, text='Refresh', command=self.refresh_ports)
        self.refresh_button.pack(side='left', padx=(0, 6))
        self.connect_button = ttk.Button(connection, text='Connect', command=self.connect)
        self.connect_button.pack(side='left')
        ttk.Label(connection, textvariable=self.connection_text, style='Muted.TLabel').pack(side='right')

        setup = ttk.Frame(outer)
        setup.grid(row=3, column=0, sticky='ew', pady=(10, 0))
        setup.columnconfigure(3, weight=1)
        ttk.Label(setup, text='Run name').grid(row=0, column=0, padx=(0, 8))
        self.name_entry = ttk.Entry(setup, textvariable=self.name, width=22)
        self.name_entry.grid(row=0, column=1, padx=(0, 16))
        ttk.Label(setup, text='Notes (optional)').grid(row=0, column=2, padx=(0, 8))
        self.notes_entry = ttk.Entry(setup, textvariable=self.notes)
        self.notes_entry.grid(row=0, column=3, sticky='ew')

        readiness = ttk.LabelFrame(outer, text='1  Check sensors and calibrate', padding=8)
        readiness.grid(row=4, column=0, sticky='ew', pady=6)
        readiness.columnconfigure(0, weight=1)
        ttk.Label(readiness, textvariable=self.sensor_text).grid(row=0, column=0, sticky='w')
        ttk.Label(readiness, textvariable=self.gps_text).grid(row=1, column=0, sticky='w', pady=(6, 6))
        self.check = ttk.Checkbutton(readiness, variable=self.attested,
                                    text='Level ground · engine off · fixed mounts · forward axes aligned')
        self.check.grid(row=2, column=0, sticky='w')
        controls = ttk.Frame(readiness)
        controls.grid(row=3, column=0, sticky='ew', pady=(8, 0))
        self.calibrate_button = ttk.Button(controls, text='Calibrate · 20 s', command=self.calibrate)
        self.calibrate_button.pack(side='left', padx=(0, 8))
        self.confirm_button = ttk.Button(controls, text='Confirm IMU + GPS', command=self.confirm)
        self.confirm_button.pack(side='left', padx=(0, 12))
        ttk.Label(controls, textvariable=self.calibration_text, wraplength=495,
                  style='Muted.TLabel').pack(side='left', fill='x', expand=True)

        preview = ttk.LabelFrame(outer, text='Live preview · acceleration in g; corrected after calibration; raw values saved', padding=8)
        preview.grid(row=5, column=0, sticky='nsew')
        outer.rowconfigure(5, weight=1)
        preview.columnconfigure(0, weight=1)
        preview.columnconfigure(1, weight=1)
        preview.rowconfigure(1, weight=1)
        ttk.Label(preview, textvariable=self.left_text).grid(row=0, column=0, sticky='w', padx=5)
        ttk.Label(preview, textvariable=self.right_text).grid(row=0, column=1, sticky='w', padx=5)
        self.canvases = []
        for i in range(2):
            canvas = tk.Canvas(preview, height=60, background='#ffffff', highlightthickness=0)
            canvas.grid(row=1, column=i, sticky='nsew', padx=5, pady=(5, 0))
            self.canvases.append(canvas)
        ttk.Label(preview, text='X blue · Y green · Z orange · display sampled at 5 Hz; full-rate recording continues',
                  style='Muted.TLabel').grid(row=2, column=0, columnspan=2, sticky='w', padx=5, pady=(5, 0))

        labels = ttk.LabelFrame(outer, text='2  Tap to label while recording', padding=8)
        labels.grid(row=6, column=0, sticky='ew', pady=6)
        for i in range(4):
            labels.columnconfigure(i, weight=1)
        self.label_buttons = []
        for i, (text, label) in enumerate((('Pothole', 'pothole'), ('Speed Bump', 'speed_bump'),
                                           ('Normal Road', 'normal'), ('Bad Road', 'bad_road'))):
            button = ttk.Button(labels, text=text, style='Label.TButton',
                                command=lambda value=label: self.annotate(value))
            button.grid(row=0, column=i, sticky='ew', padx=(0 if i == 0 else 5, 0))
            self.label_buttons.append(button)
        extras = ttk.Frame(labels)
        extras.grid(row=1, column=0, columnspan=4, sticky='ew', pady=(8, 5))
        self.end_button = ttk.Button(extras, text='End Section', command=lambda: self.annotate('end'))
        self.end_button.pack(side='left', padx=(0, 6))
        self.undo_button = ttk.Button(extras, text='Undo Last Label', command=lambda: self.send('undo'))
        self.undo_button.pack(side='left', padx=(0, 12))
        ttk.Label(extras, text='Defect ID (optional)').pack(side='left', padx=(0, 6))
        ttk.Entry(extras, textvariable=self.condition, width=18).pack(side='left')
        ttk.Label(labels, textvariable=self.annotation_text, style='Muted.TLabel', wraplength=880).grid(row=2, column=0, columnspan=4, sticky='w')

        recording = ttk.Frame(outer)
        recording.grid(row=7, column=0, sticky='ew')
        self.start_button = ttk.Button(recording, text='Start Run', style='Action.TButton', command=self.start)
        self.start_button.pack(side='left', padx=(0, 8))
        self.stop_button = ttk.Button(recording, text='Stop Run', command=self.stop)
        self.stop_button.pack(side='left', padx=(0, 12))
        ttk.Label(recording, textvariable=self.quality_text, wraplength=650).pack(side='left')
        ttk.Label(outer, textvariable=self.status_text, wraplength=900, style='Muted.TLabel').grid(row=8, column=0, sticky='w', pady=(10, 0))
        self.refresh_ports()
        self.refresh_state()
        root.after(100, self.poll)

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
        self.attested.set(False)
        for trace in self.traces:
            trace.clear()
        self.worker = SerialWorker(self.port.get(), self.output)
        self.worker.start()
        self.connection_text.set('Connecting…')
        self.refresh_state()

    def send(self, action, **details):
        if self.worker and self.worker.is_alive():
            self.worker.submit(action, **details)

    def calibrate(self):
        if self.attested.get():
            self.send('calibrate')

    def confirm(self):
        self.send('confirm', attested=self.attested.get())

    def start(self):
        self.busy = True
        self.send('start', name=self.name.get(), notes=self.notes.get())
        self.refresh_state()

    def stop(self):
        self.busy = True
        self.send('stop')
        self.status_text.set('Finishing files and waiting for marker acknowledgements…')
        self.refresh_state()

    def annotate(self, label):
        self.send('annotate', label=label, condition=self.condition.get())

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
        self.enable(self.notes_entry, stopped)
        self.enable(self.check, stopped and not state.get('calibrating'))
        self.enable(self.calibrate_button, alive and stopped and state.get('sensors_ready') and
                    self.attested.get() and not state.get('calibrating'))
        self.enable(self.confirm_button, alive and stopped and state.get('can_confirm') and self.attested.get())
        self.enable(self.start_button, alive and stopped and state.get('confirmed') and
                    state.get('sensors_ready') and state.get('gps_ready'))
        self.enable(self.stop_button, labels)
        for button in self.label_buttons:
            self.enable(button, labels)
        self.enable(self.end_button, labels and state.get('active_section'))
        self.enable(self.undo_button, labels and state.get('undo_available'))

    def draw(self, values):
        for i, (canvas, trace, text) in enumerate(zip(self.canvases, self.traces, (self.left_text, self.right_text))):
            current = values[i] if values else None
            trace.append(current[:3] if current else None)
            side = 'Left' if i == 0 else 'Right'
            if current:
                text.set(f'{side}: X {current[0]:+.3f}   Y {current[1]:+.3f}   Z {current[2]:+.3f} g')
            else:
                text.set(f'{side}: waiting for valid data')
            canvas.delete('all')
            width, height = max(canvas.winfo_width(), 10), max(canvas.winfo_height(), 40)
            canvas.create_line(0, height/2, width, height/2, fill='#e5eaf1')
            scale = max(1.2, max((abs(x) for item in trace if item for x in item), default=1.2))
            for axis, color in enumerate(('#2368c4', '#228466', '#cb7621')):
                segment = []
                for n, item in enumerate(trace):
                    if item is None:
                        if len(segment) >= 4:
                            canvas.create_line(*segment, fill=color, width=2)
                        segment = []
                    else:
                        segment.extend((n*width/149, height/2-item[axis]*(height*.43)/scale))
                if len(segment) >= 4:
                    canvas.create_line(*segment, fill=color, width=2)

    def update_preview(self, state):
        self.sensor_text.set(f"Left IMU: {'live' if state.get('left_ok') else 'waiting/error'}     "
                             f"Right IMU: {'live' if state.get('right_ok') else 'waiting/error'}")
        gps = state.get('gps')
        if gps and state.get('gps_ready'):
            self.gps_text.set(f"GPS: valid · latitude {gps['lat']:.6f} · longitude {gps['lon']:.6f} · {gps['speed']:.1f} km/h")
        else:
            self.gps_text.set('GPS: waiting / invalid / stale · latitude — · longitude —')
        message = state.get('calibration_message', 'Waiting for live data')
        if state.get('calibration_ready') and not state.get('confirmed'):
            message = state.get('confirmation_message', message)
        self.calibration_text.set(message)
        active = state.get('active_section')
        self.annotation_text.set((f"Active section: {active['label']} · " if active else '') + state.get('last_annotation', ''))
        q = state.get('quality', {})
        if state.get('recording'):
            self.quality_text.set(f"Recording · {q.get('duration_s', 0):.0f} s · {q.get('sample_rows', 0):,} samples · "
                                  f"gaps {q.get('sequence_gaps', 0)} · IMU errors {q.get('rows_with_bus_error', 0)} · "
                                  f"GPS {q.get('sample_gps_coverage', 0):.0%}")
        elif not self.busy:
            self.quality_text.set('Ready to start' if state.get('confirmed') else 'Calibrate and confirm before starting')
        values = state.get('values') if state.get('sensors_ready') else None
        self.draw(values)

    def handle_event(self, event, value):
        if event == 'connected':
            self.connection_text.set(f'Connected · {value}')
        elif event == 'started':
            self.busy = False
            self.status_text.set(f'Saving: {value}')
        elif event == 'finished':
            self.busy = False
            self.latest['recording'] = False
            q = value['quality']
            self.status_text.set(f"Saved {value['status']}: {value['path']}")
            self.name.set(f'Run {next_run_number(self.output)}')
            self.condition.set('')
            if not self.closing:
                messagebox.showinfo('Run saved', f"Status: {value['status']}\n"
                                    f"Samples: {q['sample_rows']:,}\nGaps: {q['sequence_gaps']}\n"
                                    f"IMU error rows: {q['rows_with_bus_error']}\nGPS coverage: {q['sample_gps_coverage']:.1%}\n"
                                    f"Unacknowledged markers: {len(value['unacknowledged_markers'])}\n\n"
                                    f"{value['path']}\n\nReview annotations and quality before accepting for training.", parent=self.root)
        elif event in {'warning', 'error'}:
            self.busy = False
            self.status_text.set(str(value))
            if not self.closing:
                (messagebox.showerror if event == 'error' else messagebox.showwarning)('TrackSense', str(value), parent=self.root)
        elif event == 'disconnected':
            self.latest = {}
            self.busy = False
            self.connection_text.set('Disconnected · recalibrate after reconnecting')
            self.sensor_text.set('Left IMU: disconnected     Right IMU: disconnected')
            self.gps_text.set('GPS: disconnected · latitude — · longitude —')
            self.calibration_text.set('Reconnect and calibrate before the next run.')
            self.draw(None)

    def poll(self):
        if self.worker:
            try:
                while True:
                    self.latest = self.worker.snapshots.get_nowait()
                    self.update_preview(self.latest)
            except queue.Empty:
                pass
            try:
                while True:
                    self.handle_event(*self.worker.events.get_nowait())
            except queue.Empty:
                pass
        self.refresh_state()
        if self.closing and not (self.worker and self.worker.is_alive()):
            self.root.destroy()
            return
        self.root.after(100, self.poll)

    def close(self):
        if self.closing:
            return
        if self.latest.get('recording') and not messagebox.askyesno(
                'Finish recording?', 'Stop, save the current run and close TrackSense?', parent=self.root):
            return
        self.closing = True
        if self.worker and self.worker.is_alive():
            self.worker.submit('disconnect')
            self.status_text.set('Saving before closing; leave the application open…')
        else:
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
