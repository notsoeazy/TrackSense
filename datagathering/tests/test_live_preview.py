"""Real Tk rendering: full-rate impacts, hidden views, compact layout, failure reports."""
import tempfile
import tkinter as tk
import unittest
from unittest.mock import patch

from helpers import DEVICE, sample
from calibration import stationary_report
from gui import RecorderGUI
from test_serial_smoke import wait_for


class LivePreviewTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('No desktop')
        self.root.overrideredirect(True)
        self.tmp = tempfile.TemporaryDirectory()
        self.app = RecorderGUI(self.root, self.tmp.name)
        self.root.update()
        self.app.sync_visibility()

    def tearDown(self):
        if hasattr(self, 'app'):
            self.app.map_view.close()
        if hasattr(self, 'root'):
            for callback in self.root.tk.call('after', 'info'): self.root.after_cancel(callback)
            self.root.destroy()
        if hasattr(self, 'tmp'): self.tmp.cleanup()

    def test_sub_snapshot_impact_is_drawn_and_hidden_graphs_do_no_work(self):
        rows = []
        for i in range(375):
            values = [0., 0., 1., 0., 0., 0.]
            if i == 173: values[2], values[3] = 6., 24.
            rows.append((i, 1_000_000+i*2667, 1_000_100+i*2667,
                         values, values, 1, 1))
        self.app.accept_preview({'epoch': 1, 'rows': rows})
        self.assertEqual(len(self.app.traces[0]), 375)
        self.assertEqual(self.app.traces[0][173][1][2], 6.)
        for canvas, color in ((self.app.canvases[0], '#cb7621'), (self.app.canvases[2], '#2368c4')):
            lines = [canvas.coords(item) for item in canvas.find_all()
                     if canvas.type(item) == 'line' and canvas.itemcget(item, 'fill') == color]
            ys = [y for points in lines for y in points[1::2]]
            self.assertGreater(max(ys)-min(ys), 10)
        self.app.tabs.select(1); self.root.update()
        self.assertFalse(self.app.preview_visible)
        with patch.object(self.app, 'render_graphs') as draw:
            self.app.accept_preview({'epoch': 1, 'rows': rows})
            draw.assert_not_called()
        self.assertFalse(self.app.traces[0])

    def test_compact_controls_and_failure_report_remain_usable(self):
        self.root.overrideredirect(True)  # Isolate layout from the tiling desktop window manager.
        self.root.geometry('980x700')
        wait_for(lambda: self.root.winfo_height() == 700, pump=self.root.update)
        self.root.update()
        self.assertTrue(self.app.compact_log.winfo_ismapped())
        self.assertFalse(self.app.log_text.winfo_ismapped())
        for button in [*self.app.label_buttons, self.app.stop_button]:
            self.assertTrue(button.winfo_viewable())
            self.assertLess(button.winfo_rooty()+button.winfo_height(),
                            self.root.winfo_rooty()+self.root.winfo_height())
        for canvas in self.app.canvases:
            self.assertGreaterEqual(canvas.winfo_height(), 55)
        self.app.log('Logged pothole at 12.000 s')
        self.app.show_log(); self.root.update()
        self.assertIn('Logged pothole', self.app.log_window_text.get('1.0', 'end'))
        rows = [sample(i) for i in range(7501)]
        rows[100][4] = -1
        self.app.report = stationary_report(rows, DEVICE)
        self.app.show_report(); self.root.update()
        self.assertTrue(self.app.report_window.winfo_exists())
        self.assertFalse(self.app.report['passed'])
        self.assertEqual(self.app.report['right']['sample_count'], 7501)
        self.assertEqual(str(self.app.start_button['state']), 'disabled')
