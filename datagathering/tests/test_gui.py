"""Exercise real Tk widgets and button callbacks. Skips when no desktop/Tk is available."""
import csv
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import helpers  # Makes the project's laptop modules importable from the test suite.
from test_serial_smoke import FirmwarePort, wait_for
from helpers import DEVICE, gps, sample, wire_sample
from capture import Capture

try:
    import tkinter as tk
    from gui import RecorderGUI
except ImportError:
    tk = None


@unittest.skipIf(tk is None, 'Tk runtime unavailable')
class GUISmokeTest(unittest.TestCase):
    def test_buttons_calibrate_confirm_record_label_stop_and_reconnect(self):
        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest('No graphical display available')
        fake = FirmwarePort()
        with tempfile.TemporaryDirectory() as tmp, patch('serial.Serial', return_value=fake), \
                patch('tkinter.messagebox.showinfo'), patch('tkinter.messagebox.showwarning'), \
                patch('tkinter.simpledialog.askstring', side_effect=lambda *a, **kw: kw.get('initialvalue', 'Run 1')), \
                patch('tkinter.messagebox.showerror') as errors:
            app = RecorderGUI(root, tmp)
            try:
                root.overrideredirect(True)
                root.geometry('980x700+50+50')
                root.update()
                app.port.set('TEST')
                app.connect_button.invoke()
                wait_for(lambda: app.latest.get('sensors_ready'), pump=root.update)
                self.assertEqual(str(app.start_button['state']), 'disabled')
                app.tabs.select(1)
                root.update()
                app.attested.set(True)
                root.update()
                app.refresh_state()
                app.calibrate_button.invoke()
                wait_for(lambda: app.worker.model.calibrating, pump=root.update)
                fake.baseline()
                wait_for(lambda: str(app.confirm_button['state']) == 'normal', pump=root.update)
                self.assertIn('13.620000', app.gps_text.get())
                self.assertIn('123.180000', app.gps_text.get())
                self.assertTrue(app.report['passed'])
                self.assertTrue(app.report_window.winfo_exists())
                app.report_window.destroy()
                app.report_button.invoke()
                root.update()
                self.assertTrue(app.report_window.winfo_exists())
                app.report_window.destroy()
                app.confirm_button.invoke()
                wait_for(lambda: str(app.start_button['state']) == 'normal', pump=root.update)
                app.start_button.invoke()
                wait_for(lambda: str(app.label_buttons[0]['state']) == 'normal', pump=root.update)
                app.tabs.select(0)
                root.update()
                self.assertTrue(app.label_buttons[0].winfo_viewable())
                self.assertTrue(app.stop_button.winfo_viewable())
                app.condition.set('PH-1')
                app.label_buttons[0].invoke()
                wait_for(lambda: app.worker.model.history and not app.worker.model.pending, pump=root.update)
                wait_for(lambda: 'Logged pothole' in app.log_text.get('1.0', 'end'), pump=root.update)
                wait_for(lambda: str(app.undo_button['state']) == 'normal', pump=root.update)
                app.undo_button.invoke()
                app.label_buttons[3].invoke()
                wait_for(lambda: app.worker.model.active_section is not None, pump=root.update)
                app.stop_button.invoke()
                wait_for(lambda: app.worker.model.last_summary is not None, pump=root.update)
                wait_for(lambda: app.name.get() == 'Run 2', pump=root.update)
                path = app.worker.model.output/'run_001'
                with (path/'annotations.csv').open(newline='') as f: labels = list(csv.DictReader(f))
                self.assertEqual([x['action'] for x in labels], ['mark','undo','start','end'])
                self.assertEqual(json.loads((path/'run.json').read_text())['status'], 'complete')
                self.assertEqual(app.name.get(), 'Run 2')
                self.assertLess(app.stop_button.winfo_rooty()+app.stop_button.winfo_height(), root.winfo_rooty()+root.winfo_height())
                app.connect_button.invoke()
                wait_for(lambda: not app.worker.is_alive(), pump=root.update)
                wait_for(lambda: not app.latest and str(app.start_button['state']) == 'disabled', pump=root.update)
                self.assertEqual(str(app.start_button['state']), 'disabled')
                self.assertFalse(app.latest.get('confirmed'))
                errors.assert_not_called()
            finally:
                if app.worker and app.worker.is_alive():
                    app.worker.submit('disconnect')
                    app.worker.join(timeout=5)
                fake.shutdown.set()
                fake.producer.join(timeout=2)
                for callback in root.tk.call('after', 'info'):
                    root.after_cancel(callback)
                root.destroy()

    def test_live_tab_separates_imus_and_gps_without_recording(self):
        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest('No graphical display available')
        try:
            with tempfile.TemporaryDirectory() as tmp:
                app = RecorderGUI(root, tmp)
                root.update()
                self.assertEqual([app.tabs.tab(tab, 'text') for tab in app.tabs.tabs()],
                                 ['Live Sensors', 'Recording setup', 'Location'])
                model = Capture(tmp)
                model.ingest(('B,' + json.dumps(DEVICE)).encode(), now=1)
                for seq in range(2):
                    model.ingest(wire_sample(sample(seq, left=[102, 0, 1024, 164, 0, 0],
                                                   right=[-205, 0, 1024, -328, 0, 0])), now=1)
                    app.update_preview(model.snapshot(1))
                self.assertIn('+0.100', app.left_text.get())
                self.assertIn('+10.00', app.left_text.get())
                self.assertIn('-0.200', app.right_text.get())
                self.assertIn('-20.00', app.right_text.get())
                for canvas in app.canvases:
                    colors = {canvas.itemcget(item, 'fill') for item in canvas.find_all()}
                    self.assertTrue({'#2368c4', '#228466', '#cb7621'} <= colors)
                model.ingest(wire_sample(sample(2, left_ok=-1)), now=1.1)
                model.ingest(gps(sample(2)[1]), now=1.1)
                state = model.snapshot(1.1)
                self.assertFalse(state['sensors_ready'])
                self.assertFalse(state['gps_ready'])
                app.update_preview(state)
                self.assertIn('waiting', app.left_text.get())
                self.assertIn('Right accel', app.right_text.get())
                self.assertIn('13.620000', app.gps_text.get())
                self.assertIn('123.180000', app.gps_text.get())
                app.update_preview(model.snapshot(1.7))
                self.assertIn('waiting', app.right_text.get())
                self.assertIn('13.620000', app.gps_text.get())
                app.update_preview(model.snapshot(2.2))
                self.assertIn('latitude —', app.gps_text.get())
                model.ingest(gps(sample(3)[1], valid=False, epoch=1), now=2.3)
                app.update_preview(model.snapshot(2.3))
                self.assertIn('latitude —', app.gps_text.get())
                self.assertIsNone(model.run)
                self.assertFalse(list(Path(tmp).glob('run_*')))
                app.handle_event('disconnected', None)
                self.assertIn('disconnected', app.gps_text.get())
                self.assertIn('waiting', app.right_text.get())
        finally:
            for callback in root.tk.call('after', 'info'):
                root.after_cancel(callback)
            root.destroy()

    def test_keyboard_shortcuts_and_button_markers(self):
        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest('No graphical display available')
        try:
            with tempfile.TemporaryDirectory() as tmp:
                app = RecorderGUI(root, tmp)
                root.update()
                self.assertTrue(app.label_buttons[0]['text'].startswith('[1]'))
                self.assertTrue(app.label_buttons[1]['text'].startswith('[2]'))
                self.assertTrue(app.label_buttons[2]['text'].startswith('[3]'))
                self.assertTrue(app.label_buttons[3]['text'].startswith('[4]'))
                self.assertTrue(app.end_button['text'].startswith('[Space]'))
                self.assertTrue(app.undo_button['text'].startswith('[Z]'))

                sent = []
                app.send = lambda action, **details: sent.append((action, details))
                event = lambda keysym, state=0, widget=root: type('E', (), {
                    'keysym': keysym, 'state': state, 'widget': widget
                })()

                # Ignored while not recording.
                app.latest = {'recording': False}
                self.assertIsNone(app.on_keypress(event('1')))
                self.assertEqual(sent, [])

                # Active during recording.
                app.latest = {'recording': True, 'active_section': {'label': 'normal'}, 'undo_available': True}
                self.assertEqual(app.on_keypress(event('1')), 'break')
                self.assertEqual(app.on_keypress(event('2')), 'break')
                self.assertEqual(app.on_keypress(event('3')), 'break')
                self.assertEqual(app.on_keypress(event('4')), 'break')
                self.assertEqual(app.on_keypress(event('space')), 'break')
                self.assertEqual(app.on_keypress(event('z')), 'break')
                self.assertEqual(
                    [(a, d.get('label')) for a, d in sent],
                    [('annotate', 'pothole'), ('annotate', 'speed_bump'),
                     ('annotate', 'normal'), ('annotate', 'bad_road'),
                     ('annotate', 'end'), ('undo', None)],
                )

                # Ignored while typing in Defect ID; Escape returns focus.
                sent.clear()
                with patch.object(root, 'focus_get', return_value=app.condition_entry):
                    self.assertIsNone(app.on_keypress(event('1', widget=app.condition_entry)))
                    self.assertEqual(sent, [])
                    self.assertEqual(app.on_keypress(event('Escape', widget=app.condition_entry)), 'break')

                # Modifier keys (Ctrl/Alt) ignored; Space with no active section still consumes key without sending.
                sent.clear()
                self.assertIsNone(app.on_keypress(event('z', state=0x0004)))
                self.assertIsNone(app.on_keypress(event('1', state=0x0008)))
                app.latest = {'recording': True, 'active_section': None, 'undo_available': False}
                self.assertEqual(app.on_keypress(event('space')), 'break')
                self.assertEqual(app.on_keypress(event('KP_2')), 'break')
                self.assertEqual([(a, d.get('label')) for a, d in sent], [('annotate', 'speed_bump')])
        finally:
            for callback in root.tk.call('after', 'info'):
                root.after_cancel(callback)
            root.destroy()

    def test_code_review_fixes_and_edge_cases(self):
        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest('No graphical display available')
        import queue as pyqueue
        try:
            with tempfile.TemporaryDirectory() as tmp:
                app = RecorderGUI(root, tmp)
                root.update()
                sent = []
                app.send = lambda action, **details: sent.append((action, details))
                app.latest = {'recording': True, 'active_section': None, 'undo_available': False}
                app.refresh_state()

                # 1. Disconnected / rejected send MUST preserve Defect ID and NOT flash button.
                app.worker = None
                app.condition.set('PH-001')
                self.assertFalse(app.annotate('pothole'))
                self.assertEqual(app.condition.get(), 'PH-001')
                self.assertEqual(app.flash_timers, {})
                self.assertEqual(str(app.label_buttons[0]['style']), 'Label.TButton')

                # 2. Only ESP32 marker_acknowledged with matching request_id + revision clears ID and flashes button.
                app.send = lambda action, **details: (sent.append((action, details)), True)[1]
                self.assertTrue(app.annotate('pothole'))
                req1 = sent[-1][1]['request_id']
                self.assertEqual(sent[-1], ('annotate', {'label': 'pothole', 'condition': 'PH-001', 'request_id': req1}))
                # Not cleared yet before ESP32 acknowledges the marker.
                self.assertEqual(app.condition.get(), 'PH-001')
                app.handle_event('marker_acknowledged', {'action': 'mark', 'label': 'pothole', 'condition': 'PH-001', 'request_id': req1})
                self.assertEqual(app.condition.get(), '')
                # Point tap flashes button; rapid re-tap replaces timer cleanly; stopping clears flashes.
                self.assertEqual(str(app.label_buttons[0]['style']), 'ActiveLabel.TButton')
                first_timer = app.flash_timers['pothole']
                app.handle_event('marker_acknowledged', {'action': 'mark', 'label': 'pothole', 'condition': '', 'request_id': None})
                self.assertNotEqual(app.flash_timers['pothole'], first_timer)
                app.latest = {'recording': False}
                app.refresh_state()
                self.assertEqual(app.flash_timers, {})
                self.assertEqual(str(app.label_buttons[0]['style']), 'Label.TButton')

                # Re-entering the EXACT same ID (PH-001 -> PH-002 -> PH-001) bumps revision so an older ack cannot clear it.
                app.latest = {'recording': True}
                app.condition.set('PH-001')
                self.assertTrue(app.annotate('pothole'))
                req_old = sent[-1][1]['request_id']
                app.condition.set('PH-002')
                app.condition.set('PH-001')
                app.handle_event('marker_acknowledged', {'action': 'mark', 'label': 'pothole', 'condition': 'PH-001', 'request_id': req_old})
                self.assertEqual(app.condition.get(), 'PH-001')

                # Failed / interrupted run finalization MUST preserve unsent Defect ID; complete run clears it.
                app.condition.set('PH-RETRY')
                summary_base = {
                    'path': tmp, 'reason': 'USB disconnected',
                    'unacknowledged_markers': [{'marker_id': 'x'}],
                    'quality': {'sample_rows': 10, 'sequence_gaps': 0, 'rows_with_bus_error': 0,
                                'sample_gps_coverage': 1.0, 'left_observed_hz': 375.0, 'right_observed_hz': 375.0},
                }
                with patch('tkinter.messagebox.showinfo'):
                    app.handle_event('finished', {'status': 'failed', **summary_base})
                    self.assertEqual(app.condition.get(), 'PH-RETRY')
                    app.handle_event('finished', {'status': 'complete', **summary_base})
                    self.assertEqual(app.condition.get(), '')

                # Auto-clear OFF preserves Defect ID; section marker_acknowledged also preserves ID.
                app.auto_clear_id.set(False)
                app.condition.set('SB-002')
                self.assertTrue(app.annotate('speed_bump'))
                req_sb = sent[-1][1]['request_id']
                app.handle_event('marker_acknowledged', {'action': 'mark', 'label': 'speed_bump', 'condition': 'SB-002', 'request_id': req_sb})
                self.assertEqual(app.condition.get(), 'SB-002')
                app.auto_clear_id.set(True)
                app.handle_event('marker_acknowledged', {'action': 'start', 'label': 'normal', 'condition': 'SB-002', 'request_id': None})
                self.assertEqual(app.condition.get(), 'SB-002')

                # Verify Capture emits marker_acknowledged ONLY after ESP32 M,<token>,<tick>, not on request.
                model, now = helpers.calibrated_capture(tmp)
                model.confirm(now, attested=True)
                model.start('Ack test', '', now)
                model.notices.clear()
                model.annotate('pothole', 'PH-ACK', request_id=42)
                self.assertFalse(any(ev == 'marker_acknowledged' for ev, _ in model.notices))
                token = next(iter(model.pending))
                model.ingest(f'M,{token},{int((now + 0.05)*1e6)}\n'.encode(), now=now + 0.05)
                acks = [val for ev, val in model.notices if ev == 'marker_acknowledged']
                self.assertEqual(len(acks), 1)
                self.assertEqual(acks[0]['request_id'], 42)
                self.assertEqual(acks[0]['condition'], 'PH-ACK')
                model.finish('complete', 'done')

                # 2. Pop-out log window appends incrementally and handles close cleanly.
                app.show_log()
                root.update()
                app.log('First diagnostic message')
                app.log('Second diagnostic message')
                pop_text = app.log_window_text.get('1.0', 'end')
                self.assertIn('First diagnostic message', pop_text)
                self.assertIn('Second diagnostic message', pop_text)
                app.log_window.destroy()
                app.log('After popout closed')  # Must not raise TclError.

                # 3. poll() drains queued snapshots and calls update_preview once with the latest.
                fake_worker = type('W', (), {
                    'preview_batches': pyqueue.Queue(),
                    'snapshots': pyqueue.Queue(),
                    'events': pyqueue.Queue(),
                    'is_alive': lambda self: False,
                })()
                fake_worker.snapshots.put({'recording': True, 'seq': 1})
                fake_worker.snapshots.put({'recording': True, 'seq': 2})
                fake_worker.snapshots.put({'recording': True, 'seq': 3})
                app.worker = fake_worker
                seen = []
                app.update_preview = lambda state: seen.append(state['seq'])
                app.poll()
                self.assertEqual(seen, [3])
                self.assertEqual(app.latest['seq'], 3)

                # 4. close() while disconnected closes map_view and clears flashes before destroying root.
                app.latest = {'recording': False}
                app.worker = None
                with patch.object(app.map_view, 'close') as map_close, \
                        patch.object(root, 'destroy') as root_destroy:
                    app.close()
                    map_close.assert_called_once()
                    root_destroy.assert_called_once()
                    self.assertEqual(app.flash_timers, {})
        finally:
            for callback in root.tk.call('after', 'info'):
                root.after_cancel(callback)
            root.destroy()

    def test_real_tk_space_on_focused_button_does_not_double_fire(self):
        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest('No graphical display available')
        try:
            with tempfile.TemporaryDirectory() as tmp:
                app = RecorderGUI(root, tmp)
                root.overrideredirect(True)
                root.geometry('980x700+50+50')
                root.update()
                sent = []
                app.send = lambda action, **details: (sent.append((action, details)), True)[1]
                app.latest = {'recording': True, 'active_section': {'label': 'normal'}, 'undo_available': True}
                app.refresh_state()
                root.update()

                # Focus Pothole button and dispatch REAL Tk Space key events.
                pothole_btn = app.label_buttons[0]
                pothole_btn.focus_force()
                root.update()
                pothole_btn.event_generate('<KeyPress-space>')
                pothole_btn.event_generate('<KeyRelease-space>')
                root.update()
                # Must ONLY trigger End Section — NEVER invoke the focused Pothole button.
                self.assertEqual([(a, d.get('label')) for a, d in sent], [('annotate', 'end')])

                # Real Tk '1' while focused on button triggers Pothole.
                sent.clear()
                pothole_btn.event_generate('<KeyPress-1>')
                root.update()
                self.assertEqual([(a, d.get('label')) for a, d in sent], [('annotate', 'pothole')])

                # Real Tk '1' while focused on Defect ID types into entry instead of annotating.
                sent.clear()
                app.condition.set('')
                app.condition_entry.focus_force()
                root.update()
                app.condition_entry.event_generate('<KeyPress-1>')
                root.update()
                self.assertEqual(sent, [])
                self.assertEqual(app.condition.get(), '1')
        finally:
            for callback in root.tk.call('after', 'info'):
                root.after_cancel(callback)
            root.destroy()

    def test_gps_raw_nmea_log_and_detection_states(self):
        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest('No graphical display available')

        def nmea_line(tick, body):
            cs = 0
            for ch in body:
                cs ^= ord(ch)
            return f'N,{tick},${body}*{cs:02X}\n'.encode('ascii')

        try:
            with tempfile.TemporaryDirectory() as tmp:
                app = RecorderGUI(root, tmp)
                root.update()
                model = Capture(tmp)
                model.ingest(('B,' + json.dumps(DEVICE)).encode(), now=1.0)

                # 1. Garbled NMEA from ESP32 (wrong baud rate) is surfaced immediately.
                model.ingest(b'E,1000000,nmea_invalid_or_overflow\n', now=1.1)
                app.update_preview(model.snapshot(1.1))
                self.assertIn('garbled data', app.gps_text.get())
                self.assertIn('nmea_invalid_or_overflow', app.gps_log_text.get('1.0', 'end'))

                # 2. Valid NMEA without fix (void RMC + 0-sat GGA) proves GPS module is detected.
                model.ingest(nmea_line(1200000, 'GNRMC,,V,,,,,,,,,,N'), now=1.2)
                model.ingest(nmea_line(1205000, 'GNGGA,,,,,,0,00,99.99,,,,,,'), now=1.2)
                app.update_preview(model.snapshot(1.2))
                self.assertIn('module detected', app.gps_text.get())
                self.assertIn('0 sats', app.gps_text.get())
                self.assertIn('latitude —', app.gps_text.get())
                log_body = app.gps_log_text.get('1.0', 'end')
                self.assertIn('$GNRMC,,V,,,,,,,,,,N*', log_body)
                self.assertIn('$GNGGA,,,,,,0,00,99.99,,,,,,*', log_body)

                # 3. Pop-out GPS Log window inherits history and receives live incremental updates.
                app.show_gps_log()
                root.update()
                self.assertTrue(app.gps_log_window.winfo_exists())
                self.assertIn('$GNGGA', app.gps_log_window_text.get('1.0', 'end'))

                # 4. Valid fix + GGA satellites update both status bar and pop-out log; bad checksum is tagged.
                model.ingest(nmea_line(1400000, 'GNGGA,000001.00,1337.2000,N,12310.8000,E,1,07,1.1,10.0,M,,M,,'), now=1.4)
                model.ingest(gps(1405000, valid=True, epoch=1), now=1.4)
                model.ingest(b'N,1410000,$GNRMC,bad*00\n', now=1.4)
                app.update_preview(model.snapshot(1.4))
                self.assertIn('7 sats', app.gps_text.get())
                self.assertIn('13.620000', app.gps_text.get())
                self.assertIn('[BAD:', app.gps_log_window_text.get('1.0', 'end'))

                # 5. Pause holds display; Clear empties both widgets cleanly.
                app.gps_log_paused.set(True)
                model.ingest(nmea_line(1600000, 'GNTXT,01,01,02,PAUSED_SENTENCE'), now=1.6)
                app.update_preview(model.snapshot(1.6))
                self.assertNotIn('PAUSED_SENTENCE', app.gps_log_text.get('1.0', 'end'))
                app.gps_log_paused.set(False)
                app.clear_gps_log()
                self.assertEqual(app.gps_log_text.get('1.0', 'end-1c'), '')
                self.assertEqual(app.gps_log_window_text.get('1.0', 'end-1c'), '')
                model.ingest(nmea_line(1800000, 'GNTXT,01,01,02,RESUMED_OK'), now=1.8)
                app.update_preview(model.snapshot(1.8))
                self.assertIn('RESUMED_OK', app.gps_log_text.get('1.0', 'end'))
                self.assertIn('RESUMED_OK', app.gps_log_window_text.get('1.0', 'end'))
        finally:
            for callback in root.tk.call('after', 'info'):
                root.after_cancel(callback)
            root.destroy()

    def test_single_imu_and_no_gps_override_workflow_via_gui(self):
        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest('No graphical display available')

        class SingleNoGpsPort(FirmwarePort):
            def _row(self, seq=0):
                row = sample(seq)
                row[5] = 0
                row[21] = 0
                return row

            def write(self, command):
                self.commands.append(command)
                if command == b'INFO\n':
                    self.feed(('B,' + json.dumps(DEVICE) + '\n').encode() + wire_sample(self._row()) + b'\n')
                elif command.startswith(b'MARK '):
                    token = command.decode().strip().split()[1]
                    self.feed(f'M,{token},{self.tick + 1000}\n'.encode())
                return len(command)

            def baseline(self):
                lines = [wire_sample(self._row(seq)) for seq in range(1, 7502)]
                self.seq = 7501
                self.tick = self._row(self.seq)[1]
                self.feed(b'\n'.join(lines) + b'\n')
                self.live = True

            def produce(self):
                while not self.shutdown.wait(.0027):
                    if not self.live:
                        continue
                    self.seq += 1
                    row = self._row(self.seq)
                    self.tick = row[1]
                    self.feed(wire_sample(row) + b'\n')

        fake = SingleNoGpsPort()
        with tempfile.TemporaryDirectory() as tmp, patch('serial.Serial', return_value=fake), \
                patch('tkinter.messagebox.showinfo'), patch('tkinter.messagebox.showwarning'), \
                patch('tkinter.simpledialog.askstring', side_effect=lambda *a, **kw: kw.get('initialvalue', 'Run 1')), \
                patch('tkinter.messagebox.showerror') as errors:
            app = RecorderGUI(root, tmp)
            try:
                root.overrideredirect(True)
                root.geometry('980x700+50+50')
                root.update()
                app.port.set('TEST')
                app.connect_button.invoke()
                wait_for(lambda: app.latest.get('left_ok'), pump=root.update)
                # Strict mode by default blocks calibration & start with single IMU.
                app.tabs.select(1)
                app.attested.set(True)
                app.refresh_state()
                self.assertEqual(str(app.calibrate_button['state']), 'disabled')
                self.assertEqual(str(app.start_button['state']), 'disabled')

                # Enable single-IMU and no-GPS toggles.
                app.allow_no_gps_check.invoke()
                app.allow_partial_imu_check.invoke()
                wait_for(lambda: str(app.calibrate_button['state']) == 'normal', pump=root.update)
                app.calibrate_button.invoke()
                wait_for(lambda: app.worker.model.calibrating, pump=root.update)
                fake.baseline()
                wait_for(lambda: str(app.confirm_button['state']) == 'normal', pump=root.update)
                self.assertEqual(app.confirm_button['text'], 'Confirm IMU (no GPS)')
                self.assertTrue(app.report['passed'])
                self.assertEqual(app.report['sides'], ['left'])
                self.assertTrue(app.report_window.winfo_exists())
                app.report_window.destroy()

                app.confirm_button.invoke()
                wait_for(lambda: str(app.start_button['state']) == 'normal', pump=root.update)
                self.assertIn('Left IMU only', app.quality_text.get())
                self.assertIn('no GPS', app.quality_text.get())
                app.start_button.invoke()
                wait_for(lambda: app.latest.get('recording'), pump=root.update)
                self.assertIn('LEFT ONLY', app.quality_text.get())
                self.assertIn('NO GPS', app.quality_text.get())
                app.stop_button.invoke()
                wait_for(lambda: app.worker.model.last_summary is not None, pump=root.update)

                manifest = json.loads((Path(tmp) / 'run_001' / 'run.json').read_text())
                self.assertEqual(manifest['status'], 'complete')
                self.assertEqual(manifest['active_imus_at_start'], ['left'])
                self.assertFalse(manifest['gps_ready_at_start'])
                self.assertTrue(manifest['calibrated_at_start'])
                self.assertLess(app.stop_button.winfo_rooty() + app.stop_button.winfo_height(),
                                root.winfo_rooty() + root.winfo_height())
                errors.assert_not_called()
            finally:
                if app.worker and app.worker.is_alive():
                    app.worker.submit('disconnect')
                    app.worker.join(timeout=5)
                fake.shutdown.set()
                fake.producer.join(timeout=2)
                for callback in root.tk.call('after', 'info'):
                    root.after_cancel(callback)
                root.destroy()

    def test_uncalibrated_mobile_run_via_gui(self):
        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest('No graphical display available')

        class RightOnlyNoGpsPort(FirmwarePort):
            def _row(self, seq=0):
                row = sample(seq)
                row[4] = 0
                row[20] = 0
                return row

            def write(self, command):
                self.commands.append(command)
                if command == b'INFO\n':
                    self.feed(('B,' + json.dumps(DEVICE) + '\n').encode() + wire_sample(self._row()) + b'\n')
                    self.live = True
                elif command.startswith(b'MARK '):
                    token = command.decode().strip().split()[1]
                    self.feed(f'M,{token},{self.tick + 1000}\n'.encode())
                return len(command)

            def produce(self):
                while not self.shutdown.wait(.0027):
                    if not self.live:
                        continue
                    self.seq += 1
                    row = self._row(self.seq)
                    self.tick = row[1]
                    self.feed(wire_sample(row) + b'\n')

        fake = RightOnlyNoGpsPort()
        with tempfile.TemporaryDirectory() as tmp, patch('serial.Serial', return_value=fake), \
                patch('tkinter.messagebox.showinfo'), patch('tkinter.messagebox.showwarning'), \
                patch('tkinter.simpledialog.askstring', side_effect=lambda *a, **kw: kw.get('initialvalue', 'Run 1')), \
                patch('tkinter.messagebox.showerror') as errors:
            app = RecorderGUI(root, tmp)
            try:
                root.overrideredirect(True)
                root.geometry('980x700+50+50')
                root.update()
                # Enable all three overrides before connecting to verify init sync.
                app.allow_no_gps_check.invoke()
                app.allow_partial_imu_check.invoke()
                app.allow_uncalibrated_check.invoke()
                app.port.set('TEST')
                app.connect_button.invoke()
                wait_for(lambda: str(app.start_button['state']) == 'normal', pump=root.update)
                self.assertIn('uncalibrated', app.quality_text.get())
                app.start_button.invoke()
                wait_for(lambda: app.latest.get('recording'), pump=root.update)
                self.assertIn('UNCALIBRATED', app.quality_text.get())
                self.assertIn('RIGHT ONLY', app.quality_text.get())
                # Override checkboxes must be locked while recording.
                self.assertEqual(str(app.allow_uncalibrated_check['state']), 'disabled')
                app.stop_button.invoke()
                wait_for(lambda: app.worker.model.last_summary is not None, pump=root.update)

                manifest = json.loads((Path(tmp) / 'run_001' / 'run.json').read_text())
                self.assertEqual(manifest['status'], 'complete')
                self.assertIsNone(manifest['calibration'])
                self.assertFalse(manifest['calibrated_at_start'])
                self.assertFalse(manifest['gps_ready_at_start'])
                self.assertEqual(manifest['active_imus_at_start'], ['right'])
                errors.assert_not_called()
            finally:
                if app.worker and app.worker.is_alive():
                    app.worker.submit('disconnect')
                    app.worker.join(timeout=5)
                fake.shutdown.set()
                fake.producer.join(timeout=2)
                for callback in root.tk.call('after', 'info'):
                    root.after_cancel(callback)
                root.destroy()

    def test_apply_previous_baseline_after_unexpected_stop_via_gui(self):
        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest('No graphical display available')

        class MovingRebootPort(FirmwarePort):
            def write(self, command):
                self.commands.append(command)
                if command == b'INFO\n':
                    boot_dev = {**DEVICE, 'boot_id': 'after-usb-drop'}
                    row = sample(0)
                    self.feed(('B,' + json.dumps(boot_dev) + '\n').encode() +
                              gps(row[1] - 500, valid=True, epoch=1, speed='25.0') + b'\n' +
                              wire_sample(row) + b'\n')
                    self.live = True
                elif command.startswith(b'MARK '):
                    token = command.decode().strip().split()[1]
                    self.feed(f'M,{token},{self.tick + 1000}\n'.encode())
                return len(command)

            def produce(self):
                while not self.shutdown.wait(.0027):
                    if not self.live:
                        continue
                    self.seq += 1
                    row = sample(self.seq)
                    self.tick = row[1]
                    data = b''
                    if self.seq % 20 == 0:
                        data += gps(row[1] - 500, valid=True, epoch=self.seq // 20 + 1, speed='25.0') + b'\n'
                    self.feed(data + wire_sample(row) + b'\n')

        fake1 = FirmwarePort()
        fake2 = MovingRebootPort()
        ports = iter([fake1, fake2])
        with tempfile.TemporaryDirectory() as tmp, patch('serial.Serial', side_effect=lambda *a, **kw: next(ports)), \
                patch('tkinter.messagebox.showinfo'), patch('tkinter.messagebox.showwarning'), \
                patch('tkinter.simpledialog.askstring', side_effect=lambda *a, **kw: kw.get('initialvalue', 'Run 1')), \
                patch('tkinter.messagebox.showerror'):
            app = RecorderGUI(root, tmp)
            try:
                root.overrideredirect(True)
                root.geometry('980x700+50+50')
                root.update()
                app.port.set('TEST')
                app.connect_button.invoke()
                wait_for(lambda: app.latest.get('sensors_ready'), pump=root.update)
                self.assertEqual(str(app.apply_baseline_button['state']), 'disabled')

                # First connection: calibrate, confirm, start, then drop USB unexpectedly.
                app.tabs.select(1)
                app.attested.set(True)
                app.refresh_state()
                app.calibrate_button.invoke()
                wait_for(lambda: app.worker.model.calibrating, pump=root.update)
                fake1.baseline()
                wait_for(lambda: str(app.confirm_button['state']) == 'normal', pump=root.update)
                app.report_window.destroy()
                app.confirm_button.invoke()
                wait_for(lambda: str(app.start_button['state']) == 'normal', pump=root.update)
                app.start_button.invoke()
                wait_for(lambda: app.latest.get('recording'), pump=root.update)
                fake1.broken = True
                wait_for(lambda: not app.worker.is_alive() and not app.latest, pump=root.update)

                # Reconnect on the move: apply previous baseline and immediately start run_002.
                app.connect_button.invoke()
                wait_for(lambda: str(app.apply_baseline_button['state']) == 'normal', pump=root.update)
                self.assertEqual(str(app.start_button['state']), 'disabled')
                app.apply_baseline_button.invoke()
                wait_for(lambda: str(app.start_button['state']) == 'normal', pump=root.update)
                self.assertIn('reused baseline', app.quality_text.get())
                self.assertEqual(str(app.report_button['state']), 'normal')
                app.start_button.invoke()
                wait_for(lambda: app.latest.get('recording'), pump=root.update)
                self.assertIn('REUSED BASELINE', app.quality_text.get())
                app.stop_button.invoke()
                wait_for(lambda: app.worker.model.last_summary is not None, pump=root.update)

                m2 = json.loads((Path(tmp) / 'run_002' / 'run.json').read_text())
                self.assertEqual(m2['status'], 'complete')
                self.assertTrue(m2['calibrated_at_start'])
                self.assertTrue(m2['baseline_reused'])
                self.assertTrue(m2['calibration']['reused_from_previous'])
            finally:
                if app.worker and app.worker.is_alive():
                    app.worker.submit('disconnect')
                    app.worker.join(timeout=5)
                for fake in (fake1, fake2):
                    fake.shutdown.set()
                    fake.producer.join(timeout=2)
                for callback in root.tk.call('after', 'info'):
                    root.after_cancel(callback)
                root.destroy()

    def test_run_name_prompt_synced_graph_limits_and_offline_gps_confirm(self):
        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest('No graphical display available')
        fake = FirmwarePort()
        prompted = []
        def fake_prompt(*args, **kwargs):
            prompted.append(kwargs.get('initialvalue'))
            return 'adnu' if len(prompted) == 1 else kwargs.get('initialvalue')

        with tempfile.TemporaryDirectory() as tmp, patch('serial.Serial', return_value=fake), \
                patch('tkinter.messagebox.showinfo'), patch('tkinter.messagebox.showwarning'), \
                patch('tkinter.simpledialog.askstring', side_effect=fake_prompt), \
                patch('tkinter.messagebox.showerror') as errors:
            app = RecorderGUI(root, tmp)
            try:
                root.overrideredirect(True)
                root.geometry('980x700+50+50')
                root.update()
                # Verify synced L/R auto limits and fixed limits.
                app.traces[0].append((1.0, [0.0, 0.0, 5.0, 0.0, 0.0, 120.0]))
                app.traces[1].append((1.0, [0.0, 0.0, 1.0, 0.0, 0.0, 10.0]))
                app.sync_graph_limits.set(True)
                self.assertEqual(app._graph_y_bounds(0), app._graph_y_bounds(1))
                self.assertEqual(app._graph_y_bounds(2), app._graph_y_bounds(3))
                app.accel_limit_g.set(8.0)
                app.gyro_limit_dps.set(500.0)
                app.graph_fixed_limits.set(True)
                app._on_graph_limit_change()
                self.assertEqual(app._graph_y_bounds(0), (-8.0, 8.0))
                self.assertEqual(app._graph_y_bounds(1), (-8.0, 8.0))
                self.assertEqual(app._graph_y_bounds(2), (-500.0, 500.0))
                self.assertEqual(app._graph_y_bounds(3), (-500.0, 500.0))

                # Simulate offline map (no Wi-Fi) while GPS output is live; Confirm + Start must still work.
                app.map_view.failed = True
                app.port.set('TEST')
                app.connect_button.invoke()
                wait_for(lambda: app.latest.get('sensors_ready'), pump=root.update)
                app.attested.set(True)
                app.refresh_state()
                app.calibrate_button.invoke()
                wait_for(lambda: app.worker.model.calibrating, pump=root.update)
                fake.baseline()
                wait_for(lambda: str(app.confirm_button['state']) == 'normal', pump=root.update)
                app.report_window.destroy()
                app.confirm_button.invoke()
                wait_for(lambda: str(app.start_button['state']) == 'normal', pump=root.update)

                # Run 1 named "adnu" -> next suggested name must automatically be "adnu-1".
                app.start_button.invoke()
                wait_for(lambda: app.latest.get('recording'), pump=root.update)
                app.stop_button.invoke()
                wait_for(lambda: app.worker.model.last_summary is not None, pump=root.update)
                wait_for(lambda: app.name.get() == 'adnu-1', pump=root.update)
                m1 = json.loads((Path(tmp) / 'run_001' / 'run.json').read_text())
                self.assertEqual(m1['name'], 'adnu')

                # Run 2 accepts suggested "adnu-1" -> next suggested becomes "adnu-2".
                wait_for(lambda: str(app.start_button['state']) == 'normal', pump=root.update)
                app.worker.model.last_summary = None
                app.start_button.invoke()
                wait_for(lambda: app.latest.get('recording'), pump=root.update)
                app.stop_button.invoke()
                wait_for(lambda: app.worker.model.last_summary is not None, pump=root.update)
                wait_for(lambda: app.name.get() == 'adnu-2', pump=root.update)
                m2 = json.loads((Path(tmp) / 'run_002' / 'run.json').read_text())
                self.assertEqual(m2['name'], 'adnu-1')
                errors.assert_not_called()
            finally:
                if app.worker and app.worker.is_alive():
                    app.worker.submit('disconnect')
                    app.worker.join(timeout=5)
                fake.shutdown.set()
                fake.producer.join(timeout=2)
                for callback in root.tk.call('after', 'info'):
                    root.after_cancel(callback)
                root.destroy()
