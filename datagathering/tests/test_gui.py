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
        finally:
            for callback in root.tk.call('after', 'info'):
                root.after_cancel(callback)
            root.destroy()
