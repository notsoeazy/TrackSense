"""Offline, mocked tile and visibility checks; no live network requests."""
import tempfile
import tkinter as tk
import unittest
from unittest.mock import patch
from urllib.error import URLError

import helpers
from gui import RecorderGUI
from location_map import tile_position
from test_serial_smoke import wait_for


class MapTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('No display')
        self.dialog_patches = [patch('tkinter.messagebox.'+name) for name in ('showinfo', 'showwarning', 'showerror')]
        for item in self.dialog_patches: item.start()
        self.tmp = tempfile.TemporaryDirectory()
        self.app = RecorderGUI(self.root, self.tmp.name)
        self.root.update()

    def tearDown(self):
        if hasattr(self, 'app'):
            self.app.map_view.close()
        if hasattr(self, 'root'):
            for callback in self.root.tk.call('after', 'info'):
                self.root.after_cancel(callback)
            self.root.destroy()
        if hasattr(self, 'tmp'): self.tmp.cleanup()
        for item in getattr(self, 'dialog_patches', []): item.stop()

    def test_offline_map_does_not_hide_valid_gps_speed_or_block_annotations(self):
        with patch('location_map.urlopen', side_effect=URLError('offline')) as network:
            self.app.map_view.cache = self.app.output/'tiles'
            self.app.tabs.select(self.app.location_tab)
            self.root.update()
            gps = {'lat': 13.62, 'lon': 123.18, 'speed': 17.5, 'utc': '2026', 'valid': 1}
            state = {'gps': gps, 'gps_live': True}
            self.app.update_preview(state)
            wait_for(lambda: self.app.map_view.failed, pump=self.root.update)
            self.assertIn('offline', self.app.map_view.status.get())
            self.assertEqual(self.app.speed_text.get(), '17.5 km/h')
            self.assertTrue(self.app.label_buttons[0].winfo_viewable())
            self.assertIn('13.620000', self.app.gps_text.get())
            self.app.update_preview({'gps': gps, 'gps_live': False})
            self.assertEqual(self.app.speed_text.get(), '— km/h')
            self.assertFalse(self.app.map_view.valid)
            self.app.tabs.select(0); self.root.update()
            self.assertFalse(self.app.map_view.active.is_set())
            self.assertEqual(network.call_count, 1)
            self.app.handle_event('disconnected', '')
            self.assertIsNone(self.app.map_view.position)

    def test_mock_tiles_render_and_are_cached_without_a_dependency(self):
        image = tk.PhotoImage(master=self.root, width=256, height=256)
        image.put('#dfe8d8', to=(0, 0, 256, 256))
        data = image.data(format='png')
        class Response:
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def read(self, count): return data
        with patch('location_map.urlopen', return_value=Response()) as network:
            self.app.map_view.cache = self.app.output/'tiles'
            self.app.tabs.select(self.app.location_tab); self.root.update()
            self.app.update_preview({'gps': {'lat': 13.62, 'lon': 123.18, 'speed': 0}, 'gps_live': True})
            wait_for(lambda: self.app.map_view.status.get().startswith('Live GPS'), pump=self.root.update)
            self.assertTrue(self.app.map_view.images)
            self.assertTrue(list((self.app.output/'tiles').glob('*.png')))
            request = network.call_args.args[0]
            self.assertIn('TrackSense', request.get_header('User-agent'))
            self.assertEqual(network.call_args.kwargs['timeout'], 3)
            self.app.map_view.change_zoom(1)
            self.app.map_view.recenter()
            self.assertEqual(self.app.map_view.zoom, 17)
        self.assertAlmostEqual(tile_position(0, 0, 2)[0], 2)

    def test_slow_network_isolated_from_recording_and_marker_acknowledgements(self):
        import threading
        import time
        from helpers import calibrated_capture
        from capture import SerialWorker
        from test_serial_smoke import FirmwarePort
        model, now = calibrated_capture(self.tmp.name)
        model.confirm(now, attested=True)
        model.start('slow network', '', now)
        class Port(FirmwarePort):
            def write(self, command):
                if command == b'INFO\n':
                    self.commands.append(command)
                    return len(command)
                return super().write(command)
        fake = Port()
        fake.seq, fake.tick, fake.live = 7501, model.last[1], True
        worker = SerialWorker('TEST', self.tmp.name)
        worker.model = model
        model.last_sample_host = time.monotonic()
        model.latest_side_host = [model.last_sample_host]*2
        started, release = threading.Event(), threading.Event()
        def blocked_request(*args, **kwargs):
            started.set()
            release.wait(3)
            raise URLError('offline')
        self.app.worker = worker
        self.app.map_view.cache = self.app.output/'tiles'
        try:
            with patch('serial.Serial', return_value=fake), patch('location_map.urlopen', side_effect=blocked_request):
                worker.start()
                self.app.tabs.select(self.app.location_tab)
                self.root.update()
                self.app.map_view.update_fix({'lat': 13.62, 'lon': 123.18}, True)
                wait_for(started.is_set, pump=self.root.update)
                before = model.run.count
                worker.submit('annotate', label='pothole')
                wait_for(lambda: 'Logged pothole' in self.app.log_text.get('1.0', 'end'), pump=self.root.update)
                wait_for(lambda: model.run.count >= before+40, pump=self.root.update)
                self.assertFalse(release.is_set())
                self.assertEqual(model.run.gaps, 0)
                self.assertEqual(model.rejected, 0)
                release.set()
                worker.submit('stop')
                wait_for(lambda: model.run is None, pump=self.root.update)
        finally:
            release.set()
            worker.submit('disconnect'); worker.join(timeout=4)
            fake.shutdown.set(); fake.producer.join(timeout=2)

    def test_stalled_dns_has_a_ui_deadline_without_blocking_tk(self):
        import time
        # Avoid starting a network thread: model a request whose DNS never returns.
        view = self.app.map_view
        view.active.set()
        view.position = view.center = (13.62, 123.18)
        view.pending_since = time.monotonic()-6
        before = view.generation
        view.poll()
        self.assertTrue(view.failed)
        self.assertGreater(view.generation, before)
        self.assertIn('offline', view.status.get())

    def test_wrong_tile_dimensions_are_rejected_before_caching(self):
        image = tk.PhotoImage(master=self.root, width=1, height=1)
        data = image.data(format='png')
        class Response:
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def read(self, count): return data
        with patch('location_map.urlopen', return_value=Response()):
            self.app.map_view.cache = self.app.output/'tiles'
            self.app.tabs.select(self.app.location_tab); self.root.update()
            self.app.map_view.update_fix({'lat': 13.62, 'lon': 123.18}, True)
            wait_for(lambda: self.app.map_view.failed, pump=self.root.update)
            self.assertFalse(list((self.app.output/'tiles').glob('*.png')))
