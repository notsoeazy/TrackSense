"""Exercise real Tk widgets and button callbacks. Skips when no desktop/Tk is available."""
import csv
import json
import tempfile
import unittest
from unittest.mock import patch

import helpers  # Makes the project's laptop modules importable from the test suite.
from test_serial_smoke import FirmwarePort, wait_for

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
                app.attested.set(True)
                root.update()
                app.refresh_state()
                app.calibrate_button.invoke()
                wait_for(lambda: app.worker.model.calibrating, pump=root.update)
                fake.baseline()
                wait_for(lambda: str(app.confirm_button['state']) == 'normal', pump=root.update)
                self.assertIn('13.620000', app.gps_text.get())
                self.assertIn('123.180000', app.gps_text.get())
                app.confirm_button.invoke()
                wait_for(lambda: str(app.start_button['state']) == 'normal', pump=root.update)
                app.start_button.invoke()
                wait_for(lambda: str(app.label_buttons[0]['state']) == 'normal', pump=root.update)
                app.condition.set('PH-1')
                app.label_buttons[0].invoke()
                wait_for(lambda: app.worker.model.history and not app.worker.model.pending, pump=root.update)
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
                root.destroy()
