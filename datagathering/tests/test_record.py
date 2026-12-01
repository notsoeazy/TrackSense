import csv
import json
import math
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from helpers import DEVICE, calibrated_capture, gps, nmea, sample, wire_sample
from calibration import corrected_values, gravity_rotation, rotate, stationary_result
from capture import Capture, file_hash, validate_device
from telemetry import parse_rmc, parse_sample


class ParserTests(unittest.TestCase):
    def test_valid_invalid_and_corrupt_gps(self):
        rmc = parse_rmc(nmea('GNRMC,080000.00,A,1337.2000,N,12310.8000,E,10.0,0,011226,,,A'))
        self.assertAlmostEqual(rmc[2], 13.62)
        self.assertAlmostEqual(rmc[3], 123.18)
        self.assertAlmostEqual(rmc[4], 18.52)
        self.assertEqual(rmc[0], '2026-12-01T08:00:00+00:00')
        self.assertEqual(parse_rmc(nmea('GPRMC,080001.00,V,,,,,,,011226,,,N'))[1:], [0, '', '', ''])
        for sentence in ('$GPRMC,broken*00', nmea('GNRMC,080000,A,1399.2,N,12310.8,E,10,0,011226,,,A')):
            with self.assertRaises(ValueError):
                parse_rmc(sentence)

    def test_failed_read_is_missing_and_boundary_validation(self):
        row = parse_sample(wire_sample(sample(left_ok=0)).decode())
        self.assertEqual(row[8:14], ['']*6)
        for line in ('I,1,2', wire_sample(sample(left=[40000]*6)).decode()):
            with self.assertRaises(ValueError):
                parse_sample(line)


class CalibrationTests(unittest.TestCase):
    def test_rotation_aligns_gravity_and_preserves_vector_lengths(self):
        for gravity in ([.3, .4, math.sqrt(.75)], [0, 0, -1], [1, 0, 0], [0, 0, 1]):
            result = rotate(gravity_rotation(gravity), gravity)
            for a, b in zip(result, [0, 0, 1]):
                self.assertAlmostEqual(a, b, places=6)
            v = rotate(gravity_rotation(gravity), [2, 3, 4])
            self.assertAlmostEqual(sum(x*x for x in v), 29)

    def test_stationary_profile_preserves_raw_gravity_and_removes_gyro_bias(self):
        rows = [sample(i, left=[0, 614, 819, 16, -32, 8]) for i in range(7501)]
        before = list(rows[0])
        profile = stationary_result(rows, DEVICE)
        corrected = corrected_values(rows[0], profile, DEVICE)
        self.assertAlmostEqual(corrected[0][0], 0, places=6)
        self.assertAlmostEqual(corrected[0][1], 0, places=6)
        self.assertAlmostEqual(corrected[0][2], 1, places=3)
        self.assertEqual(corrected[0][3:], [0., 0., 0.])
        self.assertEqual(rows[0], before)
        self.assertFalse(profile['left']['accel_bias_applied'])

    def test_motion_gaps_bad_magnitude_and_short_calibration_rejected(self):
        for mode in ('motion', 'gap', 'bad_magnitude', 'short', 'bus_error'):
            rows = [sample(i) for i in range(7501)]
            if mode == 'motion':
                for i, row in enumerate(rows): row[8] = 200 if i%2 else -200
            elif mode == 'gap': rows.pop(100)
            elif mode == 'bad_magnitude':
                for row in rows: row[10] = 300
            elif mode == 'short': rows = rows[:100]
            else: rows[100][4] = 0
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                stationary_result(rows, DEVICE)


class CaptureTests(unittest.TestCase):
    def test_recorder_requires_capture_firmware_and_both_sensors(self):
        validate_device(DEVICE)
        for changes in ({'firmware': 'tracksense-viewer-1'},
                        {'firmware': None}, {'sensors_ready': False}):
            with self.subTest(changes=changes), self.assertRaises(RuntimeError):
                validate_device({**DEVICE, **changes})

    def test_both_imus_share_one_row_without_mixing_channels(self):
        with tempfile.TemporaryDirectory() as tmp:
            model, now = calibrated_capture(tmp)
            model.confirm(now, attested=True)
            model.start('', '', now)
            path = model.run.path
            left = [1, -2, 1023, 4, -5, 6]
            right = [-11, 12, 1010, -14, 15, -16]
            model.ingest(wire_sample(sample(7503, left=left, right=right)), now+.01)
            failed = sample(7504, left=left, right=right)
            failed[5] = 0
            model.ingest(wire_sample(failed), now+.02)
            model.finish('complete', 'test')
            with (path/'recording.csv').open(newline='') as f:
                rows = list(csv.DictReader(f))
            for side, expected in (('left', left), ('right', right)):
                self.assertEqual([int(rows[0][f'{side}_{axis}_count'])
                                  for axis in ('ax','ay','az','gx','gy','gz')], expected)
            self.assertEqual(rows[0]['gps_valid'], '1')
            self.assertEqual(rows[1]['right_ok'], '0')
            self.assertEqual(rows[1]['right_az_count'], '')
            self.assertEqual(rows[1]['left_az_count'], '1023')

    def test_finalization_closes_files_even_if_diagnostics_write_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            model, now = calibrated_capture(tmp)
            model.confirm(now, attested=True)
            model.start('', '', now)
            run = model.run
            with patch.object(run, 'event', side_effect=OSError('disk full')):
                with self.assertRaises(OSError): model.finish('failed', 'test')
            self.assertTrue(run.closed)
            self.assertTrue(all(f.closed for f in run.files.values()))
            self.assertTrue((run.path/'run.json').exists())

    def test_calibration_waits_for_gps_and_operator_confirmation(self):
        with tempfile.TemporaryDirectory() as tmp:
            model, now = calibrated_capture(tmp)
            self.assertIsNotNone(model.calibration)
            self.assertTrue(model.can_confirm(now))
            with self.assertRaises(ValueError): model.confirm(now)
            model.gps.clear()
            with self.assertRaises(ValueError): model.confirm(now, attested=True)
            for epoch in range(5): model.ingest(gps(model.last[1]-800000+epoch*200000, epoch=200+epoch), now)
            model.confirm(now, attested=True)
            self.assertTrue(model.confirmed)
            with self.assertRaises(ValueError): model.start('Run 1', '', now+2)
            self.assertTrue(model.calibration['gps_at_confirmation']['valid'])
            self.assertEqual(len(model.calibration['gps_confirmation_observations']), 5)

    def test_causal_gps_association_and_invalid_fix_does_not_reuse_old_coordinates(self):
        model = Capture()
        model.ingest(gps(1000000), now=1)
        self.assertEqual(model.gps_at(999999)[3], 0)
        self.assertEqual(model.gps_at(1050000)[5], 13.62)
        self.assertEqual(model.gps_at(2000001)[3], 0)
        model.ingest(gps(1100000, valid=False, epoch=1), now=1.1)
        self.assertEqual(model.gps_at(1200000)[3:], [0, 100., '', '', ''])

    def test_run_storage_labels_undo_and_snapshot_hashes(self):
        with tempfile.TemporaryDirectory() as tmp:
            model, now = calibrated_capture(tmp)
            model.confirm(now, attested=True)
            model.start('Run 1', 'test', now)
            path = model.run.path
            self.assertEqual(path.name, 'run_001')
            self.assertTrue((path/'run.json').exists())
            model.ingest(wire_sample(sample(7503)), now+.01)
            model.annotate('normal', 'NR-1')
            model.annotate('pothole', 'PH-1')
            model.undo()
            model.annotate('bad_road', 'BR-1')
            model.annotate('end')
            for n, token in enumerate(list(model.pending)):
                model.ingest(f'M,{token},{model.last[3]+1000+n}'.encode(), now+.02)
            self.assertFalse(model.pending)
            summary = model.run.quality()
            self.assertEqual(summary['sample_rows'], 1)
            model.finish('complete', 'test')
            manifest = json.loads((path/'run.json').read_text())
            self.assertEqual(manifest['status'], 'complete')
            self.assertEqual(manifest['sha256']['recording.csv'], file_hash(path/'recording.csv'))
            self.assertEqual(manifest['calibration']['left']['gyro_bias_dps'], [0., 0., 0.])
            with (path/'annotations.csv').open(newline='') as f: labels = list(csv.DictReader(f))
            self.assertEqual([a['action'] for a in labels], ['start','mark','undo','end','start','end'])
            self.assertEqual(labels[2]['undo_of'], labels[1]['marker_id'])
            with (path/'recording.csv').open(newline='') as f: row = next(csv.DictReader(f))
            self.assertEqual(row['left_az_count'], '1024')
            self.assertEqual(row['gps_valid'], '1')
            self.assertAlmostEqual(float(row['latitude']), 13.62)
            model.start('Run 1', '', now+.1)
            self.assertEqual(model.run.path.name, 'run_002')
            model.finish('interrupted', 'test')
            self.assertFalse((Path(tmp).parent/'prepared').exists())

    def test_reset_cannot_join_two_boots(self):
        model = Capture()
        model.ingest(('B,'+json.dumps(DEVICE)).encode())
        with self.assertRaises(RuntimeError):
            model.ingest(('B,'+json.dumps({**DEVICE, 'boot_id': 'other'})).encode())


if __name__ == '__main__':
    unittest.main()
