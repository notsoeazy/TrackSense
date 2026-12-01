"""Cross-platform serial-worker integration; the serial bytes emulate the real firmware."""
import csv
import json
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from helpers import DEVICE, gps, sample, wire_sample
from capture import SerialWorker


class FirmwarePort:
    def __init__(self):
        self.buffer = bytearray()
        self.lock = threading.Lock()
        self.seq = 0
        self.tick = sample()[1]
        self.commands = []
        self.broken = False
        self.live = False
        self.shutdown = threading.Event()
        self.producer = threading.Thread(target=self.produce, daemon=True)
        self.producer.start()

    def __enter__(self): return self
    def __exit__(self, *args): self.shutdown.set(); self.producer.join(timeout=2)

    @property
    def in_waiting(self):
        with self.lock: return len(self.buffer)

    def read(self, count):
        if self.broken: raise OSError('Simulated cable disconnected')
        time.sleep(.001)
        with self.lock:
            data = bytes(self.buffer[:count])
            del self.buffer[:count]
        return data

    def feed(self, data):
        with self.lock: self.buffer.extend(data)

    def write(self, command):
        self.commands.append(command)
        if command == b'INFO\n':
            self.feed(('B,'+json.dumps(DEVICE)+'\n').encode()+wire_sample(sample())+b'\n')
        elif command.startswith(b'MARK '):
            token = command.decode().strip().split()[1]
            self.feed(f'M,{token},{self.tick+1000}\n'.encode())
        return len(command)

    def baseline(self):
        lines = []
        for seq in range(1, 7502):
            row = sample(seq)
            if seq % 75 == 0: lines.append(gps(row[1]-1000, epoch=seq//75))
            lines.append(wire_sample(row))
        self.seq = 7501
        self.tick = sample(self.seq)[1]
        self.feed(b'\n'.join(lines)+b'\n')
        self.live = True

    def produce(self):
        while not self.shutdown.wait(.0027):
            if not self.live: continue
            self.seq += 1
            row = sample(self.seq)
            self.tick = row[1]
            data = b''
            if self.seq%75 == 0: data += gps(row[1]-1000, epoch=self.seq//75)+b'\n'
            self.feed(data+wire_sample(row)+b'\n')


def wait_for(predicate, timeout=8, pump=None):
    deadline = time.monotonic()+timeout
    while time.monotonic() < deadline:
        if pump: pump()
        if predicate(): return
        time.sleep(.01)
    raise AssertionError('Timed out waiting for test condition')


class SerialSmokeTest(unittest.TestCase):
    def test_worker_calibration_recording_markers_and_disconnect(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = FirmwarePort()
            worker = SerialWorker('TEST', tmp)
            try:
                with patch('serial.Serial', return_value=fake):
                    worker.start()
                    wait_for(lambda: worker.model.last is not None)
                    worker.submit('calibrate')
                    wait_for(lambda: worker.model.calibrating)
                    fake.baseline()
                    wait_for(lambda: worker.model.calibration is not None)
                    worker.submit('confirm', attested=True)
                    wait_for(lambda: worker.model.confirmed)
                    worker.submit('start', name='Run 1', notes='serial integration')
                    wait_for(lambda: worker.model.run is not None and worker.model.run.count > 10)
                    first = worker.model.run.path
                    worker.submit('annotate', label='pothole', condition='PH-01')
                    worker.submit('stop')
                    wait_for(lambda: worker.model.run is None)
                    manifest = json.loads((first/'run.json').read_text())
                    self.assertEqual(manifest['status'], 'complete')
                    with (first/'annotations.csv').open(newline='') as f: markers = list(csv.DictReader(f))
                    self.assertEqual(markers[0]['condition_id'], 'PH-01')
                    self.assertTrue(markers[0]['device_us'])
                    self.assertTrue((first/'raw/serial.bin').read_bytes())
                    worker.submit('start', name='Run 2', notes='interrupted')
                    wait_for(lambda: worker.model.run is not None and worker.model.run.count > 0)
                    second = worker.model.run.path
                    fake.broken = True
                    worker.join(timeout=5)
                    self.assertFalse(worker.is_alive())
                    saved = json.loads((second/'run.json').read_text())
                    self.assertEqual(saved['status'], 'failed')
                    self.assertTrue(saved['sha256'])
            finally:
                worker.submit('disconnect')
                worker.join(timeout=3)
                fake.shutdown.set()
                fake.producer.join(timeout=2)
