"""TrackSense Dataset Curator GUI: visualize runs, review/adjust Spatial (Model B)
and Timed (Model A) windows, inspect GPS locations, and export deduplicated 64x13 datasets."""
from __future__ import annotations

import argparse
from collections import OrderedDict
from pathlib import Path
import tkinter as tk
from tkinter import messagebox, ttk

import matplotlib
matplotlib.use("TkAgg")
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure
import numpy as np

from map_view import CLASS_COLORS, TrackMapView
from pipeline import (
    CLASSES,
    DEFAULT_PREPARED_DIR,
    DEFAULT_RUNS_DIR,
    MAX_SPEED_KMH,
    MIN_SPEED_KMH,
    SPEED_BANDS,
    SPATIAL_WINDOW_M,
    TIMED_WINDOW_S,
    RunData,
    bounds_for_center,
    discover_runs,
    export_dataset,
    extract_tensor_64x13,
    generate_candidate_windows,
    list_survey_windows,
    load_excluded_runs,
    load_review,
    load_run,
    make_window_record,
    quota_matrix,
    run_summary_entry,
    save_excluded_runs,
    save_review,
    snap_to_impact_peak,
)

CLASS_BUTTONS = (
    ("[1] Pothole", "pothole"),
    ("[2] Speed Bump", "speed_bump"),
    ("[3] Normal", "normal"),
    ("[4] Bad Road", "bad_road"),
)

TEXT_INPUT_CLASSES = ("Entry", "TEntry", "Text", "TCombobox")


class WindowDomainTab(ttk.Frame):
    """Reusable tab for reviewing either Spatial (3.2 m) or Timed (0.64 s) candidate windows."""

    def __init__(self, parent, domain: str, app: CuratorGUI):
        super().__init__(parent, padding=6)
        self.domain = domain
        self.app = app
        self.windows: list[dict] = []
        self.filtered_indices: list[int] = []
        self.selected_idx: int | None = None
        self.last_click_us: int | None = None

        self.filter_var = tk.StringVar(value="All")
        self.hazard_filter_var = tk.StringVar(value="All classes")
        self.view_mode = tk.StringVar(value="context")
        self.use_filtered = tk.BooleanVar(value=True)
        self.show_gyro = tk.BooleanVar(value=False)
        self.class_var = tk.StringVar(value="pothole")
        self.condition_var = tk.StringVar(value="")
        self.info_var = tk.StringVar(value="Load a run to inspect candidate windows.")

        self.columnconfigure(0, weight=3)
        self.columnconfigure(1, weight=2)
        self.rowconfigure(0, weight=1)

        # Left pane: Matplotlib plots (Overview + Zoomed IMU + Speed).
        plot_frame = ttk.Frame(self)
        plot_frame.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        plot_frame.columnconfigure(0, weight=1)
        plot_frame.rowconfigure(1, weight=1)

        plot_bar = ttk.Frame(plot_frame)
        plot_bar.grid(row=0, column=0, sticky="ew", pady=(0, 4))
        ttk.Label(plot_bar, text="View:").pack(side="left", padx=(0, 4))
        for text, val in (("Context (±3 s)", "context"),
                          ("64×13 Extracted Preview", "extracted")):
            ttk.Radiobutton(
                plot_bar, text=text, value=val, variable=self.view_mode,
                command=self.redraw_plots,
            ).pack(side="left", padx=(0, 10))
        ttk.Checkbutton(
            plot_bar, text="Filtered (0.5–15 Hz)", variable=self.use_filtered, command=self.redraw_plots
        ).pack(side="left", padx=(4, 10))
        ttk.Checkbutton(
            plot_bar, text="Show Gyro", variable=self.show_gyro, command=self.redraw_plots
        ).pack(side="right")

        self.figure = Figure(figsize=(7.2, 5.6), dpi=96, facecolor="#f3f5f8")
        gs = self.figure.add_gridspec(3, 1, height_ratios=[1.1, 2.3, 1.0], hspace=0.38)
        self.ax_overview = self.figure.add_subplot(gs[0])
        self.ax_detail = self.figure.add_subplot(gs[1])
        self.ax_speed = self.figure.add_subplot(gs[2])
        self.figure.subplots_adjust(left=0.09, right=0.96, top=0.95, bottom=0.09)

        self.canvas = FigureCanvasTkAgg(self.figure, master=plot_frame)
        self.canvas.get_tk_widget().grid(row=1, column=0, sticky="nsew")
        self.canvas.mpl_connect("button_press_event", self._on_plot_click)

        # Right pane: Queue + adjustment controls.
        right = ttk.Frame(self)
        right.grid(row=0, column=1, sticky="nsew")
        right.columnconfigure(0, weight=1)
        right.rowconfigure(1, weight=1)

        filter_row = ttk.Frame(right)
        filter_row.grid(row=0, column=0, sticky="ew", pady=(0, 4))
        ttk.Label(filter_row, text="Status:").pack(side="left", padx=(0, 3))
        self.filter_combo = ttk.Combobox(
            filter_row, textvariable=self.filter_var, width=12, state="readonly",
            values=("All", "Pending", "Approved", "Rejected", "Point events"),
        )
        self.filter_combo.pack(side="left", padx=(0, 6))
        self.filter_combo.bind("<<ComboboxSelected>>", lambda _: self._on_filter_change())
        ttk.Label(filter_row, text="Hazard:").pack(side="left", padx=(0, 3))
        self.hazard_combo = ttk.Combobox(
            filter_row, textvariable=self.hazard_filter_var, width=12, state="readonly",
            values=("All classes", "pothole", "speed_bump", "bad_road", "normal"),
        )
        self.hazard_combo.pack(side="left", padx=(0, 6))
        self.hazard_combo.bind("<<ComboboxSelected>>", lambda _: self._on_filter_change())
        self.count_label = ttk.Label(filter_row, text="0 windows", style="Muted.TLabel")
        self.count_label.pack(side="right")

        tree_frame = ttk.Frame(right)
        tree_frame.grid(row=1, column=0, sticky="nsew")
        tree_frame.columnconfigure(0, weight=1)
        tree_frame.rowconfigure(0, weight=1)
        cols = ("id", "class", "status", "speed", "band", "cond", "flags")
        self.tree = ttk.Treeview(tree_frame, columns=cols, show="headings", selectmode="browse")
        for col, heading, width in (
            ("id", "Window ID", 104),
            ("class", "Class", 78),
            ("status", "Status", 64),
            ("speed", "km/h", 48),
            ("band", "Band", 52),
            ("cond", "Cond ID", 70),
            ("flags", "Flags", 95),
        ):
            self.tree.heading(col, text=heading)
            self.tree.column(col, width=width, anchor="w")
        ybar = ttk.Scrollbar(tree_frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=ybar.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        ybar.grid(row=0, column=1, sticky="ns")
        self.tree.bind("<<TreeviewSelect>>", self._on_tree_select)

        # Selected window inspector & controls.
        ctrl = ttk.LabelFrame(right, text="Window Review, Class & Adjustment", padding=6)
        ctrl.grid(row=2, column=0, sticky="ew", pady=(6, 0))
        ctrl.columnconfigure(1, weight=1)

        ttk.Label(ctrl, textvariable=self.info_var, wraplength=440, style="Muted.TLabel").grid(
            row=0, column=0, columnspan=4, sticky="w", pady=(0, 5)
        )

        # One-click class / road-condition buttons (matching Recorder [1]-[4] shortcuts)
        cls_row = ttk.Frame(ctrl)
        cls_row.grid(row=1, column=0, columnspan=4, sticky="ew", pady=(0, 5))
        self.class_buttons: dict[str, ttk.Button] = {}
        for i, (btn_text, cls_val) in enumerate(CLASS_BUTTONS):
            cls_row.columnconfigure(i, weight=1)
            btn = ttk.Button(
                cls_row, text=btn_text,
                command=lambda v=cls_val: self.set_class(v),
            )
            btn.grid(row=0, column=i, sticky="ew", padx=(0 if i == 0 else 3, 0))
            self.class_buttons[cls_val] = btn

        cond_row = ttk.Frame(ctrl)
        cond_row.grid(row=2, column=0, columnspan=4, sticky="ew", pady=(0, 4))
        ttk.Label(cond_row, text="Condition ID (optional):").pack(side="left", padx=(0, 6))
        self.cond_entry = ttk.Entry(cond_row, textvariable=self.condition_var, width=18)
        self.cond_entry.pack(side="left", padx=(0, 6))
        self.cond_entry.bind("<FocusOut>", lambda _: self.update_selected_meta())
        self.cond_entry.bind("<Return>", lambda _: (self.update_selected_meta(), self.app.root.focus_set()))
        ttk.Button(cond_row, text="Apply ID", command=self.update_selected_meta).pack(side="left")

        # Nudge row
        nudge_row = ttk.Frame(ctrl)
        nudge_row.grid(row=3, column=0, columnspan=4, sticky="ew", pady=(2, 4))
        small = 0.2 if domain == "spatial" else 0.05
        big = 0.5 if domain == "spatial" else 0.15
        unit = "m" if domain == "spatial" else "s"
        ttk.Button(nudge_row, text=f"◀◀ -{big}{unit}", command=lambda: self.nudge(-big)).pack(side="left", padx=(0, 3))
        ttk.Button(nudge_row, text=f"◀ -{small}{unit}", command=lambda: self.nudge(-small)).pack(side="left", padx=(0, 3))
        ttk.Button(nudge_row, text="Snap to Peak", command=self.snap_selected).pack(side="left", padx=(0, 3))
        ttk.Button(nudge_row, text=f"+{small}{unit} ▶", command=lambda: self.nudge(small)).pack(side="left", padx=(0, 3))
        ttk.Button(nudge_row, text=f"+{big}{unit} ▶▶", command=lambda: self.nudge(big)).pack(side="left")

        # Approve / Reject / Map row
        action_row = ttk.Frame(ctrl)
        action_row.grid(row=4, column=0, columnspan=4, sticky="ew", pady=(2, 4))
        self.approve_btn = ttk.Button(
            action_row, text="[A] Approve & Next", style="Action.TButton",
            command=lambda: self.set_status("approved", advance=True),
        )
        self.approve_btn.pack(side="left", padx=(0, 6))
        self.reject_btn = ttk.Button(
            action_row, text="[R] Reject & Next",
            command=lambda: self.set_status("rejected", advance=True),
        )
        self.reject_btn.pack(side="left", padx=(0, 6))
        ttk.Button(action_row, text="View on Map", command=self.view_on_map).pack(side="right")

        # Batch / Sync / Manual add row
        batch_row = ttk.Frame(ctrl)
        batch_row.grid(row=5, column=0, columnspan=4, sticky="ew", pady=(2, 0))
        ttk.Button(batch_row, text="Approve Clean Sections", command=self.approve_clean_sections).pack(side="left", padx=(0, 4))
        other_name = "Timed" if domain == "spatial" else "Spatial"
        ttk.Button(batch_row, text=f"Sync Points → {other_name}", command=self.sync_points_to_other).pack(side="left", padx=(0, 4))
        ttk.Button(batch_row, text="+ Add at Click", command=self.add_window_at_click).pack(side="right")

    def set_windows(self, windows: list[dict]):
        self.windows = windows
        self.selected_idx = 0 if windows else None
        self.refresh_tree()
        if self.selected_idx is not None:
            self.select_window(self.selected_idx)
        else:
            self.redraw_plots()

    def refresh_tree(self):
        selected_wid = (
            self.windows[self.selected_idx]["window_id"]
            if self.selected_idx is not None and self.selected_idx < len(self.windows)
            else None
        )
        flt = self.filter_var.get()
        hflt = self.hazard_filter_var.get()
        self.filtered_indices = []
        for idx, w in enumerate(self.windows):
            if flt == "Pending" and w["status"] != "pending":
                continue
            if flt == "Approved" and w["status"] != "approved":
                continue
            if flt == "Rejected" and w["status"] != "rejected":
                continue
            if flt == "Point events" and w.get("source_kind") != "point":
                continue
            if hflt != "All classes" and w.get("label") != hflt:
                continue
            self.filtered_indices.append(idx)

        self.tree.delete(*self.tree.get_children())
        reselect_iid = None
        for idx in self.filtered_indices:
            w = self.windows[idx]
            spd = f"{w['mean_speed_kmh']:.1f}" if w.get("mean_speed_kmh") is not None else "—"
            flags = ",".join(w.get("flags") or ())
            iid = str(idx)
            self.tree.insert(
                "", "end", iid=iid,
                values=(w["window_id"], w["label"], w["status"], spd, w.get("speed_band", ""),
                        w.get("condition_id", ""), flags),
            )
            if w["window_id"] == selected_wid:
                reselect_iid = iid

        n_app = sum(1 for w in self.windows if w["status"] == "approved")
        n_rej = sum(1 for w in self.windows if w["status"] == "rejected")
        n_pen = len(self.windows) - n_app - n_rej
        self.count_label.set if hasattr(self.count_label, "set") else self.count_label.configure(
            text=f"{len(self.filtered_indices)}/{len(self.windows)} shown · ✓{n_app} ✗{n_rej} ?{n_pen}"
        )
        if reselect_iid is not None:
            self.tree.selection_set(reselect_iid)
            self.tree.see(reselect_iid)
        elif self.filtered_indices:
            first_iid = str(self.filtered_indices[0])
            self.tree.selection_set(first_iid)
            self.selected_idx = self.filtered_indices[0]
        else:
            self.selected_idx = None

    def _on_filter_change(self):
        self.refresh_tree()
        if self.selected_idx is not None:
            self.select_window(self.selected_idx)
        else:
            self.info_var.set("No candidate windows match the current filter.")
            self.redraw_plots()

    def select_window(self, idx: int | None):
        if idx is None or not (0 <= idx < len(self.windows)):
            self.selected_idx = None
            self.redraw_plots()
            return
        self.selected_idx = idx
        w = self.windows[idx]
        self.class_var.set(w["label"])
        for cls_val, btn in self.class_buttons.items():
            btn.configure(style="Action.TButton" if cls_val == w["label"] else "TButton")
        self.condition_var.set(w.get("condition_id", ""))
        spd = f"{w['mean_speed_kmh']:.1f} km/h ({w['speed_band']})" if w.get("mean_speed_kmh") is not None else "no GPS speed"
        span = f"{w['end_m'] - w['start_m']:.2f} m · {w['end_s'] - w['start_s']:.2f} s"
        tap_note = ""
        if w.get("marker_us") is not None:
            delta_s = (w["center_us"] - w["marker_us"]) / 1e6
            tap_note = f" · tap offset {delta_s:+.2f} s"
        self.info_var.set(
            f"{w['window_id']} · {w['label']} · {spd} · {span} · peak |az| {w.get('peak_az_g', 0):.2f} g{tap_note}"
        )
        iid = str(idx)
        if self.tree.exists(iid):
            self.tree.selection_set(iid)
            self.tree.see(iid)
        self.app.on_window_selected(w)
        self.redraw_plots()

    def _on_tree_select(self, _event=None):
        sel = self.tree.selection()
        if not sel:
            return
        idx = int(sel[0])
        if idx != self.selected_idx:
            self.select_window(idx)

    def _on_plot_click(self, event):
        run = self.app.run
        if run is None or len(run.t_us) == 0 or event.xdata is None:
            return
        if event.inaxes == self.ax_overview:
            click_us = int(run.t_us[0]) + int(round(event.xdata * 1e6))
            self.last_click_us = click_us
            if self.windows:
                nearest = min(range(len(self.windows)), key=lambda i: abs(self.windows[i]["center_us"] - click_us))
                self.select_window(nearest)
        elif event.inaxes in (self.ax_detail, self.ax_speed) and self.view_mode.get() != "extracted":
            click_us = int(run.t_us[0]) + int(round(event.xdata * 1e6))
            self.last_click_us = click_us

    def set_class(self, new_cls: str):
        if new_cls not in CLASSES:
            return
        self.class_var.set(new_cls)
        self.update_selected_meta()

    def select_window_by_id(self, window_id: str) -> bool:
        for i, w in enumerate(self.windows):
            if w.get("window_id") == window_id:
                if i not in self.filtered_indices:
                    self.filter_var.set("All")
                    self.hazard_filter_var.set("All classes")
                    self.refresh_tree()
                self.select_window(i)
                return True
        return False

    def update_selected_meta(self):
        if self.selected_idx is None or self.selected_idx >= len(self.windows):
            return
        w = self.windows[self.selected_idx]
        changed = False
        new_cls = self.class_var.get()
        if new_cls in CLASSES and w["label"] != new_cls:
            w["label"] = new_cls
            changed = True
        new_cond = self.condition_var.get().strip()
        if w.get("condition_id", "") != new_cond:
            w["condition_id"] = new_cond
            changed = True
        if changed:
            self.app.mark_dirty()
            self.refresh_tree()
            if self.selected_idx is not None:
                self.select_window(self.selected_idx)
            else:
                self.info_var.set("No candidate windows match the current filter.")
                self.redraw_plots()

    def set_status(self, status: str, *, advance: bool = False):
        if self.selected_idx is None or self.selected_idx >= len(self.windows):
            return
        self.update_selected_meta()
        if self.selected_idx is None or self.selected_idx >= len(self.windows):
            return
        cur_idx = self.selected_idx
        self.windows[cur_idx]["status"] = status
        self.app.mark_dirty()
        next_idx = cur_idx
        if advance and self.filtered_indices:
            try:
                pos = self.filtered_indices.index(cur_idx)
                if pos + 1 < len(self.filtered_indices):
                    next_idx = self.filtered_indices[pos + 1]
            except ValueError:
                pass
        self.refresh_tree()
        if next_idx in self.filtered_indices:
            self.select_window(next_idx)
        elif self.filtered_indices:
            self.select_window(self.filtered_indices[0])
        else:
            self.selected_idx = None
            self.info_var.set("No candidate windows match the current filter.")
            self.redraw_plots()

    def _recenter_selected(self, new_center_us: int):
        run = self.app.run
        if run is None or self.selected_idx is None:
            return
        w = self.windows[self.selected_idx]
        bounds = bounds_for_center(run, self.domain, new_center_us)
        if bounds is None:
            return
        updated = make_window_record(
            run, self.domain, w["label"], bounds[0], bounds[1],
            source_kind=w.get("source_kind", "manual"),
            source_key=w.get("source_key", ""),
            encounter_id=w.get("encounter_id", ""),
            condition_id=w.get("condition_id", ""),
            marker_us=w.get("marker_us"),
            route_group=self.app.route_group_var.get().strip(),
            status=w["status"],
        )
        self.windows[self.selected_idx] = updated
        self.app.mark_dirty()
        self.refresh_tree()
        self.select_window(self.selected_idx)

    def nudge(self, delta: float):
        run = self.app.run
        if run is None or self.selected_idx is None:
            return
        w = self.windows[self.selected_idx]
        if self.domain == "timed":
            new_center = int(w["center_us"] + round(delta * 1e6))
        else:
            c_idx = run.time_to_index(w["center_us"])
            target_m = max(0.0, min(run.total_distance_m, float(run.distance_m[c_idx]) + delta))
            new_center = int(run.t_us[run.distance_to_index(target_m)])
        self._recenter_selected(new_center)

    def snap_selected(self):
        run = self.app.run
        if run is None or self.selected_idx is None:
            return
        w = self.windows[self.selected_idx]
        anchor = w.get("marker_us") if w.get("marker_us") is not None else w["center_us"]
        snapped = snap_to_impact_peak(run, anchor)
        self._recenter_selected(snapped)

    def approve_clean_sections(self):
        count = 0
        for w in self.windows:
            if w.get("source_kind") != "section" or w["status"] != "pending":
                continue
            flags = set(w.get("flags") or ())
            if "imu_dropout" in flags or "speed_out_of_range" in flags or "no_gps" in flags:
                continue
            w["status"] = "approved"
            count += 1
        if count:
            self.app.mark_dirty()
            self.refresh_tree()
            if self.selected_idx is not None:
                self.select_window(self.selected_idx)
        self.app.status_var.set(f"Approved {count} clean section windows in {self.domain} tab.")

    def sync_points_to_other(self):
        self.app.sync_point_windows(source_domain=self.domain)

    def add_window_at_click(self):
        run = self.app.run
        if run is None or len(run.t_us) < 2:
            return
        center_us = self.last_click_us
        if center_us is None and self.selected_idx is not None:
            center_us = self.windows[self.selected_idx]["center_us"]
        if center_us is None:
            center_us = int(run.t_us[len(run.t_us) // 2])
        bounds = bounds_for_center(run, self.domain, center_us)
        if bounds is None:
            messagebox.showwarning("Cannot add window", "Not enough run length/distance at that position.", parent=self.app.root)
            return
        label = self.class_var.get() if self.class_var.get() in CLASSES else "pothole"
        rec = make_window_record(
            run, self.domain, label, bounds[0], bounds[1],
            source_kind="manual",
            source_key=f"manual:{center_us}",
            encounter_id=f"manual-{run.run_id[:8]}-{center_us}",
            condition_id=self.condition_var.get().strip(),
            marker_us=center_us,
            route_group=self.app.route_group_var.get().strip(),
            status="pending",
        )
        if any(w["window_id"] == rec["window_id"] for w in self.windows):
            self.app.status_var.set(f"Window {rec['window_id']} already exists.")
            return
        self.windows.append(rec)
        self.windows.sort(key=lambda w: w["start_us"])
        new_idx = next(i for i, w in enumerate(self.windows) if w["window_id"] == rec["window_id"])
        self.app.mark_dirty()
        self.refresh_tree()
        self.select_window(new_idx)

    def view_on_map(self):
        if self.selected_idx is not None and self.selected_idx < len(self.windows):
            self.app.on_window_selected(self.windows[self.selected_idx], recenter=True)
            self.app.tabs.select(2)

    def redraw_plots(self):
        run = self.app.run
        for ax in (self.ax_overview, self.ax_detail, self.ax_speed):
            ax.clear()
        if run is None or len(run.t_us) == 0:
            self.ax_detail.text(0.5, 0.5, "Select a run above to visualize.", ha="center", va="center", color="#536174")
            self.canvas.draw_idle()
            return

        # 1. Overview plot (decimated to ~1200 pts for smooth interactive rendering).
        step = max(1, len(run.t_s) // 1200)
        t_ov = run.t_s[::step]
        self.ax_overview.plot(t_ov, run.filt_imu[::step, 2], color="#2368c4", lw=0.8, alpha=0.85, label="Left az")
        self.ax_overview.plot(t_ov, run.filt_imu[::step, 8], color="#cb7621", lw=0.8, alpha=0.75, label="Right az")
        for w in self.windows:
            color = CLASS_COLORS.get(w["label"], "#536174")
            alpha = 0.25 if w["status"] == "approved" else (0.08 if w["status"] == "rejected" else 0.16)
            self.ax_overview.axvspan(w["start_s"], w["end_s"], color=color, alpha=alpha, lw=0)
        self.ax_overview.set_ylabel("az (g)", fontsize=8)
        self.ax_overview.set_title(
            f"Run overview ({self.domain.title()} · click to jump)", fontsize=9, fontweight="bold", loc="left"
        )
        self.ax_overview.tick_params(labelsize=8)
        self.ax_overview.grid(True, alpha=0.25)

        if self.selected_idx is None or self.selected_idx >= len(self.windows):
            self.ax_detail.text(0.5, 0.5, "No candidate windows match the current filter.", ha="center", va="center", color="#536174")
            self.canvas.draw_idle()
            return

        w = self.windows[self.selected_idx]
        self.ax_overview.axvspan(w["start_s"], w["end_s"], color="#185cbd", alpha=0.45)

        mode = self.view_mode.get()
        is_filtered = self.use_filtered.get()
        filt_tag = "filtered 0.5–15 Hz" if is_filtered else "raw"
        if mode == "extracted":
            tensor = extract_tensor_64x13(run, w, use_filtered=is_filtered)
            x_axis = (np.arange(64) * 0.05 if self.domain == "spatial"
                      else np.linspace(0.0, TIMED_WINDOW_S, 64, endpoint=False))
            x_label = "Distance in window (m)" if self.domain == "spatial" else "Time in window (s)"
            if self.show_gyro.get():
                self.ax_detail.plot(x_axis, tensor[:, 3], color="#2368c4", lw=1.2, label="L gx")
                self.ax_detail.plot(x_axis, tensor[:, 4], color="#228466", lw=1.2, label="L gy")
                self.ax_detail.plot(x_axis, tensor[:, 9], color="#cb7621", lw=1.2, ls="--", label="R gx")
                self.ax_detail.plot(x_axis, tensor[:, 10], color="#8f3985", lw=1.2, ls="--", label="R gy")
                self.ax_detail.set_ylabel("Gyro (°/s)", fontsize=8)
            else:
                self.ax_detail.plot(x_axis, tensor[:, 2], color="#2368c4", lw=1.4, label="Left az")
                self.ax_detail.plot(x_axis, tensor[:, 8], color="#cb7621", lw=1.4, label="Right az")
                self.ax_detail.plot(x_axis, tensor[:, 0], color="#228466", lw=0.8, alpha=0.6, label="Left ax")
                self.ax_detail.plot(x_axis, tensor[:, 6], color="#8f3985", lw=0.8, alpha=0.6, label="Right ax")
                self.ax_detail.set_ylabel("Accel (g)", fontsize=8)
            self.ax_detail.set_title(
                f"64×13 Model {'B (Spatial 3.2 m)' if self.domain == 'spatial' else 'A (Timed 0.64 s)'} ({filt_tag}) · {w['window_id']} [{w['label']}]",
                fontsize=9, fontweight="bold", loc="left",
            )
            self.ax_detail.legend(loc="upper right", fontsize=7, ncol=4)
            self.ax_detail.grid(True, alpha=0.3)
            self.ax_detail.tick_params(labelsize=8)

            self.ax_speed.plot(x_axis, tensor[:, 12], color="#185cbd", lw=1.5, label="Speed ch[12] (km/h)")
            self.ax_speed.axhspan(MIN_SPEED_KMH, MAX_SPEED_KMH, color="#2a9d8f", alpha=0.10)
            self.ax_speed.axhline(MIN_SPEED_KMH, color="#2a9d8f", ls=":", lw=0.9)
            self.ax_speed.axhline(MAX_SPEED_KMH, color="#2a9d8f", ls=":", lw=0.9)
            self.ax_speed.set_xlabel(x_label, fontsize=8)
            self.ax_speed.set_ylabel("km/h", fontsize=8)
            self.ax_speed.tick_params(labelsize=8)
            self.ax_speed.grid(True, alpha=0.3)
            self.canvas.draw_idle()
            return

        # Context view: +-3.0 s around window center.
        ctx_us = 3_000_000
        lo = run.time_to_index(w["center_us"] - ctx_us)
        hi = run.time_to_index(w["center_us"] + ctx_us)
        t_ctx = run.t_s[lo:hi + 1]
        imu_src = run.filt_imu if is_filtered else run.raw_imu

        if self.show_gyro.get():
            self.ax_detail.plot(t_ctx, imu_src[lo:hi + 1, 3], color="#2368c4", lw=1.1, label="L gx")
            self.ax_detail.plot(t_ctx, imu_src[lo:hi + 1, 4], color="#228466", lw=1.1, label="L gy")
            self.ax_detail.plot(t_ctx, imu_src[lo:hi + 1, 9], color="#cb7621", lw=1.1, ls="--", label="R gx")
            self.ax_detail.plot(t_ctx, imu_src[lo:hi + 1, 10], color="#8f3985", lw=1.1, ls="--", label="R gy")
            self.ax_detail.set_ylabel("Gyro (°/s)", fontsize=8)
        else:
            self.ax_detail.plot(t_ctx, imu_src[lo:hi + 1, 2], color="#2368c4", lw=1.2, label="Left az")
            self.ax_detail.plot(t_ctx, imu_src[lo:hi + 1, 8], color="#cb7621", lw=1.2, label="Right az")
            self.ax_detail.set_ylabel("Accel (g)", fontsize=8)

        win_color = CLASS_COLORS.get(w["label"], "#185cbd")
        self.ax_detail.axvspan(w["start_s"], w["end_s"], color=win_color, alpha=0.22, label=f"Window ({self.domain})")
        self.ax_detail.axvline(w["start_s"], color=win_color, lw=1.2)
        self.ax_detail.axvline(w["end_s"], color=win_color, lw=1.2)
        if w.get("marker_us") is not None:
            tap_s = (w["marker_us"] - int(run.t_us[0])) / 1e6
            self.ax_detail.axvline(tap_s, color="#19283b", ls="--", lw=1.1, label="Original tap")
        self.ax_detail.set_title(
            f"Window inspector ({filt_tag}) · {w['window_id']} · {w['label']} [{w['status']}]",
            fontsize=9, fontweight="bold", loc="left",
        )
        self.ax_detail.legend(loc="upper right", fontsize=7, ncol=4)
        self.ax_detail.tick_params(labelsize=8)
        self.ax_detail.grid(True, alpha=0.3)

        # Speed context plot
        self.ax_speed.plot(t_ctx, run.speed_kmh[lo:hi + 1], color="#185cbd", lw=1.3, label="GPS Speed")
        self.ax_speed.axvspan(w["start_s"], w["end_s"], color=win_color, alpha=0.22)
        self.ax_speed.axhspan(MIN_SPEED_KMH, MAX_SPEED_KMH, color="#2a9d8f", alpha=0.10)
        self.ax_speed.axhline(MIN_SPEED_KMH, color="#2a9d8f", ls=":", lw=0.9)
        self.ax_speed.axhline(MAX_SPEED_KMH, color="#2a9d8f", ls=":", lw=0.9)
        self.ax_speed.set_ylabel("km/h", fontsize=8)
        self.ax_speed.set_xlabel("Run time (s)", fontsize=8)
        self.ax_speed.tick_params(labelsize=8)
        self.ax_speed.grid(True, alpha=0.3)
        self.canvas.draw_idle()


class CuratorGUI:
    """Main TrackSense Dataset Visualization, Windowing & Export Studio."""

    def __init__(self, root: tk.Tk, runs_dir: Path = DEFAULT_RUNS_DIR,
                 prepared_dir: Path = DEFAULT_PREPARED_DIR):
        self.root = root
        self.runs_dir = Path(runs_dir).resolve()
        self.prepared_dir = Path(prepared_dir).resolve()
        self.run_dirs: list[Path] = []
        self.excluded_runs: set[str] = load_excluded_runs(self.runs_dir)
        self._run_cache: OrderedDict[str, RunData] = OrderedDict()
        self._auto_review_cache: dict[str, dict] = {}
        self.run: RunData | None = None
        self.dirty = False

        root.title("TrackSense · Dataset Curator & Windowing Studio")
        root.geometry(f"1280x{min(880, max(720, root.winfo_screenheight() - 80))}")
        root.minsize(1020, 700)
        root.protocol("WM_DELETE_WINDOW", self.close)

        style = ttk.Style(root)
        style.theme_use("clam")
        style.configure("TFrame", background="#f3f5f8")
        style.configure("TLabel", background="#f3f5f8", foreground="#19283b", font=("Segoe UI", 10))
        style.configure("Title.TLabel", font=("Segoe UI", 17, "bold"))
        style.configure("Muted.TLabel", foreground="#536174")
        style.configure("TButton", padding=(8, 4), font=("Segoe UI", 9))
        style.configure("Action.TButton", background="#185cbd", foreground="white", font=("Segoe UI", 9, "bold"))
        style.map("Action.TButton", background=[("disabled", "#d7dce4"), ("active", "#124b9d")])
        style.configure("TLabelframe", background="#f3f5f8")
        style.configure("TLabelframe.Label", background="#f3f5f8", font=("Segoe UI", 9, "bold"))
        style.configure("TCheckbutton", background="#f3f5f8", font=("Segoe UI", 9))
        style.configure("TRadiobutton", background="#f3f5f8", font=("Segoe UI", 9))

        self.selected_run_var = tk.StringVar()
        self.route_group_var = tk.StringVar()
        self.run_summary_var = tk.StringVar(value="No run loaded")
        self.status_var = tk.StringVar(value=f"Runs root: {self.runs_dir}")
        self.export_name_var = tk.StringVar(value="dataset_v1")
        self.include_oor_speed = tk.BooleanVar(value=False)
        self.include_dropout = tk.BooleanVar(value=False)
        self.survey_domain_var = tk.StringVar(value="spatial")
        self.survey_approved_only = tk.BooleanVar(value=True)
        self.survey_class_filter = "all"
        self.survey_band_var = tk.StringVar(value="All bands")
        self.survey_preview_filtered = tk.BooleanVar(value=True)
        self.survey_selected_count_var = tk.StringVar(value="0 runs included")
        self.survey_drill_label_var = tk.StringVar(value="Click any class row above to inspect individual windows")
        self._survey_windows: list[dict] = []

        outer = ttk.Frame(root, padding=(12, 8))
        outer.pack(fill="both", expand=True)
        outer.columnconfigure(0, weight=1)
        outer.rowconfigure(2, weight=1)

        # Header
        header = ttk.Frame(outer)
        header.grid(row=0, column=0, sticky="ew")
        ttk.Label(header, text="TrackSense", style="Title.TLabel").pack(side="left")
        ttk.Label(header, text="  Dataset Curator · Spatial (Model B) & Timed (Model A) 64×13", style="Muted.TLabel").pack(side="left")
        ttk.Label(header, textvariable=self.run_summary_var, style="Muted.TLabel").pack(side="right")

        # Run toolbar
        toolbar = ttk.Frame(outer)
        toolbar.grid(row=1, column=0, sticky="ew", pady=(6, 6))
        ttk.Label(toolbar, text="Run").pack(side="left", padx=(0, 4))
        self.run_combo = ttk.Combobox(toolbar, textvariable=self.selected_run_var, width=18, state="readonly")
        self.run_combo.pack(side="left", padx=(0, 6))
        self.run_combo.bind("<<ComboboxSelected>>", lambda _: self.load_selected_run())
        ttk.Button(toolbar, text="Refresh Runs", command=self.refresh_runs).pack(side="left", padx=(0, 6))
        ttk.Button(toolbar, text="Auto-Regenerate Windows", command=self.regenerate_windows).pack(side="left", padx=(0, 6))
        ttk.Label(toolbar, text="Route Group").pack(side="left", padx=(8, 4))
        self.route_entry = ttk.Entry(toolbar, textvariable=self.route_group_var, width=16)
        self.route_entry.pack(side="left", padx=(0, 8))
        self.save_button = ttk.Button(toolbar, text="Save Review (Ctrl+S)", style="Action.TButton", command=self.save_current_review)
        self.save_button.pack(side="right")

        # 5-Tab Notebook
        self.tabs = ttk.Notebook(outer)
        self.tabs.grid(row=2, column=0, sticky="nsew")

        self.spatial_tab = WindowDomainTab(self.tabs, "spatial", self)
        self.timed_tab = WindowDomainTab(self.tabs, "timed", self)
        self.location_tab = ttk.Frame(self.tabs, padding=8)
        self.survey_tab = ttk.Frame(self.tabs, padding=8)
        self.export_tab = ttk.Frame(self.tabs, padding=10)

        self.tabs.add(self.spatial_tab, text="Spatial Windows (Model B · 3.2 m)")
        self.tabs.add(self.timed_tab, text="Timed Windows (Model A · 0.64 s)")
        self.tabs.add(self.location_tab, text="Location (GPS Map)")
        self.tabs.add(self.survey_tab, text="Survey & Conditions")
        self.tabs.add(self.export_tab, text="Dataset & Export")

        self.map_view = TrackMapView(self.location_tab)
        self.map_view.pack(fill="both", expand=True)

        self._build_survey_tab()
        self._build_export_tab()

        # Footer status bar
        ttk.Label(outer, textvariable=self.status_var, style="Muted.TLabel").grid(row=3, column=0, sticky="w", pady=(6, 0))

        self.tabs.bind("<<NotebookTabChanged>>", lambda _: self._on_tab_change())
        root.bind("<KeyPress>", self._on_keypress)
        root.bind("<Control-s>", lambda _: (self.save_current_review(), "break")[1])

        self.refresh_runs(load_first=True)

    def _build_survey_tab(self):
        tab = self.survey_tab
        tab.columnconfigure(0, weight=2)
        tab.columnconfigure(1, weight=3)
        tab.rowconfigure(0, weight=1)

        # Left pane: Runs grouped by survey day with include/exclude checkboxes.
        left = ttk.LabelFrame(tab, text="Survey Runs by Day (checked runs included in targets & export)", padding=6)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        left.columnconfigure(0, weight=1)
        left.rowconfigure(1, weight=1)

        lbar = ttk.Frame(left)
        lbar.grid(row=0, column=0, sticky="ew", pady=(0, 4))
        ttk.Button(lbar, text="Toggle Include", command=self.toggle_selected_survey_item).pack(side="left", padx=(0, 4))
        ttk.Button(lbar, text="Include All", command=self.include_all_runs).pack(side="left", padx=(0, 4))
        ttk.Button(lbar, text="Exclude All", command=self.exclude_all_runs).pack(side="left", padx=(0, 4))
        ttk.Button(lbar, text="Open Run", command=self.open_selected_survey_run).pack(side="right")

        rtree_frame = ttk.Frame(left)
        rtree_frame.grid(row=1, column=0, sticky="nsew")
        rtree_frame.columnconfigure(0, weight=1)
        rtree_frame.rowconfigure(0, weight=1)
        self.survey_runs_tree = ttk.Treeview(
            rtree_frame, columns=("inc", "name", "dur", "approved"), show="tree headings", selectmode="browse"
        )
        self.survey_runs_tree.heading("#0", text="Day / Run")
        self.survey_runs_tree.column("#0", width=130, anchor="w")
        for col, title, w in (("inc", "Use", 40), ("name", "Run Name", 110), ("dur", "Dur", 58), ("approved", "SP / TM", 72)):
            self.survey_runs_tree.heading(col, text=title)
            self.survey_runs_tree.column(col, width=w, anchor="center" if col != "name" else "w")
        rscroll = ttk.Scrollbar(rtree_frame, orient="vertical", command=self.survey_runs_tree.yview)
        self.survey_runs_tree.configure(yscrollcommand=rscroll.set)
        self.survey_runs_tree.grid(row=0, column=0, sticky="nsew")
        rscroll.grid(row=0, column=1, sticky="ns")
        self.survey_runs_tree.bind("<Double-1>", lambda _: self.toggle_selected_survey_item())

        ttk.Label(left, textvariable=self.survey_selected_count_var, style="Muted.TLabel").grid(
            row=2, column=0, sticky="w", pady=(4, 0)
        )

        # Right pane: Clickable Target Matrix -> Individual Windows Drill-Down -> Inline Mini-Waveform Preview.
        right = ttk.Frame(tab)
        right.grid(row=0, column=1, sticky="nsew")
        right.columnconfigure(0, weight=1)
        right.rowconfigure(2, weight=2)
        right.rowconfigure(3, weight=2)

        rbar = ttk.Frame(right)
        rbar.grid(row=0, column=0, sticky="ew", pady=(0, 4))
        ttk.Label(rbar, text="Domain:").pack(side="left", padx=(0, 4))
        ttk.Radiobutton(
            rbar, text="Spatial (Model B)", value="spatial", variable=self.survey_domain_var,
            command=self.refresh_survey_tab,
        ).pack(side="left", padx=(0, 8))
        ttk.Radiobutton(
            rbar, text="Timed (Model A)", value="timed", variable=self.survey_domain_var,
            command=self.refresh_survey_tab,
        ).pack(side="left", padx=(0, 10))
        ttk.Label(rbar, text="Speed Band:").pack(side="left", padx=(0, 4))
        band_combo = ttk.Combobox(
            rbar, textvariable=self.survey_band_var, width=11, state="readonly",
            values=("All bands",) + tuple(b[0] for b in SPEED_BANDS) + ("out_of_range", "no_gps"),
        )
        band_combo.pack(side="left", padx=(0, 8))
        band_combo.bind("<<ComboboxSelected>>", lambda _: self._refresh_survey_drilldown())
        ttk.Checkbutton(
            rbar, text="Approved only", variable=self.survey_approved_only, command=self.refresh_survey_tab
        ).pack(side="left")
        ttk.Button(rbar, text="Refresh", command=self.refresh_survey_tab).pack(side="right")

        target_frame = ttk.LabelFrame(
            right, text="1. Class × Speed-Band Targets (click any class row to view individual windows below)",
            padding=4,
        )
        target_frame.grid(row=1, column=0, sticky="ew")
        target_frame.columnconfigure(0, weight=1)
        tcols = tuple(b[0] for b in SPEED_BANDS) + ("total",)
        self.target_tree = ttk.Treeview(target_frame, columns=tcols, show="tree headings", height=5, selectmode="browse")
        self.target_tree.heading("#0", text="Class")
        self.target_tree.column("#0", width=115, anchor="w")
        for col in tcols:
            self.target_tree.heading(col, text=col.title() if col == "total" else f"{col} km/h")
            self.target_tree.column(col, width=70, anchor="center")
        self.target_tree.grid(row=0, column=0, sticky="ew")
        self.target_tree.bind("<<TreeviewSelect>>", self._on_target_class_select)

        drill_frame = ttk.LabelFrame(right, text="2. Individual Windows Across Selected Runs (double-click to open in Inspector)", padding=4)
        drill_frame.grid(row=2, column=0, sticky="nsew", pady=(6, 4))
        drill_frame.columnconfigure(0, weight=1)
        drill_frame.rowconfigure(1, weight=1)
        ttk.Label(drill_frame, textvariable=self.survey_drill_label_var, style="Muted.TLabel").grid(
            row=0, column=0, sticky="w", pady=(0, 3)
        )
        d_inner = ttk.Frame(drill_frame)
        d_inner.grid(row=1, column=0, sticky="nsew")
        d_inner.columnconfigure(0, weight=1)
        d_inner.rowconfigure(0, weight=1)
        dcols = ("run", "day", "wid", "class", "status", "speed", "band", "peak", "cond", "flags")
        self.survey_windows_tree = ttk.Treeview(d_inner, columns=dcols, show="headings", selectmode="browse")
        for col, title, w in (
            ("run", "Run", 96), ("day", "Day", 82), ("wid", "Window ID", 102), ("class", "Class", 74),
            ("status", "Status", 62), ("speed", "km/h", 48), ("band", "Band", 50), ("peak", "Peak g", 50),
            ("cond", "Cond ID", 66), ("flags", "Flags", 88),
        ):
            self.survey_windows_tree.heading(col, text=title)
            self.survey_windows_tree.column(col, width=w, anchor="w" if col in ("run", "day", "wid", "class", "cond", "flags") else "center")
        dscroll = ttk.Scrollbar(d_inner, orient="vertical", command=self.survey_windows_tree.yview)
        self.survey_windows_tree.configure(yscrollcommand=dscroll.set)
        self.survey_windows_tree.grid(row=0, column=0, sticky="nsew")
        dscroll.grid(row=0, column=1, sticky="ns")
        self.survey_windows_tree.bind("<<TreeviewSelect>>", self._on_survey_window_select)
        self.survey_windows_tree.bind("<Double-1>", lambda _: self.open_survey_window_in_inspector())

        # Inline mini-waveform preview + jump buttons
        prev_frame = ttk.LabelFrame(right, text="3. Quick Waveform Preview", padding=4)
        prev_frame.grid(row=3, column=0, sticky="nsew")
        prev_frame.columnconfigure(0, weight=1)
        prev_frame.rowconfigure(1, weight=1)

        pbar = ttk.Frame(prev_frame)
        pbar.grid(row=0, column=0, sticky="ew", pady=(0, 3))
        ttk.Checkbutton(
            pbar, text="Filtered (0.5–15 Hz)", variable=self.survey_preview_filtered,
            command=self._redraw_survey_preview,
        ).pack(side="left")
        ttk.Button(pbar, text="View on Map", command=self.open_survey_window_on_map).pack(side="right", padx=(6, 0))
        ttk.Button(
            pbar, text="Open in Inspector →", style="Action.TButton",
            command=self.open_survey_window_in_inspector,
        ).pack(side="right")

        self.survey_fig = Figure(figsize=(6.4, 2.0), dpi=90, facecolor="#f3f5f8")
        gs = self.survey_fig.add_gridspec(1, 2, width_ratios=[2.4, 1.0], wspace=0.25)
        self.survey_ax_imu = self.survey_fig.add_subplot(gs[0])
        self.survey_ax_spd = self.survey_fig.add_subplot(gs[1])
        self.survey_fig.subplots_adjust(left=0.08, right=0.97, top=0.84, bottom=0.20)
        self.survey_canvas = FigureCanvasTkAgg(self.survey_fig, master=prev_frame)
        self.survey_canvas.get_tk_widget().grid(row=1, column=0, sticky="nsew")

    def _get_cached_run(self, run_name: str) -> RunData | None:
        if self.run is not None and self.run.path.name == run_name:
            return self.run
        if run_name in self._run_cache:
            self._run_cache.move_to_end(run_name)
            return self._run_cache[run_name]
        match = next((p for p in self.run_dirs if p.name == run_name), None)
        if match is None:
            return None
        loaded = load_run(match)
        self._run_cache[run_name] = loaded
        while len(self._run_cache) > 5:
            self._run_cache.popitem(last=False)
        return loaded

    def included_run_names(self) -> set[str]:
        return {p.name for p in self.run_dirs if p.name not in self.excluded_runs}

    def _in_memory_reviews(self, *, include_unreviewed: bool = False) -> dict[str, dict]:
        reviews: dict[str, dict] = {}
        if self.run is not None:
            reviews[self.run.path.name] = {
                "run_id": self.run.run_id,
                "route_group": self.route_group_var.get().strip(),
                "spatial_windows": self.spatial_tab.windows,
                "timed_windows": self.timed_tab.windows,
            }
        if include_unreviewed:
            included = self.included_run_names()
            for rd in self.run_dirs:
                if rd.name not in included or rd.name in reviews:
                    continue
                if load_review(rd) is not None:
                    continue
                if rd.name not in self._auto_review_cache:
                    loaded = self._get_cached_run(rd.name)
                    if loaded is not None:
                        self._auto_review_cache[rd.name] = {
                            "run_id": loaded.run_id,
                            "route_group": "",
                            "spatial_windows": generate_candidate_windows(loaded, "spatial"),
                            "timed_windows": generate_candidate_windows(loaded, "timed"),
                        }
                if rd.name in self._auto_review_cache:
                    reviews[rd.name] = self._auto_review_cache[rd.name]
        return reviews

    def refresh_survey_tab(self):
        self.run_dirs = discover_runs(self.runs_dir)
        by_day: dict[str, list[dict]] = {}
        for rd in self.run_dirs:
            info = run_summary_entry(rd)
            if self.run is not None and rd.name == self.run.path.name:
                info["spatial_approved"] = sum(1 for w in self.spatial_tab.windows if w.get("status") == "approved")
                info["timed_approved"] = sum(1 for w in self.timed_tab.windows if w.get("status") == "approved")
            by_day.setdefault(info["survey_day"], []).append(info)

        self.survey_runs_tree.delete(*self.survey_runs_tree.get_children())
        for day in sorted(by_day.keys(), reverse=True):
            items = by_day[day]
            inc_count = sum(1 for it in items if it["run_name"] not in self.excluded_runs)
            day_iid = f"day:{day}"
            mark = "✓" if inc_count == len(items) else ("◐" if inc_count else " ")
            self.survey_runs_tree.insert(
                "", "end", iid=day_iid, text=f"{day} ({len(items)} runs)",
                values=(mark, "", "", f"{inc_count}/{len(items)}"), open=True,
            )
            for it in items:
                checked = "✓" if it["run_name"] not in self.excluded_runs else " "
                self.survey_runs_tree.insert(
                    day_iid, "end", iid=f"run:{it['run_name']}", text=it["run_name"],
                    values=(checked, it["display_name"], f"{it['duration_s']:.0f}s",
                            f"{it['spatial_approved']} / {it['timed_approved']}"),
                )

        included = self.included_run_names()
        self.survey_selected_count_var.set(f"{len(included)} of {len(self.run_dirs)} runs included")

        domain = self.survey_domain_var.get()
        approved_only = self.survey_approved_only.get()

        # Target progress matrix across included runs.
        all_w = []
        in_mem = self._in_memory_reviews(include_unreviewed=not approved_only)
        key = f"{domain}_windows"
        for rd in self.run_dirs:
            if rd.name not in included:
                continue
            rev = in_mem.get(rd.name) or load_review(rd)
            if rev:
                all_w.extend(rev.get(key) or [])
        matrix = quota_matrix(all_w, approved_only=approved_only)
        self.target_tree.delete(*self.target_tree.get_children())
        totals = {b[0]: 0 for b in SPEED_BANDS}
        grand = 0
        for cls in CLASSES:
            row_vals = []
            for b in SPEED_BANDS:
                cnt = matrix[cls][b[0]]
                totals[b[0]] += cnt
                row_vals.append(f"{cnt}/100")
            cls_total = sum(matrix[cls][b[0]] for b in SPEED_BANDS)
            grand += cls_total
            row_vals.append(f"{cls_total}/500")
            self.target_tree.insert("", "end", iid=f"cls:{cls}", text=cls.replace("_", " ").title(), values=row_vals)
        self.target_tree.insert(
            "", "end", iid="cls:all", text="ALL (5–30)",
            values=[f"{totals[b[0]]}/400" for b in SPEED_BANDS] + [f"{grand}/2000"],
        )
        target_iid = f"cls:{self.survey_class_filter}"
        if self.target_tree.exists(target_iid):
            self.target_tree.selection_set(target_iid)
        self._refresh_survey_drilldown()

    def _on_target_class_select(self, _event=None):
        sel = self.target_tree.selection()
        if not sel:
            return
        iid = sel[0]
        if iid.startswith("cls:"):
            self.survey_class_filter = iid[4:]
            self._refresh_survey_drilldown()

    def _refresh_survey_drilldown(self):
        included = self.included_run_names()
        domain = self.survey_domain_var.get()
        cls_flt = self.survey_class_filter
        band_flt = self.survey_band_var.get()
        approved_only = self.survey_approved_only.get()
        self._survey_windows = list_survey_windows(
            self.runs_dir, domain,
            include_runs=included,
            class_filter=cls_flt,
            band_filter=band_flt,
            approved_only=approved_only,
            in_memory_reviews=self._in_memory_reviews(include_unreviewed=not approved_only),
        )
        self.survey_windows_tree.delete(*self.survey_windows_tree.get_children())
        for idx, w in enumerate(self._survey_windows):
            spd = f"{w['mean_speed_kmh']:.1f}" if w.get("mean_speed_kmh") is not None else "—"
            peak = f"{w.get('peak_az_g', 0):.2f}"
            flags = ",".join(w.get("flags") or ())
            run_disp = f"{w['run_name']} ({w['display_run_name']})"
            self.survey_windows_tree.insert(
                "", "end", iid=str(idx),
                values=(run_disp, w["survey_day"], w["window_id"], w["label"], w["status"],
                        spd, w.get("speed_band", ""), peak, w.get("condition_id", ""), flags),
            )
        cls_label = "All classes" if cls_flt == "all" else cls_flt.replace("_", " ").title()
        self.survey_drill_label_var.set(
            f"Showing {len(self._survey_windows)} window(s) · {cls_label} · {band_flt} · {domain.title()}"
        )
        if self._survey_windows:
            self.survey_windows_tree.selection_set("0")
        self._redraw_survey_preview()

    def _selected_survey_window(self) -> dict | None:
        sel = self.survey_windows_tree.selection()
        if not sel:
            return None
        idx = int(sel[0])
        return self._survey_windows[idx] if 0 <= idx < len(self._survey_windows) else None

    def _on_survey_window_select(self, _event=None):
        self._redraw_survey_preview()

    def _redraw_survey_preview(self):
        self.survey_ax_imu.clear()
        self.survey_ax_spd.clear()
        w = self._selected_survey_window()
        if w is None:
            self.survey_ax_imu.text(0.5, 0.5, "Select a window above to preview its waveform.",
                                    ha="center", va="center", color="#536174", fontsize=8)
            self.survey_canvas.draw_idle()
            return
        run = self._get_cached_run(w["run_name"])
        if run is None:
            self.survey_ax_imu.text(0.5, 0.5, f"Could not load {w['run_name']}", ha="center", va="center", color="#536174")
            self.survey_canvas.draw_idle()
            return
        use_filt = self.survey_preview_filtered.get()
        tensor = extract_tensor_64x13(run, w, use_filtered=use_filt)
        x_axis = (np.arange(64) * 0.05 if w["domain"] == "spatial"
                  else np.linspace(0.0, TIMED_WINDOW_S, 64, endpoint=False))
        x_label = "m" if w["domain"] == "spatial" else "s"
        self.survey_ax_imu.plot(x_axis, tensor[:, 2], color="#2368c4", lw=1.2, label="L az")
        self.survey_ax_imu.plot(x_axis, tensor[:, 8], color="#cb7621", lw=1.2, label="R az")
        self.survey_ax_imu.set_title(
            f"{w['run_name']} · {w['window_id']} · {w['label']} ({'filtered' if use_filt else 'raw'})",
            fontsize=8, fontweight="bold", loc="left",
        )
        self.survey_ax_imu.set_ylabel("az (g)", fontsize=7)
        self.survey_ax_imu.set_xlabel(x_label, fontsize=7)
        self.survey_ax_imu.legend(loc="upper right", fontsize=6, ncol=2)
        self.survey_ax_imu.tick_params(labelsize=7)
        self.survey_ax_imu.grid(True, alpha=0.25)

        self.survey_ax_spd.plot(x_axis, tensor[:, 12], color="#185cbd", lw=1.3)
        self.survey_ax_spd.axhspan(MIN_SPEED_KMH, MAX_SPEED_KMH, color="#2a9d8f", alpha=0.10)
        self.survey_ax_spd.set_title("Speed (km/h)", fontsize=8, loc="left")
        self.survey_ax_spd.set_xlabel(x_label, fontsize=7)
        self.survey_ax_spd.tick_params(labelsize=7)
        self.survey_ax_spd.grid(True, alpha=0.25)
        self.survey_canvas.draw_idle()

    def open_survey_window_in_inspector(self):
        w = self._selected_survey_window()
        if w is None:
            return
        if self.run is None or self.run.path.name != w["run_name"]:
            self.selected_run_var.set(w["run_name"])
            self.load_selected_run()
        target_tab = self.spatial_tab if w["domain"] == "spatial" else self.timed_tab
        target_tab.select_window_by_id(w["window_id"])
        self.tabs.select(0 if w["domain"] == "spatial" else 1)

    def open_survey_window_on_map(self):
        w = self._selected_survey_window()
        if w is None:
            return
        if self.run is None or self.run.path.name != w["run_name"]:
            self.selected_run_var.set(w["run_name"])
            self.load_selected_run()
        self.on_window_selected(w, recenter=True)
        self.tabs.select(2)

    def _save_run_selection(self):
        save_excluded_runs(self.runs_dir, self.excluded_runs)
        self.refresh_survey_tab()
        self.refresh_quota_tables()

    def toggle_selected_survey_item(self):
        sel = self.survey_runs_tree.selection()
        if not sel:
            return
        iid = sel[0]
        if iid.startswith("run:"):
            rname = iid[4:]
            if rname in self.excluded_runs:
                self.excluded_runs.discard(rname)
            else:
                self.excluded_runs.add(rname)
        elif iid.startswith("day:"):
            children = [c[4:] for c in self.survey_runs_tree.get_children(iid) if c.startswith("run:")]
            if any(c in self.excluded_runs for c in children):
                self.excluded_runs.difference_update(children)
            else:
                self.excluded_runs.update(children)
        self._save_run_selection()

    def include_all_runs(self):
        self.excluded_runs.clear()
        self._save_run_selection()

    def exclude_all_runs(self):
        self.excluded_runs = {p.name for p in self.run_dirs}
        self._save_run_selection()

    def open_selected_survey_run(self):
        sel = self.survey_runs_tree.selection()
        if not sel or not sel[0].startswith("run:"):
            return
        rname = sel[0][4:]
        self.selected_run_var.set(rname)
        self.load_selected_run()
        self.tabs.select(0)

    def _build_export_tab(self):
        tab = self.export_tab
        tab.columnconfigure(0, weight=1)
        tab.columnconfigure(1, weight=1)
        tab.rowconfigure(1, weight=1)

        top = ttk.Frame(tab)
        top.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 8))
        ttk.Label(top, text="Export folder name").pack(side="left", padx=(0, 6))
        ttk.Entry(top, textvariable=self.export_name_var, width=20).pack(side="left", padx=(0, 12))
        ttk.Checkbutton(top, text="Include speed <5 or >30 km/h", variable=self.include_oor_speed).pack(side="left", padx=(0, 10))
        ttk.Checkbutton(top, text="Include IMU dropout windows", variable=self.include_dropout).pack(side="left", padx=(0, 10))
        ttk.Button(top, text="Refresh Quotas", command=self.refresh_quota_tables).pack(side="right", padx=(6, 0))
        self.export_button = ttk.Button(
            top, text="Export Approved Raw Dataset (Spatial + Timed)",
            style="Action.TButton", command=self.run_export,
        )
        self.export_button.pack(side="right")

        self.quota_trees: dict[str, ttk.Treeview] = {}
        cols = [b[0] for b in SPEED_BANDS] + ["out_of_range", "no_gps", "total"]
        headers = [f"{b[0]}" for b in SPEED_BANDS] + ["Out", "NoGPS", "Total"]
        for i, (domain, title) in enumerate((
            ("spatial", "Model B · Spatial (3.2 m) — Approved Windows vs. 100/band target"),
            ("timed", "Model A · Timed (0.64 s) — Approved Windows vs. 100/band target"),
        )):
            frame = ttk.LabelFrame(tab, text=title, padding=6)
            frame.grid(row=1, column=i, sticky="nsew", padx=(0 if i == 0 else 6, 0))
            frame.columnconfigure(0, weight=1)
            frame.rowconfigure(0, weight=1)
            tree = ttk.Treeview(frame, columns=cols, show="tree headings", height=6)
            tree.heading("#0", text="Class")
            tree.column("#0", width=96, anchor="w")
            for col, h in zip(cols, headers):
                tree.heading(col, text=h)
                tree.column(col, width=54, anchor="center")
            tree.grid(row=0, column=0, sticky="nsew")
            self.quota_trees[domain] = tree

        self.export_log = tk.Text(tab, height=8, font=("Consolas", 9), state="disabled",
                                  background="#172433", foreground="#e1eaf5", wrap="word")
        self.export_log.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(8, 0))

    def _log_export(self, text: str):
        self.export_log.configure(state="normal")
        self.export_log.insert("end", text + "\n")
        self.export_log.see("end")
        self.export_log.configure(state="disabled")

    def mark_dirty(self):
        self.dirty = True
        self.save_button.configure(text="Save Review* (Ctrl+S)")

    def refresh_runs(self, *, load_first: bool = False):
        self._run_cache.clear()
        self._auto_review_cache.clear()
        self.run_dirs = discover_runs(self.runs_dir)
        names = [p.name for p in self.run_dirs]
        self.run_combo["values"] = names
        if names and (self.selected_run_var.get() not in names or load_first):
            self.selected_run_var.set(names[0])
            self.load_selected_run()
        elif not names:
            self.selected_run_var.set("")
            self.run = None
            self.run_summary_var.set("No recorded runs found")
            self.refresh_survey_tab()
            self.refresh_quota_tables()
        else:
            self.refresh_survey_tab()
            self.refresh_quota_tables()

    def load_selected_run(self):
        name = self.selected_run_var.get()
        match = next((p for p in self.run_dirs if p.name == name), None)
        if match is None:
            return
        if self.dirty and self.run is not None:
            if messagebox.askyesno("Unsaved review", f"Save review changes for {self.run.path.name} before switching?", parent=self.root):
                self.save_current_review()
        self.status_var.set(f"Loading {match.name}…")
        self.root.update_idletasks()
        loaded = self._get_cached_run(match.name)
        self.run = loaded if loaded is not None else load_run(match)
        self._run_cache[match.name] = self.run
        self._run_cache.move_to_end(match.name)
        review = load_review(match)
        if review:
            route = review.get("route_group", "")
            sp = review.get("spatial_windows") or generate_candidate_windows(self.run, "spatial", route_group=route)
            tm = review.get("timed_windows") or generate_candidate_windows(self.run, "timed", route_group=route)
            src_note = "loaded saved review.json"
        else:
            route = ""
            sp = generate_candidate_windows(self.run, "spatial")
            tm = generate_candidate_windows(self.run, "timed")
            src_note = "auto-generated candidate windows"

        self.route_group_var.set(route)
        self.dirty = False
        self.save_button.configure(text="Save Review (Ctrl+S)")

        # Build downsampled GPS track for Location tab.
        valid_idx = np.flatnonzero(self.run.gps_valid)
        if len(valid_idx):
            stride = max(1, len(valid_idx) // 600)
            track = [(float(self.run.gps_lat[i]), float(self.run.gps_lon[i])) for i in valid_idx[::stride]]
        else:
            track = []
        self.map_view.set_run_track(track, sp + tm)

        self.spatial_tab.set_windows(sp)
        self.timed_tab.set_windows(tm)
        cal_str = "Calibrated" if self.run.calibrated else "Uncalibrated"
        gps_pct = float(np.mean(self.run.gps_valid)) * 100.0 if len(self.run.gps_valid) else 0.0
        self.run_summary_var.set(
            f"{match.name} · {self.run.duration_s:.1f} s · {self.run.total_distance_m:.0f} m · "
            f"{cal_str} · GPS {gps_pct:.0f}% · {len(sp)} spatial / {len(tm)} timed"
        )
        self.status_var.set(f"Loaded {match.name} ({src_note}). Keys: A=Approve, R=Reject, ←/→=Nudge, 1–4=Class, Ctrl+S=Save")
        self.refresh_survey_tab()
        self.refresh_quota_tables()

    def regenerate_windows(self):
        if self.run is None:
            return
        if not messagebox.askyesno(
            "Regenerate windows?",
            "Re-run automatic windowing from annotations.csv? Unsaved manual adjustments in this run will be replaced.",
            parent=self.root,
        ):
            return
        route = self.route_group_var.get().strip()
        sp = generate_candidate_windows(self.run, "spatial", route_group=route)
        tm = generate_candidate_windows(self.run, "timed", route_group=route)
        self.spatial_tab.set_windows(sp)
        self.timed_tab.set_windows(tm)
        self.mark_dirty()
        self.status_var.set(f"Regenerated {len(sp)} spatial and {len(tm)} timed windows.")

    def sync_point_windows(self, *, source_domain: str):
        if self.run is None:
            return
        src_tab = self.spatial_tab if source_domain == "spatial" else self.timed_tab
        dst_tab = self.timed_tab if source_domain == "spatial" else self.spatial_tab
        dst_domain = dst_tab.domain
        src_points = {w["encounter_id"]: w for w in src_tab.windows if w.get("source_kind") in ("point", "manual") and w.get("encounter_id")}
        updated = 0
        matched_enc: set[str] = set()
        for i, w in enumerate(dst_tab.windows):
            enc = w.get("encounter_id")
            if enc in src_points:
                sw = src_points[enc]
                bounds = bounds_for_center(self.run, dst_domain, sw["center_us"])
                if bounds is None:
                    continue
                dst_tab.windows[i] = make_window_record(
                    self.run, dst_domain, sw["label"], bounds[0], bounds[1],
                    source_kind=sw.get("source_kind", "point"),
                    source_key=sw.get("source_key", w.get("source_key", "")),
                    encounter_id=enc,
                    condition_id=sw.get("condition_id", ""),
                    marker_us=sw.get("marker_us"),
                    route_group=self.route_group_var.get().strip(),
                    status=sw["status"],
                )
                matched_enc.add(enc)
                updated += 1
        # Also mirror any manually added point windows that did not exist yet in dst_tab.
        existing_ids = {w["window_id"] for w in dst_tab.windows}
        for enc, sw in src_points.items():
            if enc in matched_enc:
                continue
            bounds = bounds_for_center(self.run, dst_domain, sw["center_us"])
            if bounds is None:
                continue
            rec = make_window_record(
                self.run, dst_domain, sw["label"], bounds[0], bounds[1],
                source_kind=sw.get("source_kind", "manual"),
                source_key=sw.get("source_key", ""),
                encounter_id=enc,
                condition_id=sw.get("condition_id", ""),
                marker_us=sw.get("marker_us"),
                route_group=self.route_group_var.get().strip(),
                status=sw["status"],
            )
            if rec["window_id"] not in existing_ids:
                dst_tab.windows.append(rec)
                existing_ids.add(rec["window_id"])
                updated += 1
        dst_tab.windows.sort(key=lambda w: w["start_us"])
        dst_tab.refresh_tree()
        if dst_tab.selected_idx is not None:
            dst_tab.select_window(dst_tab.selected_idx)
        self.mark_dirty()
        self.status_var.set(f"Synced {updated} point-event centers & labels to {dst_domain} tab.")

    def save_current_review(self):
        if self.run is None:
            return
        route = self.route_group_var.get().strip()
        for w in self.spatial_tab.windows + self.timed_tab.windows:
            w["route_group"] = route
        path = save_review(self.run.path, self.run.run_id, route, self.spatial_tab.windows, self.timed_tab.windows)
        self._auto_review_cache.pop(self.run.path.name, None)
        self.dirty = False
        self.save_button.configure(text="Save Review (Ctrl+S)")
        self.status_var.set(f"Saved review: {path}")
        self.refresh_quota_tables()

    def on_window_selected(self, window: dict, *, recenter: bool = True):
        self.map_view.set_selected_window(window, recenter=recenter)

    def _on_tab_change(self):
        current = self.tabs.select()
        self.map_view.set_active(current == str(self.location_tab))
        if current == str(self.survey_tab):
            self.refresh_survey_tab()
        elif current == str(self.export_tab):
            self.refresh_quota_tables()

    def _active_domain_tab(self) -> WindowDomainTab | None:
        current = self.tabs.select()
        if current == str(self.spatial_tab):
            return self.spatial_tab
        if current == str(self.timed_tab):
            return self.timed_tab
        return None

    def _on_keypress(self, event):
        focused = self.root.focus_get()
        if focused is not None and focused.winfo_class() in TEXT_INPUT_CLASSES:
            if event.keysym == "Escape":
                self.root.focus_set()
                return "break"
            return None
        if event.state & (0x0004 | 0x0008 | 0x0080):
            return None
        tab = self._active_domain_tab()
        if tab is None:
            return None
        key = event.keysym
        if key in ("a", "A"):
            tab.set_status("approved", advance=True)
            return "break"
        if key in ("r", "R"):
            tab.set_status("rejected", advance=True)
            return "break"
        if key == "Left":
            tab.nudge(-0.2 if tab.domain == "spatial" else -0.05)
            return "break"
        if key == "Right":
            tab.nudge(0.2 if tab.domain == "spatial" else 0.05)
            return "break"
        class_map = {"1": "pothole", "2": "speed_bump", "3": "normal", "4": "bad_road"}
        if key in class_map:
            tab.class_var.set(class_map[key])
            tab.update_selected_meta()
            return "break"
        return None

    def refresh_quota_tables(self):
        all_windows = {"spatial": [], "timed": []}
        current_name = self.run.path.name if self.run else None
        included = self.included_run_names()
        for rd in discover_runs(self.runs_dir):
            if rd.name not in included:
                continue
            if rd.name == current_name:
                all_windows["spatial"].extend(self.spatial_tab.windows)
                all_windows["timed"].extend(self.timed_tab.windows)
            else:
                rev = load_review(rd)
                if rev:
                    all_windows["spatial"].extend(rev.get("spatial_windows") or [])
                    all_windows["timed"].extend(rev.get("timed_windows") or [])

        cols = [b[0] for b in SPEED_BANDS] + ["out_of_range", "no_gps", "total"]
        for domain in ("spatial", "timed"):
            tree = self.quota_trees[domain]
            tree.delete(*tree.get_children())
            matrix = quota_matrix(all_windows[domain], approved_only=True)
            totals = {c: 0 for c in cols}
            for cls in CLASSES:
                vals = [matrix[cls][c] for c in cols]
                for c, v in zip(cols, vals):
                    totals[c] += v
                tree.insert("", "end", text=cls.replace("_", " ").title(), values=vals)
            tree.insert("", "end", text="TOTAL", values=[totals[c] for c in cols])

    def run_export(self):
        if self.dirty and self.run is not None:
            self.save_current_review()
        name = self.export_name_var.get().strip() or "dataset_v1"
        target = self.prepared_dir / name
        summary = export_dataset(
            self.runs_dir, target,
            include_runs=self.included_run_names(),
            include_out_of_range_speed=self.include_oor_speed.get(),
            include_imu_dropout=self.include_dropout.get(),
        )
        sp = summary["domains"]["spatial"]
        tm = summary["domains"]["timed"]
        msg = (
            f"Exported RAW unfiltered windows to {target}\n"
            f"  Source runs: {', '.join(summary['source_runs']) or 'none'}\n"
            f"  Spatial (Model B): {sp['count']} windows {sp['shape']} "
            f"(dups skipped: {sp['duplicates_skipped']}, filtered: {sp['filtered_out']})\n"
            f"  Timed   (Model A): {tm['count']} windows {tm['shape']} "
            f"(dups skipped: {tm['duplicates_skipped']}, filtered: {tm['filtered_out']})"
        )
        self._log_export(msg)
        self.status_var.set(f"Exported {sp['count']} spatial + {tm['count']} timed windows to {target}")
        messagebox.showinfo("Dataset exported", msg, parent=self.root)

    def close(self):
        if self.dirty and self.run is not None:
            ans = messagebox.askyesnocancel("Unsaved review", "Save review changes before closing?", parent=self.root)
            if ans is None:
                return
            if ans:
                self.save_current_review()
        self.map_view.close()
        self.root.destroy()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=Path, default=DEFAULT_RUNS_DIR, help="Directory containing run_* folders")
    parser.add_argument("--prepared", type=Path, default=DEFAULT_PREPARED_DIR, help="Output directory for exported datasets")
    args = parser.parse_args()
    root = tk.Tk()
    CuratorGUI(root, runs_dir=args.runs, prepared_dir=args.prepared)
    root.mainloop()


if __name__ == "__main__":
    main()
