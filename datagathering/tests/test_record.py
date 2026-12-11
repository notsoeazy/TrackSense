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
            else: rows[100][4] = -1
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                stationary_result(rows, DEVICE)


class CaptureTests(unittest.TestCase):
    def test_connection_requires_capture_firmware_and_an_initialized_sensor(self):
        validate_device(DEVICE)
        for changes in ({'schema': 1, 'firmware': 'tracksense-capture-1'},
                        {'firmware': 'tracksense-viewer-1'},
                        {'firmware': None}, {'sensors_ready': False}):
            with self.subTest(changes=changes), self.assertRaises(RuntimeError):
                validate_device({**DEVICE, **changes})

    def test_single_imu_preview_blanks_missing_channel_and_blocks_recording(self):
        for missing in (4, 5):
            with self.subTest(missing=missing), tempfile.TemporaryDirectory() as tmp:
                model = Capture(tmp)
                model.ingest(('B,' + json.dumps(DEVICE)).encode(), now=1)
                row = sample()
                row[missing] = 0
                model.ingest(wire_sample(row), now=1)
                state = model.snapshot(1)
                absent = missing - 4
                self.assertIsNone(state['values'][absent])
                self.assertEqual(state['values'][1-absent], [0., 0., 1., 0., 0., 0.])
                start = 8 if missing == 4 else 14
                self.assertEqual(model.last[start:start+6], ['']*6)
                self.assertFalse(state['sensors_ready'])
                with self.assertRaises(ValueError): model.begin_calibration(1)
                with self.assertRaises(ValueError): model.start('single', '', 1)
                self.assertFalse(list(Path(tmp).glob('run_*')))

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


class IndependentStreamTests(unittest.TestCase):
    def alternating(self, count=15002):
        rows = []
        for i in range(count):
            row = sample(i)
            tick = 1_000_000 + i*1_000_000//750
            row[1:4] = [tick, tick+100, tick+200]
            row[4:6] = [int(i%2 == 0), int(i%2 == 1)]
            row[20:22] = [12*row[4], 12*row[5]]
            rows.append(parse_sample(wire_sample(row).decode()))
        return rows

    def test_independent_calibration_counts_real_samples_and_rejects_faults(self):
        rows = self.alternating()
        profile = stationary_result(rows, DEVICE)
        self.assertEqual(profile['left']['sample_count'], 7501)
        self.assertEqual(profile['right']['sample_count'], 7501)
        rows[200][4] = -1
        with self.assertRaisesRegex(ValueError, 'read failure'):
            stationary_result(rows, DEVICE)

    def test_empty_channel_keeps_preview_but_fault_and_staleness_clear_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            model = Capture(tmp)
            model.ingest(('B,'+json.dumps(DEVICE)).encode(), now=1)
            rows = self.alternating(4)
            for i, row in enumerate(rows):
                # Re-encode missing counts as zero placeholders, as the firmware does.
                wire = [0 if value == '' else value for value in row]
                model.ingest(wire_sample(wire), now=1+i*.01)
            self.assertTrue(model.sensor_ready(1.04))
            self.assertTrue(all(v is not None for v in model.snapshot(1.04)['values']))
            self.assertFalse(model.sensor_ready(2))
            fault = sample(5, left_ok=-1)
            model.ingest(wire_sample(fault), now=1.05)
            self.assertIsNone(model.snapshot(1.05)['values'][0])
            self.assertFalse(model.sensor_ready(1.05))

    def test_async_recording_reports_channel_rates_and_omits_empty_axes(self):
        with tempfile.TemporaryDirectory() as tmp:
            model, now = calibrated_capture(tmp)
            model.confirm(now, attested=True)
            model.start('Async', '', now)
            for i, row in enumerate(self.alternating(1502)):
                row[0] += 8000
                row[1:4] = [t+30_000_000 for t in row[1:4]]
                wire = [0 if value == '' else value for value in row]
                model.ingest(wire_sample(wire), now=1.1+i/750)
            q = model.run.quality()
            self.assertEqual(q['left_samples'], 751)
            self.assertEqual(q['right_samples'], 751)
            self.assertAlmostEqual(q['left_observed_hz'], 375, places=2)
            self.assertAlmostEqual(q['right_observed_hz'], 375, places=2)
            self.assertEqual(q['rows_with_bus_error'], 0)
            self.assertEqual(model.rejected, 0)
            model.finish('complete', 'test')
            with (Path(model.last_summary['path'])/'recording.csv').open() as f:
                rows = list(csv.DictReader(f))
            self.assertEqual(rows[0]['right_ax_count'], '')
            self.assertEqual(rows[1]['left_ax_count'], '')

    def test_status_and_fifo_depth_validation(self):
        for status, depth in ((-2,12), (2,12), (1,11), (1,8192)):
            row = sample(); row[4] = status; row[20] = depth
            with self.subTest(status=status, depth=depth), self.assertRaises(ValueError):
                parse_sample(wire_sample(row).decode())
        row = sample(); row[4:6] = [0, 0]
        with self.assertRaisesRegex(ValueError, 'empty IMU record'):
            parse_sample(wire_sample(row).decode())


class RelaxedRecordingTests(unittest.TestCase):
    def _single_imu_row(self, seq, present_side):
        row = sample(seq)
        if present_side == 'left':
            row[5] = 0
            row[21] = 0
        else:
            row[4] = 0
            row[20] = 0
        return row

    def test_record_without_gps_and_late_gps_arrival(self):
        with tempfile.TemporaryDirectory() as tmp:
            model = Capture(tmp)
            model.ingest(('B,' + json.dumps(DEVICE)).encode(), now=1)
            model.ingest(wire_sample(sample(0)), now=1)
            model.begin_calibration(1)
            for seq in range(1, 7502):
                row = sample(seq)
                now = row[1] / 1e6
                model.ingest(wire_sample(row), now)
            self.assertIsNotNone(model.calibration)
            self.assertFalse(model.can_confirm(now))
            with self.assertRaises(ValueError):
                model.confirm(now, attested=True)

            model.set_options(allow_no_gps=True)
            self.assertTrue(model.can_confirm(now))
            model.confirm(now, attested=True)
            self.assertTrue(model.confirmed)
            self.assertFalse(model.calibration['gps_confirmed'])
            self.assertIsNone(model.calibration['gps_at_confirmation'])
            self.assertEqual(model.calibration['gps_confirmation_observations'], [])

            model.start('Indoor bench', 'no gps', now)
            path = model.run.path
            row1 = sample(7502)
            model.ingest(wire_sample(row1), now + .01)
            # GPS locks mid-run and is automatically attached to subsequent rows.
            row2 = sample(7503)
            model.ingest(gps(row2[1] - 500, valid=True, epoch=10), now + .02)
            model.ingest(wire_sample(row2), now + .02)
            model.finish('complete', 'test')

            manifest = json.loads((path / 'run.json').read_text())
            self.assertEqual(manifest['status'], 'complete')
            self.assertTrue(manifest['capture_options']['allow_no_gps'])
            self.assertFalse(manifest['gps_ready_at_start'])
            self.assertTrue(manifest['calibrated_at_start'])
            self.assertEqual(manifest['active_imus_at_start'], ['left', 'right'])
            self.assertEqual(manifest['sha256']['recording.csv'], file_hash(path / 'recording.csv'))
            with (path / 'recording.csv').open(newline='') as f:
                rows = list(csv.DictReader(f))
            self.assertEqual(rows[0]['gps_valid'], '0')
            self.assertEqual(rows[0]['latitude'], '')
            self.assertEqual(rows[1]['gps_valid'], '1')
            self.assertAlmostEqual(float(rows[1]['latitude']), 13.62)

            # Turning strict GPS back on invalidates GPS-less confirmation while keeping the baseline.
            model.set_options(allow_no_gps=False)
            self.assertFalse(model.confirmed)
            self.assertIsNotNone(model.calibration)
            with self.assertRaises(ValueError):
                model.start('Strict again', '', now + .03)

    def test_single_imu_left_and_right_calibration_and_recording(self):
        for present in ('left', 'right'):
            absent = 'right' if present == 'left' else 'left'
            with self.subTest(present=present), tempfile.TemporaryDirectory() as tmp:
                model = Capture(tmp, allow_partial_imu=True, allow_no_gps=True)
                model.ingest(('B,' + json.dumps(DEVICE)).encode(), now=1)
                model.ingest(wire_sample(self._single_imu_row(0, present)), now=1)
                self.assertTrue(model.sensor_ready(1))
                model.begin_calibration(1)
                for seq in range(1, 7502):
                    row = self._single_imu_row(seq, present)
                    now = row[1] / 1e6
                    model.ingest(wire_sample(row), now)
                self.assertTrue(model.calibration_report['passed'])
                self.assertEqual(model.calibration_report['sides'], [present])
                self.assertEqual(model.calibration['calibrated_sides'], [present])
                # corrected_values must not crash if a sample carries the uncalibrated side.
                mixed = corrected_values(sample(7502), model.calibration, DEVICE)
                self.assertIsNotNone(mixed[0])
                self.assertIsNotNone(mixed[1])

                model.confirm(now, attested=True)
                model.start(f'{present} only', '', now)
                path = model.run.path
                model.ingest(wire_sample(self._single_imu_row(7502, present)), now + .01)
                model.finish('complete', 'test')

                manifest = json.loads((path / 'run.json').read_text())
                self.assertEqual(manifest['active_imus_at_start'], [present])
                self.assertTrue(manifest['calibrated_at_start'])
                self.assertEqual(manifest['quality']['rows_with_bus_error'], 0)
                with (path / 'recording.csv').open(newline='') as f:
                    rows = list(csv.DictReader(f))
                self.assertEqual(rows[0][f'{present}_az_count'], '1024')
                self.assertEqual(rows[0][f'{absent}_az_count'], '')

                model.set_options(allow_partial_imu=False)
                self.assertFalse(model.confirmed)
                with self.assertRaises(ValueError):
                    model.start('Strict IMU', '', now + .02)

    def test_mid_calibration_imu_fault_still_fails_in_partial_imu_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            model = Capture(tmp, allow_partial_imu=True, allow_no_gps=True)
            model.ingest(('B,' + json.dumps(DEVICE)).encode(), now=1)
            model.ingest(wire_sample(sample(0)), now=1)
            model.begin_calibration(1)
            self.assertEqual(model.calibration_sides, ('left', 'right'))
            for seq in range(1, 7502):
                row = sample(seq)
                if seq == 500:
                    row[5] = -1
                    row[7] = 1
                elif seq > 500:
                    row[5] = 0
                    row[7] = 1
                    row[21] = 0
                now = row[1] / 1e6
                model.ingest(wire_sample(row), now)
            self.assertFalse(model.calibration_report['passed'])
            self.assertIsNone(model.calibration)

    def test_uncalibrated_recording_on_the_move_with_and_without_gps(self):
        with tempfile.TemporaryDirectory() as tmp:
            model = Capture(tmp, allow_uncalibrated=True)
            model.ingest(('B,' + json.dumps(DEVICE)).encode(), now=1)
            row0 = sample(0)
            now = row0[1] / 1e6
            model.ingest(wire_sample(row0), now)
            # Without allow_no_gps, a fresh GPS fix is still required even when uncalibrated.
            with self.assertRaises(ValueError):
                model.start('Moving no gps', '', now)
            # Moving GPS fix (speed 20 knots > 2 km/h) satisfies non-stationary GPS readiness.
            model.ingest(gps(row0[1] - 500, valid=True, epoch=1, speed='20.0'), now)
            model.start('Moving with GPS', 'on the move', now)
            path1 = model.run.path
            model.ingest(wire_sample(sample(1)), now + .01)
            model.finish('complete', 'test')
            m1 = json.loads((path1 / 'run.json').read_text())
            self.assertIsNone(m1['calibration'])
            self.assertFalse(m1['calibrated_at_start'])
            self.assertTrue(m1['gps_ready_at_start'])
            self.assertTrue(m1['capture_options']['allow_uncalibrated'])
            with (path1 / 'raw/calibration.csv').open(newline='') as f:
                self.assertEqual(list(csv.DictReader(f)), [])

        # All three overrides combined: single Right IMU, no GPS, no calibration.
        with tempfile.TemporaryDirectory() as tmp:
            model = Capture(tmp, allow_no_gps=True, allow_partial_imu=True, allow_uncalibrated=True)
            model.ingest(('B,' + json.dumps(DEVICE)).encode(), now=1)
            row0 = self._single_imu_row(0, 'right')
            now = row0[1] / 1e6
            model.ingest(wire_sample(row0), now)
            model.start('Quick single right', '', now)
            path2 = model.run.path
            model.ingest(wire_sample(self._single_imu_row(1, 'right')), now + .01)
            model.finish('complete', 'test')
            m2 = json.loads((path2 / 'run.json').read_text())
            self.assertIsNone(m2['calibration'])
            self.assertFalse(m2['calibrated_at_start'])
            self.assertFalse(m2['gps_ready_at_start'])
            self.assertEqual(m2['active_imus_at_start'], ['right'])
            self.assertEqual(m2['sha256']['raw/calibration.csv'], file_hash(path2 / 'raw/calibration.csv'))
            with (path2 / 'recording.csv').open(newline='') as f:
                rows = list(csv.DictReader(f))
            self.assertEqual(rows[0]['left_az_count'], '')
            self.assertEqual(rows[0]['right_az_count'], '1024')
            self.assertEqual(rows[0]['gps_valid'], '0')

    def test_save_and_apply_previous_baseline_across_reconnect_and_run_fallback(self):
        from capture import BASELINE_CACHE_NAME, BASELINE_CSV_NAME, load_last_baseline
        with tempfile.TemporaryDirectory() as tmp:
            # Session 1: calibrate, confirm, and record run_001.
            model1, now1 = calibrated_capture(tmp)
            model1.confirm(now1, attested=True)
            model1.start('Initial run', '', now1)
            model1.ingest(wire_sample(sample(7502)), now1 + .01)
            model1.finish('failed', 'Simulated USB loss')
            self.assertTrue((Path(tmp) / BASELINE_CACHE_NAME).is_file())
            self.assertTrue((Path(tmp) / BASELINE_CSV_NAME).is_file())

            # Session 2: brand-new Capture (reconnect / restart with a new boot_id) on the move.
            model2 = Capture(tmp)
            new_device = {**DEVICE, 'boot_id': 'rebooted-xyz'}
            model2.ingest(('B,' + json.dumps(new_device)).encode(), now=1.0)
            row0 = sample(0)
            now2 = row0[1] / 1e6
            model2.ingest(wire_sample(row0), now2)
            # Single moving GPS fix (25 knots) — not stationary.
            model2.ingest(gps(row0[1] - 500, valid=True, epoch=1, speed='25.0'), now2)
            snap = model2.snapshot(now2)
            self.assertTrue(snap['has_previous_baseline'])
            self.assertFalse(snap['confirmed'])
            self.assertFalse(snap['can_start'])

            # Apply previous baseline and immediately start run_002.
            model2.apply_previous_baseline(now2)
            snap_after = model2.snapshot(now2)
            self.assertTrue(snap_after['confirmed'])
            self.assertTrue(snap_after['baseline_reused'])
            self.assertTrue(snap_after['can_start'])
            model2.start('Resumed run', 'after disconnect', now2)
            path2 = model2.run.path
            model2.ingest(wire_sample(sample(1)), now2 + .01)
            model2.finish('complete', 'test')

            m2 = json.loads((path2 / 'run.json').read_text())
            self.assertTrue(m2['calibrated_at_start'])
            self.assertTrue(m2['baseline_reused'])
            self.assertTrue(m2['calibration']['reused_from_previous'])
            self.assertEqual(m2['calibration']['original_boot_id'], 'abc')
            with (path2 / 'raw/calibration.csv').open(newline='') as f:
                self.assertGreater(len(list(csv.DictReader(f))), 7000)

            # Scale mismatch must be rejected cleanly.
            model3 = Capture(tmp)
            model3.ingest(('B,' + json.dumps({**DEVICE, 'boot_id': 'other', 'accel_lsb_per_g': 2048})).encode(), now=1.0)
            model3.ingest(wire_sample(sample(0)), now=1.0)
            with self.assertRaisesRegex(ValueError, 'accel_lsb_per_g'):
                model3.apply_previous_baseline(1.0)

            # Deleting cache falls back to the latest calibrated run folder.
            (Path(tmp) / BASELINE_CACHE_NAME).unlink()
            (Path(tmp) / BASELINE_CSV_NAME).unlink()
            recovered = load_last_baseline(tmp)
            self.assertIsNotNone(recovered)
            self.assertEqual(recovered['source'], 'run_002')

    def test_passing_calibration_auto_unchecks_overrides_and_preserves_unconfirmed_baseline(self):
        with tempfile.TemporaryDirectory() as tmp:
            # Dual-IMU 20 s calibration auto-unchecks both allow_uncalibrated and allow_partial_imu.
            model = Capture(tmp, allow_no_gps=True, allow_partial_imu=True, allow_uncalibrated=True)
            model.ingest(('B,' + json.dumps(DEVICE)).encode(), now=1)
            model.ingest(wire_sample(sample(0)), now=1)
            model.begin_calibration(1)
            for seq in range(1, 7502):
                row = sample(seq)
                now = row[1] / 1e6
                model.ingest(wire_sample(row), now)
            self.assertIsNotNone(model.calibration)
            self.assertFalse(model.allow_uncalibrated)
            self.assertFalse(model.allow_partial_imu)
            self.assertTrue(any(ev == 'options_synced' for ev, _ in model.notices))

            # If operator re-enables allow_uncalibrated and starts without clicking Confirm,
            # the passing 20 s baseline is still preserved (flagged confirmed_by_operator=False).
            model.set_options(allow_uncalibrated=True)
            model.start('Unconfirmed but calibrated', '', now)
            path = model.run.path
            model.ingest(wire_sample(sample(7502)), now + .01)
            model.finish('complete', 'test')
            manifest = json.loads((path / 'run.json').read_text())
            self.assertTrue(manifest['calibrated_at_start'])
            self.assertIsNotNone(manifest['calibration'])
            self.assertFalse(manifest['calibration']['confirmed_by_operator'])
            with (path / 'raw/calibration.csv').open(newline='') as f:
                self.assertGreater(len(list(csv.DictReader(f))), 7000)

        with tempfile.TemporaryDirectory() as tmp:
            # Single-IMU 20 s calibration auto-unchecks allow_uncalibrated but keeps allow_partial_imu=True.
            model = Capture(tmp, allow_no_gps=True, allow_partial_imu=True, allow_uncalibrated=True)
            model.ingest(('B,' + json.dumps(DEVICE)).encode(), now=1)
            model.ingest(wire_sample(self._single_imu_row(0, 'left')), now=1)
            model.begin_calibration(1)
            for seq in range(1, 7502):
                row = self._single_imu_row(seq, 'left')
                now = row[1] / 1e6
                model.ingest(wire_sample(row), now)
            self.assertIsNotNone(model.calibration)
            self.assertFalse(model.allow_uncalibrated)
            self.assertTrue(model.allow_partial_imu)

    def test_smart_run_name_auto_increment_and_deduplication(self):
        from capture import deduplicate_run_name, next_suggested_run_name
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertEqual(next_suggested_run_name(root), 'Run 1')
            self.assertEqual(next_suggested_run_name(root, 'adnu'), 'adnu-1')
            self.assertEqual(next_suggested_run_name(root, 'adnu-1'), 'adnu-2')
            self.assertEqual(next_suggested_run_name(root, 'Run 1'), 'Run 2')
            # Create existing runs named "adnu" and "adnu-1" on disk.
            for idx, rname in ((1, 'adnu'), (2, 'adnu-1')):
                rdir = root / f'run_{idx:03d}'
                rdir.mkdir()
                (rdir / 'run.json').write_text(json.dumps({'name': rname}))
            self.assertEqual(next_suggested_run_name(root), 'adnu-2')
            self.assertEqual(deduplicate_run_name(root, 'adnu'), 'adnu-2')
            self.assertEqual(deduplicate_run_name(root, 'newroute'), 'newroute')


if __name__ == '__main__':
    unittest.main()
