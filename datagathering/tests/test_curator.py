"""Tests for the TrackSense Dataset Curator pipeline, deterministic IDs, deduplication, and GUI."""
import csv
import json
import math
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

CURATOR_DIR = Path(__file__).parents[1] / "curator"
if str(CURATOR_DIR) not in sys.path:
    sys.path.insert(0, str(CURATOR_DIR))

from helpers import DEVICE, gps, sample, wire_sample
from capture import Capture
import pipeline as cp

try:
    import tkinter as tk
    import importlib.util
    _spec = importlib.util.spec_from_file_location("curator_gui", CURATOR_DIR / "gui.py")
    _curator_gui_mod = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(_curator_gui_mod)
    CuratorGUI = _curator_gui_mod.CuratorGUI
except Exception:
    tk = None
    CuratorGUI = None


def _build_synthetic_run(root_dir: Path, *, speed_knots: str = "10.0") -> Path:
    """Create a realistic ~6 s run with a pothole impact, an undone marker, and a normal section."""
    model = Capture(root_dir, allow_no_gps=False, allow_uncalibrated=True)
    model.ingest(("B," + json.dumps(DEVICE)).encode(), now=1.0)
    row0 = sample(0)
    t0 = row0[1] / 1e6
    model.ingest(gps(row0[1] - 500, valid=True, epoch=0, speed=speed_knots), t0)
    model.ingest(wire_sample(row0), t0)
    model.start("Synthetic Run", "curator test", t0)
    path = model.run.path

    # 6 seconds @ 375 Hz = 2250 rows (~30.8 m at 10 knots = 18.52 km/h = 5.14 m/s).
    impact_seq = 750  # t = 2.0 s
    for seq in range(1, 2251):
        left = [0, 0, 1024, 0, 0, 0]
        right = [0, 0, 1024, 0, 0, 0]
        # Inject a clean unilateral pothole pulse around seq=750 (+-15 samples).
        if abs(seq - impact_seq) <= 15:
            phase = (seq - impact_seq) / 15.0 * math.pi
            left[2] = 1024 + int(3500 * math.sin(phase))
        row = sample(seq, left=left, right=right)
        now = row[1] / 1e6
        if seq % 75 == 0:
            model.ingest(gps(row[1] - 500, valid=True, epoch=seq // 75, speed=speed_knots), now)
        model.ingest(wire_sample(row), now)

        # Operator taps pothole 0.5 s AFTER the real impact (human reaction delay).
        if seq == impact_seq + 188:
            model.annotate("pothole", "PH-001")
            tok = next(iter(model.pending))
            model.ingest(f"M,{tok},{row[3]}".encode(), now)
        # Operator taps an accidental speed_bump and immediately undoes it.
        if seq == 1100:
            model.annotate("speed_bump", "")
            tok = next(iter(model.pending))
            model.ingest(f"M,{tok},{row[3]}".encode(), now)
            model.undo()
            tok = next(iter(model.pending))
            model.ingest(f"M,{tok},{row[3] + 1000}".encode(), now)
        # Normal road section from seq=1300 to seq=2100 (~2.13 s, ~11 m).
        if seq == 1300:
            model.annotate("normal", "")
            tok = next(iter(model.pending))
            model.ingest(f"M,{tok},{row[3]}".encode(), now)
        if seq == 2100:
            model.annotate("end")
            tok = next(iter(model.pending))
            model.ingest(f"M,{tok},{row[3]}".encode(), now)

    model.finish("complete", "test")
    return path


class CuratorPipelineTests(unittest.TestCase):
    def test_causal_bandpass_removes_dc_and_preserves_passband(self):
        fs = 375.0
        t = np.arange(3750) / fs  # 10 s
        sig = np.zeros((len(t), 12), dtype=np.float64)
        sig[:, 2] = 1.0 + 0.5 * np.sin(2 * math.pi * 3.0 * t)  # 1 g gravity + 3 Hz signal
        out = cp.causal_bandpass(sig, fs_hz=fs)
        # After settling (last 5 s), DC mean should be ~0 and 3 Hz amplitude preserved (>0.4 g).
        tail = out[1875:, 2]
        self.assertLess(abs(float(np.mean(tail))), 0.02)
        self.assertGreater(float(np.max(tail) - np.min(tail)), 0.8)

    def test_window_generation_peak_snap_deterministic_ids_and_deduplicated_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            runs_dir = Path(tmp) / "runs"
            prep_dir = Path(tmp) / "prepared" / "v1"
            run_dir = _build_synthetic_run(runs_dir)

            run = cp.load_run(run_dir)
            # Undone speed_bump must not appear; only the 1 pothole point and 1 normal section.
            self.assertEqual(len(run.points), 1)
            self.assertEqual(run.points[0]["label"], "pothole")
            self.assertEqual(len(run.sections), 1)
            self.assertEqual(run.sections[0]["label"], "normal")

            sp1 = cp.generate_candidate_windows(run, "spatial")
            sp2 = cp.generate_candidate_windows(run, "spatial")
            tm1 = cp.generate_candidate_windows(run, "timed")

            # Deterministic reproducible IDs across repeated generations.
            self.assertEqual([w["window_id"] for w in sp1], [w["window_id"] for w in sp2])
            self.assertTrue(all(w["window_id"].startswith("SP-") for w in sp1))
            self.assertTrue(all(w["window_id"].startswith("TM-") for w in tm1))

            # Peak-snap should pull the pothole center back near t=2.0 s (impact_seq=750), not t=2.5 s.
            ph_sp = next(w for w in sp1 if w["label"] == "pothole")
            self.assertLess(abs(ph_sp["start_s"] + (ph_sp["end_s"] - ph_sp["start_s"]) / 2 - 2.0), 0.15)
            self.assertAlmostEqual(ph_sp["mean_speed_kmh"], 18.52, places=1)
            self.assertEqual(ph_sp["speed_band"], "15-20")

            # 64x13 tensor shape and speed channel check.
            x_sp = cp.extract_tensor_64x13(run, ph_sp)
            self.assertEqual(x_sp.shape, (64, 13))
            self.assertAlmostEqual(float(np.mean(x_sp[:, 12])), 18.52, places=1)

            # Approve all windows AND inject a duplicate window entry to verify strict deduplication.
            for w in sp1:
                w["status"] = "approved"
            for w in tm1:
                w["status"] = "approved"
            sp_with_dup = sp1 + [dict(sp1[0])]
            cp.save_review(run_dir, run.run_id, "Route-A", sp_with_dup, tm1)

            summary = cp.export_dataset(runs_dir, prep_dir)
            self.assertEqual(summary["signal_mode"], "raw_unfiltered")
            self.assertFalse(summary["filtered"])
            self.assertEqual(summary["domains"]["spatial"]["count"], len(sp1))
            self.assertEqual(summary["domains"]["spatial"]["duplicates_skipped"], 1)
            self.assertEqual(summary["domains"]["timed"]["count"], len(tm1))

            sp_npz = np.load(prep_dir / "spatial_windows.npz")
            self.assertFalse(bool(sp_npz["filtered"]))
            self.assertEqual(sp_npz["X"].shape, (len(sp1), 64, 13))
            # Raw unfiltered export preserves static ~1.0 g gravity on right_az (col 8).
            self.assertAlmostEqual(float(np.mean(sp_npz["X"][:, :, 8])), 1.0, places=2)
            self.assertEqual(len(set(sp_npz["window_ids"].tolist())), len(sp1))
            with (prep_dir / "spatial_metadata.csv").open(newline="", encoding="utf-8") as handle:
                meta = list(csv.DictReader(handle))
            self.assertEqual(len(meta), len(sp1))
            self.assertEqual(meta[0]["route_group"], "Route-A")
            self.assertEqual(meta[0]["calibrated"], "0")
            self.assertIn("uncalibrated", meta[0]["flags"])
            self.assertEqual(summary["domains"]["spatial"]["uncalibrated_count"], len(sp1))
            self.assertAlmostEqual(float(meta[0]["mean_speed_kmh"]), 18.52, places=1)

            # Partial calibration (only left calibrated when both IMUs are present) must still be flagged uncalibrated.
            partial_cal = {
                "left": {
                    "gyro_bias_dps": [0.0, 0.0, 0.0],
                    "rotation_sensor_to_level": [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]],
                }
            }
            partial_run = cp.load_run(run_dir, external_calibration=partial_cal)
            self.assertTrue(partial_run.left_calibrated)
            self.assertFalse(partial_run.right_calibrated)
            self.assertFalse(partial_run.calibrated)
            sp_partial = cp.generate_candidate_windows(partial_run, "spatial")
            self.assertIn("uncalibrated", sp_partial[0]["flags"])


@unittest.skipIf(tk is None, "Tk runtime unavailable")
class CuratorGUISmokeTests(unittest.TestCase):
    def test_curator_gui_tabs_nudge_approve_sync_map_and_export(self):
        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest("No graphical display available")
        with tempfile.TemporaryDirectory() as tmp, patch("tkinter.messagebox.showinfo"), \
                patch("tkinter.messagebox.askyesno", return_value=True):
            runs_dir = Path(tmp) / "runs"
            prep_dir = Path(tmp) / "prepared"
            _build_synthetic_run(runs_dir)
            app = CuratorGUI(root, runs_dir=runs_dir, prepared_dir=prep_dir)
            try:
                root.overrideredirect(True)
                root.geometry("1120x740+40+40")
                root.update()

                self.assertEqual(
                    [app.tabs.tab(t, "text") for t in app.tabs.tabs()],
                    [
                        "Spatial Windows (Model B · 3.2 m)",
                        "Timed Windows (Model A · 0.64 s)",
                        "Location (GPS Map)",
                        "Survey & Conditions",
                        "Dataset & Export",
                    ],
                )
                self.assertIsNotNone(app.run)
                self.assertGreater(len(app.spatial_tab.windows), 0)
                self.assertGreater(len(app.timed_tab.windows), 0)

                # Hazard/class filter isolates potholes cleanly and updates plot; reclassifying the last match must not crash.
                app.spatial_tab.hazard_filter_var.set("pothole")
                app.spatial_tab._on_filter_change()
                self.assertEqual(len(app.spatial_tab.filtered_indices), 1)
                self.assertEqual(app.spatial_tab.windows[app.spatial_tab.filtered_indices[0]]["label"], "pothole")
                # Reclassify the only pothole while filtered to pothole -> must clear cleanly without TypeError.
                app.spatial_tab.class_buttons["speed_bump"].invoke()
                self.assertIsNone(app.spatial_tab.selected_idx)
                self.assertIn("No candidate windows", app.spatial_tab.info_var.get())
                app.spatial_tab.hazard_filter_var.set("All classes")
                app.spatial_tab._on_filter_change()
                app.spatial_tab.select_window(0)
                app.spatial_tab.class_buttons["pothole"].invoke()

                # Nudge, approve, and toggle filtered vs raw in 64x13 extracted preview.
                old_id = app.spatial_tab.windows[0]["window_id"]
                app.spatial_tab.nudge(0.2)
                self.assertNotEqual(app.spatial_tab.windows[0]["window_id"], old_id)
                app.spatial_tab.view_mode.set("extracted")
                app.spatial_tab.use_filtered.set(True)
                app.spatial_tab.redraw_plots()
                self.assertIn("filtered 0.5–15 Hz", app.spatial_tab.ax_detail.get_title(loc="left"))
                app.spatial_tab.use_filtered.set(False)
                app.spatial_tab.redraw_plots()
                self.assertIn("(raw)", app.spatial_tab.ax_detail.get_title(loc="left"))
                app.spatial_tab.use_filtered.set(True)
                app.spatial_tab.set_status("approved", advance=True)
                app.spatial_tab.approve_clean_sections()
                app.spatial_tab.sync_points_to_other()

                # One-click class button reclassifies the selected window and highlights active class.
                app.spatial_tab.select_window(0)
                app.spatial_tab.class_buttons["speed_bump"].invoke()
                self.assertEqual(app.spatial_tab.windows[0]["label"], "speed_bump")
                self.assertEqual(str(app.spatial_tab.class_buttons["speed_bump"]["style"]), "Action.TButton")
                app.spatial_tab.class_buttons["pothole"].invoke()
                self.assertEqual(app.spatial_tab.windows[0]["label"], "pothole")

                # Switch to Timed tab, Location tab, Survey & Conditions tab, and Export tab.
                app.tabs.select(1)
                root.update()
                app.timed_tab.approve_clean_sections()
                app.tabs.select(2)
                root.update()
                self.assertIn("km/h", app.map_view.detail_text.get())

                # Survey & Conditions tab: click Pothole class row -> drill down -> inline preview -> open in inspector.
                app.tabs.select(3)
                root.update()
                app.target_tree.selection_set("cls:pothole")
                app._on_target_class_select()
                self.assertEqual(len(app._survey_windows), 1)
                self.assertEqual(app._survey_windows[0]["label"], "pothole")
                self.assertEqual(app._survey_windows[0]["run_name"], "run_001")
                self.assertIn("run_001", app.survey_ax_imu.get_title(loc="left"))

                # Open in Inspector jumps back to Spatial tab on that exact window.
                target_wid = app._survey_windows[0]["window_id"]
                app.open_survey_window_in_inspector()
                root.update()
                self.assertEqual(app.tabs.select(), str(app.spatial_tab))
                self.assertEqual(app.spatial_tab.windows[app.spatial_tab.selected_idx]["window_id"], target_wid)

                # Unreviewed second run (no review.json) must appear when Approved only is unchecked.
                _build_synthetic_run(runs_dir)  # creates run_002 without review.json
                app.survey_approved_only.set(False)
                app.refresh_survey_tab()
                app.target_tree.selection_set("cls:pothole")
                app._on_target_class_select()
                run_names_seen = {w["run_name"] for w in app._survey_windows}
                self.assertEqual(run_names_seen, {"run_001", "run_002"})
                app.survey_approved_only.set(True)
                app.refresh_survey_tab()

                # Excluding the run omits it from drill-down & export; re-including restores it.
                app.tabs.select(3)
                root.update()
                app.exclude_all_runs()
                self.assertEqual(app.included_run_names(), set())
                self.assertEqual(len(app._survey_windows), 0)
                app.include_all_runs()
                self.assertEqual(app.included_run_names(), {"run_001", "run_002"})
                self.assertEqual(len(app._survey_windows), 1)

                app.tabs.select(4)
                root.update()
                app.export_name_var.set("gui_export")
                app.run_export()
                self.assertTrue((prep_dir / "gui_export" / "spatial_windows.npz").is_file())
                self.assertTrue((prep_dir / "gui_export" / "timed_windows.npz").is_file())
                self.assertTrue((runs_dir / "run_001" / "review.json").is_file())
            finally:
                app.map_view.close()
                for cb in root.tk.call("after", "info"):
                    root.after_cancel(cb)
                import gc
                del app
                gc.collect()
                root.destroy()


if __name__ == "__main__":
    unittest.main()
