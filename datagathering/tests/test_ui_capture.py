"""Recording integrity under display backpressure and accidental USB loss."""
import csv
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from helpers import calibrated_capture, sample, wire_sample, DEVICE
from calibration import stationary_report
from capture import Capture, SerialWorker, file_hash
from test_serial_smoke import FirmwarePort, wait_for


class DisplayIntegrityTests(unittest.TestCase):
    def test_preview_backpressure_and_visibility_do_not_change_raw_recording(self):
        recordings = []
        for show in (False, True):
            with tempfile.TemporaryDirectory() as tmp:
                model, now = calibrated_capture(tmp)
                model.confirm(now, attested=True)
                model.start('replay', '', now)
                model.set_preview(show)
                for seq in range(7502, 12502):
                    row = sample(seq)
                    if seq == 8500:
                        row[8] = 12000  # Brief impact between former 5 Hz snapshots.
                    model.ingest(wire_sample(row), now=now+(seq-7501)/375)
                    if show and seq == 8500:
                        batch = model.preview_batch()
                        self.assertEqual(batch['rows'][-1][3][0], 12000/1024)
                self.assertLessEqual(len(model.preview_rows), 1024)
                path = model.run.path
                model.finish('complete', 'test')
                recordings.append((path/'recording.csv').read_bytes())
        self.assertEqual(recordings[0], recordings[1])

    def test_report_keeps_both_sensors_metrics_when_one_fails(self):
        rows = [sample(i) for i in range(7501)]
        rows[100][8] = 30000
        report = stationary_report(rows, DEVICE)
        self.assertFalse(report['passed'])
        self.assertTrue(report['errors'])
        self.assertEqual(report['left']['sample_count'], 7501)
        self.assertEqual(report['right']['sample_count'], 7501)
        self.assertGreater(report['left']['accel_std_g'][0], .02)
        self.assertEqual(report['right']['gravity_g'], 1)

    def test_preview_queue_is_bounded_and_never_adds_device_commands(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = FirmwarePort()
            worker = SerialWorker('TEST', tmp)
            try:
                with patch('serial.Serial', return_value=fake):
                    worker.start()
                    wait_for(lambda: worker.model.last is not None)
                    worker.submit('preview', enabled=True)
                    fake.live = True
                    wait_for(lambda: worker.preview_batches.qsize() == 1)
                    time.sleep(.2)  # Deliberately never drain the GUI display queue.
                    self.assertEqual(worker.preview_batches.qsize(), 1)
                    coalesced = worker.preview_batches.get_nowait()
                    seqs = [r[0] for r in coalesced['rows']]
                    self.assertGreater(len(seqs), 25)
                    self.assertLessEqual(len(seqs), 1024)
                    # Coalesced unread batches remain contiguous without artificial dashed gaps.
                    self.assertEqual(seqs, list(range(seqs[0], seqs[0] + len(seqs))))
                    self.assertGreater(worker.model.last[0], 30)
                    worker.submit('preview', enabled=False)
                    wait_for(lambda: not worker.model.preview_enabled)
                    self.assertEqual(list(worker.model.preview_rows), [])
                    self.assertTrue(all(cmd == b'INFO\n' for cmd in fake.commands))
            finally:
                worker.submit('disconnect'); worker.join(timeout=3)
                fake.shutdown.set(); fake.producer.join(timeout=2)

    def test_usb_loss_saves_tail_and_open_section_without_stop_or_fake_end(self):
        class Port(FirmwarePort):
            drop_ack = False
            def write(self, command):
                if self.drop_ack and command.startswith(b'MARK '):
                    self.commands.append(command)
                    return len(command)
                return super().write(command)
        with tempfile.TemporaryDirectory() as tmp:
            fake = Port()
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
                    worker.submit('start', name='USB loss', notes='')
                    wait_for(lambda: worker.model.run is not None and worker.model.run.count > 5)
                    path = worker.model.run.path
                    worker.submit('annotate', label='bad_road')
                    wait_for(lambda: worker.model.active_section and not worker.model.pending)
                    fake.drop_ack = True
                    worker.submit('annotate', label='pothole')
                    wait_for(lambda: len(worker.model.pending) == 1)
                    fake.live = False
                    time.sleep(.03)
                    start = fake.seq+1
                    final = start+99
                    fake.feed(b'\n'.join(wire_sample(sample(i)) for i in range(start, final+1))+b'\nI,partial')
                    wait_for(lambda: worker.model.last[0] == final)
                    time.sleep(.02)
                    expected = worker.model.run.count
                    fake.broken = True
                    worker.join(timeout=5)
                    self.assertFalse(worker.is_alive())
                    manifest = json.loads((path/'run.json').read_text())
                    self.assertEqual(manifest['status'], 'failed')
                    self.assertEqual(manifest['open_section_at_end']['label'], 'bad_road')
                    self.assertEqual(len(manifest['unacknowledged_markers']), 1)
                    self.assertEqual(manifest['last_sample_device_us'], sample(final)[3])
                    self.assertEqual(manifest['incomplete_serial_tail_bytes'], len(b'I,partial'))
                    self.assertTrue((path/'raw/serial.bin').read_bytes().endswith(b'I,partial'))
                    with (path/'recording.csv').open(newline='') as f:
                        rows = list(csv.DictReader(f))
                    self.assertEqual(len(rows), expected)
                    self.assertEqual(int(rows[-1]['seq']), final)
                    with (path/'annotations.csv').open(newline='') as f:
                        self.assertEqual([r['action'] for r in csv.DictReader(f)], ['start'])
                    for name, digest in manifest['sha256'].items():
                        self.assertEqual(file_hash(path/name), digest)
                    logs = []
                    while not worker.events.empty():
                        event, value = worker.events.get_nowait()
                        if event == 'log': logs.append(value)
                    self.assertTrue(any('Started bad road' in text for text in logs))
                    self.assertFalse(any('Logged pothole' in text for text in logs))
            finally:
                fake.shutdown.set(); fake.producer.join(timeout=2)
                worker.submit('disconnect'); worker.join(timeout=3)
