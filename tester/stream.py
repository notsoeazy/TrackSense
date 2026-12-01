"""Read-only IMU streams and orientation estimation, shared by the tester UI/tests."""
from collections import deque
import csv
import json
import math
from pathlib import Path
import queue
import sys
import threading
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'datagathering/laptop'))
from calibration import CALIBRATION_SECONDS, stationary_result
from telemetry import SAMPLE_FIELDS, parse_sample
from geometry import Displacement, Orientation, angles

SIDES = (('left', 8, 4, 1), ('right', 14, 5, 2))


def validate_info(info):
    if not isinstance(info, dict) or info.get('schema') != 1 or not isinstance(info.get('boot_id'), str) or not info['boot_id']:
        raise RuntimeError('Unsupported firmware INFO; upload TrackSenseViewer or TrackSenseCapture')
    for key in ('poll_hz', 'accel_lsb_per_g', 'gyro_lsb_per_dps'):
        value = info.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
            raise RuntimeError(f'Invalid device scale/rate: {key}')
    if info.get('firmware') == 'tracksense-viewer-1':
        if any(not isinstance(info.get(k), bool) for k in ('left_ready', 'right_ready')):
            raise RuntimeError('Viewer INFO is missing per-sensor readiness')
        ready = [info['left_ready'], info['right_ready']]
    else:
        ready = [info.get('sensors_ready') is True]*2
    if not any(ready):
        raise RuntimeError('No IMU initialized. Check wiring/addresses; use viewer firmware for one IMU.')
    return ready


def recorded_sample(row):
    values = []
    for i, name in enumerate(SAMPLE_FIELDS):
        value = row[name]
        if value == '' and i >= 8 and row['left_ok' if i < 14 else 'right_ok'] == '0':
            value = '0'
        values.append(value)
    return parse_sample('I,'+','.join(values))


class ViewerModel:
    def __init__(self):
        self.device = None
        self.ready = [False, False]
        self.filters = [Orientation(), Orientation()]
        self.displacements = [Displacement(), Displacement()]
        self.gyro_calibrated = False
        self.xyz_capturing = False
        self.xyz_baseline = []
        self.xyz_sides = ()
        self.xyz_status = 'Experimental XYZ off · calibrate gyro, then start a short estimate.'
        self.host_times = [None, None]
        self.last = None
        self.gaps = self.rejected = 0
        self.calibrating = False
        self.baseline = []
        self.calibration_sides = ()
        self.calibration_text = 'Gyro bias not calibrated. Hold still, then Calibrate gyro (20 s).'
        self.notice = ''

    def set_info(self, info):
        ready = validate_info(info)
        if self.device and info != self.device:
            if info['boot_id'] == self.device['boot_id']:
                raise RuntimeError('Device configuration changed without a clock reset')
            self.__init__()
            self.notice = 'Device restarted: orientation and gyro calibration cleared.'
        self.device, self.ready = dict(info), ready

    def ingest(self, raw, now):
        try:
            line = raw.decode('ascii').strip()
            if line.startswith('B,'):
                self.set_info(json.loads(line[2:]))
            elif line.startswith('I,') and self.device:
                self.sample(parse_sample(line), now)
        except (ValueError, TypeError, KeyError, UnicodeError) as exc:
            self.rejected += 1
            self.notice = f'Rejected data: {exc}'

    def sample(self, row, now):
        if self.last:
            if row[0] <= self.last[0] or row[1] <= self.last[3] or row[6] < self.last[6] or row[7] < self.last[7]:
                raise RuntimeError('Sample clock/counters restarted without INFO; reconnect')
            self.gaps += row[0]-self.last[0]-1
            if row[0] != self.last[0]+1 and self.xyz_active():
                self.stop_xyz('XYZ stopped: a sample gap invalidated the estimate')
        self.last = row
        for i, (_, offset, ok, tick) in enumerate(SIDES):
            if not row[ok]:
                self.filters[i].status = 'read failed / unavailable'
                continue
            if not self.ready[i]:
                raise RuntimeError('Unexpected sensor data contradicts device INFO')
            accel = [x/self.device['accel_lsb_per_g'] for x in row[offset:offset+3]]
            gyro = [x/self.device['gyro_lsb_per_dps'] for x in row[offset+3:offset+6]]
            self.filters[i].update(row[tick], accel, gyro,
                                   gravity_feedback=not any(d.active for d in self.displacements))
            self.host_times[i] = now
        if self.xyz_capturing:
            self.xyz_baseline.append(row)
            elapsed = (row[1]-self.xyz_baseline[0][1])/1e6
            self.xyz_status = f'XYZ origin: keep still {elapsed:.1f}/2 s; then move for up to 5 s.'
            if elapsed >= 2:
                self.xyz_capturing = False
                try:
                    profile = stationary_result(self.xyz_baseline, self.device,
                                                 minimum_seconds=2, sides=self.xyz_sides)
                    for i, (side, _offset, _ok, tick) in enumerate(SIDES):
                        if side in self.xyz_sides:
                            self.displacements[i].start(row[tick], self.filters[i].q,
                                                        profile[side]['accel_mean_g'])
                    self.xyz_status = 'EXPERIMENTAL XYZ tracking · move now · maximum 5 s / 1 m estimate.'
                except ValueError as exc:
                    self.stop_xyz(f'XYZ origin rejected: {exc}')
                self.xyz_baseline = []
        elif any(d.active for d in self.displacements):
            for i, (side, offset, ok, tick) in enumerate(SIDES):
                if side not in self.xyz_sides:
                    continue
                if not row[ok] or not self.filters[i].initialized or not any(row[offset:offset+6]):
                    self.stop_xyz('XYZ stopped: an IMU reading is missing or invalid')
                    break
                self.displacements[i].update(row[tick], self.filters[i].q, self.filters[i].accel)
                if not self.displacements[i].active:
                    self.stop_xyz(self.displacements[i].status)
                    break
            if any(d.active for d in self.displacements):
                elapsed = max((row[SIDES[i][3]]-d.start_tick)/1e6
                              for i, d in enumerate(self.displacements) if d.active)
                remaining = max(0., Displacement.MAX_SECONDS-elapsed)
                self.xyz_status = f'EXPERIMENTAL XYZ · move now · {remaining:.1f} s remaining · estimates drift.'
        if self.calibrating:
            self.baseline.append(row)
            elapsed = (row[1]-self.baseline[0][1])/1e6
            self.calibration_text = f'Keep available IMUs still: {elapsed:.1f}/{CALIBRATION_SECONDS:.0f} s'
            if elapsed >= CALIBRATION_SECONDS:
                self.calibrating = False
                try:
                    profile = stationary_result(self.baseline, self.device, sides=self.calibration_sides)
                    for i, (side, *_rest) in enumerate(SIDES):
                        if side in self.calibration_sides:
                            self.filters[i].bias = profile[side]['gyro_bias_dps']
                            self.filters[i].initialized = False
                    self.gyro_calibrated = True
                    self.calibration_text = 'Gyro bias calibrated; heading restarts from a relative reference.'
                except ValueError as exc:
                    self.calibration_text = f'Calibration rejected: {exc}. Retry.'
                self.baseline = []

    def fresh_sides(self, now):
        if not self.device or not self.last:
            raise ValueError('Waiting for IMU data')
        for i, (_side, _offset, ok, _tick) in enumerate(SIDES):
            if self.ready[i] and (not self.last[ok] or self.host_times[i] is None or now-self.host_times[i] > .5):
                raise ValueError('Every initialized IMU must have fresh valid readings')
        return tuple(side for i, (side, *_rest) in enumerate(SIDES) if self.ready[i])

    def begin_calibration(self, now):
        if self.calibrating:
            raise ValueError('Calibration already in progress')
        self.calibration_sides = self.fresh_sides(now)
        self.stop_xyz('XYZ cleared for gyro calibration', clear=True)
        self.baseline = []
        self.calibrating = True
        self.calibration_text = 'Keep all available IMUs stationary for 20 seconds. GPS not required.'

    def xyz_active(self):
        return self.xyz_capturing or any(d.active for d in self.displacements)

    def begin_xyz(self, now):
        if self.calibrating or self.xyz_active():
            raise ValueError('Finish the current calibration/XYZ capture first')
        if not self.gyro_calibrated:
            raise ValueError('Calibrate gyro for 20 seconds before estimating XYZ')
        sides = self.fresh_sides(now)
        if any(self.ready[i] and not f.initialized for i, f in enumerate(self.filters)):
            raise ValueError('Waiting for usable orientation from gravity')
        self.stop_xyz('Keep still for the 2-second XYZ origin capture', clear=True)
        self.xyz_sides = sides
        self.xyz_capturing = True

    def stop_xyz(self, reason, *, clear=False):
        self.xyz_capturing = False
        self.xyz_baseline = []
        for d in self.displacements:
            if clear:
                d.__init__()
            else:
                d.stop(reason)
        self.xyz_status = reason

    def use_saved_bias(self, calibration):
        for i, (side, *_rest) in enumerate(SIDES):
            if side not in calibration:
                continue
            bias = calibration[side].get('gyro_bias_dps')
            if not isinstance(bias, list) or len(bias) != 3 or not all(
                    isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) for x in bias):
                raise ValueError('Invalid saved gyroscope bias')
            self.filters[i].bias = bias
        self.gyro_calibrated = all(side in calibration for i, (side, *_rest) in enumerate(SIDES) if self.ready[i])
        self.calibration_text = 'Replay uses saved gyro biases; original board tilt remains visible.'

    def snapshot(self, now):
        sensors = []
        for i, f in enumerate(self.filters):
            fresh = self.host_times[i] is not None and now-self.host_times[i] <= .5
            healthy = bool(self.last and self.last[4+i] and fresh)
            sensors.append({'q': list(f.q), 'accel': list(f.accel), 'gyro': list(f.gyro),
                            'angles': angles(f.q), 'bias': list(f.bias), 'ready': self.ready[i],
                            'has_measurement': f.tick is not None,
                            'gap_resets': f.gap_resets,
                            'position_m': list(self.displacements[i].position),
                            'velocity_mps': list(self.displacements[i].velocity),
                            'xyz_enabled': self.displacements[i].reference is not None,
                            'valid': healthy and f.initialized,
                            'status': f.status if fresh else 'no fresh readings'})
        return {'sensors': sensors, 'gaps': self.gaps, 'rejected': self.rejected,
                'gyro_calibrated': self.gyro_calibrated,
                'xyz_active': self.xyz_active(), 'xyz_status': self.xyz_status,
                'calibrating': self.calibrating, 'calibration_text': self.calibration_text,
                'device_us': self.last[1] if self.last else None,
                'missed_slots': self.last[7] if self.last else 0,
                'queue_drops': self.last[6] if self.last else 0}


class ViewerWorker(threading.Thread):
    def __init__(self, *, port=None, recording=None):
        if (port is None) == (recording is None):
            raise ValueError('Choose a serial port or a recording')
        super().__init__(daemon=True, name='tracksense-3d-stream')
        self.port, self.recording = port, Path(recording) if recording else None
        self.model = ViewerModel()
        self.stop = threading.Event()
        self.commands = queue.Queue()
        self.snapshots = queue.Queue(maxsize=1)
        self.events = queue.Queue()
        self.last_emit = 0.

    def emit(self, now, force=False):
        if now-self.last_emit >= 1/30 or force:
            snapshot = self.model.snapshot(now)
            try:
                self.snapshots.get_nowait()
            except queue.Empty:
                pass
            self.snapshots.put_nowait(snapshot)
            self.last_emit = now
        if self.model.notice:
            self.events.put(('notice', self.model.notice))
            self.model.notice = ''

    def handle_commands(self, now):
        while not self.commands.empty():
            command = self.commands.get_nowait()
            try:
                if command == 'heading':
                    if self.model.xyz_active():
                        self.model.stop_xyz('XYZ stopped before resetting the heading reference')
                    for f in self.model.filters:
                        f.reset_heading()
                elif command == 'calibrate':
                    if self.recording:
                        raise ValueError('Replay uses saved calibration; live calibration needs a serial connection')
                    self.model.begin_calibration(now)
                elif command == 'xyz_start':
                    if self.recording:
                        raise ValueError('Experimental XYZ capture is available for live sensors only')
                    self.model.begin_xyz(now)
                elif command == 'xyz_stop':
                    self.model.stop_xyz('XYZ capture stopped; last experimental position retained')
                elif command == 'xyz_clear':
                    self.model.stop_xyz('XYZ reset to its display origin', clear=True)
            except ValueError as exc:
                self.events.put(('notice', str(exc)))

    def serial_loop(self):
        import serial
        with serial.Serial(self.port, 921600, timeout=.05, write_timeout=1) as port:
            self.events.put(('source', f'Live · {self.port} · relative orientation'))
            started = last_rx = last_info = time.monotonic()
            buffer = bytearray()
            port.write(b'INFO\n')
            while not self.stop.is_set():
                chunk = port.read(min(port.in_waiting or 1, 8192))
                now = time.monotonic()
                if chunk:
                    last_rx = now
                    buffer.extend(chunk)
                    while b'\n' in buffer:
                        line, _, rest = buffer.partition(b'\n')
                        buffer = bytearray(rest)
                        if len(line) > 4096:
                            raise RuntimeError('Oversized serial record; check firmware/baud')
                        self.model.ingest(line, now)
                    if len(buffer) > 4096:
                        raise RuntimeError('Unterminated serial stream; check firmware/baud')
                if not self.model.device and now-last_info >= 1:
                    port.write(b'INFO\n')
                    last_info = now
                if now-last_rx > 5 or (not self.model.device and now-started > 10):
                    raise RuntimeError('Device timed out; check USB port, baud and firmware')
                times = [t for t in self.model.host_times if t is not None]
                if self.model.device and ((not times and now-started > 10) or (times and now-max(times) > 5)):
                    raise RuntimeError('IMU samples stopped; reconnect and check the device')
                self.handle_commands(now)
                self.emit(now)

    def replay_loop(self):
        path = self.recording
        with path.with_name('run.json').open(encoding='utf-8') as f:
            manifest = json.load(f)
        self.model.set_info(manifest['device'])
        self.model.use_saved_bias(manifest.get('calibration', {}))
        self.events.put(('source', f'Replay · {path.parent.name} · real-time playback, read-only'))
        first_tick = None
        origin = time.monotonic()
        with path.open(newline='', encoding='utf-8') as f:
            reader = csv.DictReader(f)
            if not reader.fieldnames or not set(SAMPLE_FIELDS) <= set(reader.fieldnames):
                raise ValueError('Choose a TrackSense recording.csv with raw IMU columns')
            for record in reader:
                row = recorded_sample(record)
                if first_tick is None:
                    first_tick = row[1]
                deadline = origin+(row[1]-first_tick)/1e6
                while not self.stop.is_set() and time.monotonic() < deadline:
                    now = time.monotonic()
                    self.handle_commands(now)
                    self.emit(now)
                    self.stop.wait(min(.01, max(0, deadline-now)))
                if self.stop.is_set():
                    return
                now = time.monotonic()
                self.model.sample(row, now)
                self.handle_commands(now)
                self.emit(now)
        self.emit(time.monotonic(), force=True)
        self.events.put(('source', 'Replay complete · last pose displayed'))

    def run(self):
        try:
            if self.port is not None:
                self.serial_loop()
            else:
                self.replay_loop()
        except Exception as exc:
            self.events.put(('error', str(exc)))
        finally:
            if self.model.xyz_active():
                self.model.stop_xyz('XYZ stopped because the source ended')
            if self.model.calibrating:
                self.model.calibrating = False
                self.model.calibration_text = 'Calibration canceled: stream stopped.'
            self.emit(time.monotonic(), force=True)
            self.events.put(('stopped', ''))
