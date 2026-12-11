"""Headless signal conditioning, auto-windowing (Spatial Model B & Timed Model A),
review persistence, and deduplicated 64x13 dataset export for TrackSense runs."""
from __future__ import annotations

import csv
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sys

import numpy as np

LAPTOP_DIR = Path(__file__).resolve().parents[1] / "laptop"
if str(LAPTOP_DIR) not in sys.path:
    sys.path.insert(0, str(LAPTOP_DIR))

from calibration import rotate  # noqa: E402
from telemetry import utc_now  # noqa: E402

DEFAULT_RUNS_DIR = Path(__file__).resolve().parents[1] / "datasets" / "runs"
DEFAULT_PREPARED_DIR = Path(__file__).resolve().parents[1] / "datasets" / "prepared"

CLASSES = ("normal", "pothole", "speed_bump", "bad_road")
CLASS_TO_INDEX = {name: i for i, name in enumerate(CLASSES)}
PRECEDENCE = {"pothole": 3, "speed_bump": 2, "bad_road": 1, "normal": 0}

SPEED_BANDS = (
    ("5-10", 5.0, 10.0),
    ("10-15", 10.0, 15.0),
    ("15-20", 15.0, 20.0),
    ("20-25", 20.0, 25.0),
    ("25-30", 25.0, 30.0),
)
MIN_SPEED_KMH = 5.0
MAX_SPEED_KMH = 30.0

NOMINAL_FS_HZ = 375.0
HPF_CUTOFF_HZ = 0.5
LPF_CUTOFF_HZ = 15.0

TIMED_WINDOW_S = 0.64
TIMED_STRIDE_S = 0.32
SPATIAL_WINDOW_M = 3.2
SPATIAL_STRIDE_M = 1.6
SPATIAL_STEP_M = 0.05
WINDOW_POINTS = 64

MAX_IMU_GAP_S = 0.05
MAX_GPS_GAP_S = 1.5
PEAK_SEARCH_RADIUS_S = 2.0

REVIEW_FILENAME = "review.json"
SELECTION_FILENAME = "curator_selection.json"
CHANNEL_NAMES = (
    "left_ax", "left_ay", "left_az", "left_gx", "left_gy", "left_gz",
    "right_ax", "right_ay", "right_az", "right_gx", "right_gy", "right_gz",
    "speed_kmh",
)


def speed_band_for(speed_kmh: float | None) -> str:
    if speed_kmh is None or not math.isfinite(speed_kmh):
        return "no_gps"
    if speed_kmh < MIN_SPEED_KMH or speed_kmh > MAX_SPEED_KMH:
        return "out_of_range"
    for label, lo, hi in SPEED_BANDS:
        if (lo == MIN_SPEED_KMH and lo <= speed_kmh <= hi) or (lo < speed_kmh <= hi):
            return label
    return "out_of_range"


def make_window_id(run_id: str, domain: str, start_us: int, end_us: int) -> str:
    """Deterministic, reproducible ID derived from run identity, domain, and bounds (10 ms grid)."""
    prefix = "SP" if domain == "spatial" else "TM"
    s_bin = int(round(start_us / 10_000))
    e_bin = int(round(end_us / 10_000))
    raw = f"tracksense-window-v1|{run_id}|{domain}|{s_bin}|{e_bin}"
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]
    return f"{prefix}-{digest}"


def _file_sha256(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def discover_runs(runs_root: Path = DEFAULT_RUNS_DIR) -> list[Path]:
    root = Path(runs_root)
    if not root.is_dir():
        return []
    found = []
    for child in root.iterdir():
        if child.is_dir() and (child / "run.json").is_file() and (child / "recording.csv").is_file():
            match = re.fullmatch(r"run_(\d+)", child.name)
            sort_key = (0, int(match[1]), child.name) if match else (1, 0, child.name)
            found.append((sort_key, child))
    found.sort(key=lambda item: item[0])
    return [item[1] for item in found]


def _fft_causal_convolve(signal: np.ndarray, kernel: np.ndarray) -> np.ndarray:
    """Exact causal linear convolution along axis 0 for 2D array (N, C)."""
    n = signal.shape[0]
    m = kernel.shape[0]
    if n == 0:
        return np.empty_like(signal)
    fft_len = 1 << (n + m - 1).bit_length()
    spec = np.fft.rfft(signal, n=fft_len, axis=0)
    kspec = np.fft.rfft(kernel, n=fft_len)[:, None]
    out = np.fft.irfft(spec * kspec, n=fft_len, axis=0)
    return out[:n]


def causal_bandpass(imu: np.ndarray, fs_hz: float = NOMINAL_FS_HZ,
                    hpf_hz: float = HPF_CUTOFF_HZ, lpf_hz: float = LPF_CUTOFF_HZ) -> np.ndarray:
    """Two-stage 1st-order causal bandpass filter (0.5 Hz HPF -> 15 Hz LPF) per Eq. 3.1-3.4."""
    if imu.shape[0] < 2:
        return np.zeros_like(imu, dtype=np.float64)
    dt = 1.0 / fs_hz
    alpha = 1.0 / (1.0 + 2.0 * math.pi * hpf_hz * dt)
    beta = (2.0 * math.pi * lpf_hz * dt) / (1.0 + 2.0 * math.pi * lpf_hz * dt)

    # Stage 1: y_hpf[k] = alpha * (y_hpf[k-1] + x[k] - x[k-1])
    diff = np.zeros_like(imu, dtype=np.float64)
    diff[1:] = alpha * (imu[1:] - imu[:-1])
    hpf_len = min(imu.shape[0], max(64, int(math.ceil(-14.0 / math.log(alpha))) + 1))
    hpf_kernel = alpha ** np.arange(hpf_len, dtype=np.float64)
    y_hpf = _fft_causal_convolve(diff, hpf_kernel)

    # Stage 2: y_lpf[k] = beta * y_hpf[k] + (1 - beta) * y_lpf[k-1]
    decay = 1.0 - beta
    lpf_len = min(imu.shape[0], max(32, int(math.ceil(-14.0 / math.log(decay))) + 1))
    lpf_kernel = beta * (decay ** np.arange(lpf_len, dtype=np.float64))
    return _fft_causal_convolve(y_hpf, lpf_kernel)


def _causal_lpf_1d(values: np.ndarray, fs_hz: float, cutoff_hz: float) -> np.ndarray:
    if values.shape[0] < 2 or cutoff_hz >= 0.49 * fs_hz or cutoff_hz <= 0:
        return values.copy()
    dt = 1.0 / fs_hz
    beta = (2.0 * math.pi * cutoff_hz * dt) / (1.0 + 2.0 * math.pi * cutoff_hz * dt)
    decay = 1.0 - beta
    klen = min(values.shape[0], max(16, int(math.ceil(-12.0 / math.log(decay))) + 1))
    kernel = beta * (decay ** np.arange(klen, dtype=np.float64))
    # Pad leading edge with initial value to avoid start-of-window zero-step transient.
    pad = min(klen, values.shape[0])
    padded = np.vstack([np.repeat(values[0:1], pad, axis=0), values])
    return _fft_causal_convolve(padded, kernel)[pad:]


def _apply_calibration_matrix(imu_side: np.ndarray, side_profile: dict | None) -> np.ndarray:
    if not side_profile:
        return imu_side
    bias = np.asarray(side_profile["gyro_bias_dps"], dtype=np.float64)
    rot = np.asarray(side_profile["rotation_sensor_to_level"], dtype=np.float64)
    out = imu_side.copy()
    out[:, 0:3] = out[:, 0:3] @ rot.T
    out[:, 3:6] = (out[:, 3:6] - bias) @ rot.T
    return out


def _interp_stream(target_t: np.ndarray, src_t: np.ndarray, src_vals: np.ndarray,
                   max_gap_s: float) -> tuple[np.ndarray, np.ndarray]:
    """Interpolate (M, C) stream onto target_t (N,) and return (interp, valid_mask)."""
    n = target_t.shape[0]
    c = src_vals.shape[1]
    if src_t.shape[0] < 2:
        return np.zeros((n, c), dtype=np.float64), np.zeros(n, dtype=bool)
    # Remove duplicate/non-increasing timestamps if any.
    keep = np.concatenate(([True], np.diff(src_t) > 0))
    src_t = src_t[keep]
    src_vals = src_vals[keep]
    if src_t.shape[0] < 2:
        return np.zeros((n, c), dtype=np.float64), np.zeros(n, dtype=bool)

    idx = np.searchsorted(src_t, target_t, side="right") - 1
    in_bounds = (target_t >= src_t[0]) & (target_t <= src_t[-1])
    clamped = np.clip(idx, 0, src_t.shape[0] - 2)
    dt_seg = src_t[clamped + 1] - src_t[clamped]
    valid = in_bounds & (dt_seg <= max_gap_s)

    frac = np.where(dt_seg > 0, (target_t - src_t[clamped]) / np.where(dt_seg > 0, dt_seg, 1.0), 0.0)
    frac = np.clip(frac, 0.0, 1.0)[:, None]
    out = src_vals[clamped] * (1.0 - frac) + src_vals[clamped + 1] * frac
    out[~valid] = 0.0
    return out, valid


def resolve_annotations(annotations_path: Path, run_end_us: int) -> tuple[list[dict], list[dict]]:
    """Resolve append-only annotations.csv (applying undo records) into point events and sections."""
    if not annotations_path.is_file():
        return [], []
    rows = []
    with annotations_path.open("r", newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            rows.append(row)

    undone_ids: set[str] = set()
    for row in rows:
        if row.get("action") == "undo":
            for mid in (row.get("undo_of") or "").split(";"):
                mid = mid.strip()
                if mid:
                    undone_ids.add(mid)

    points: list[dict] = []
    open_sections: dict[str, dict] = {}
    sections: list[dict] = []

    for row in rows:
        mid = (row.get("marker_id") or "").strip()
        if mid in undone_ids:
            continue
        action = (row.get("action") or "").strip()
        label = (row.get("class") or "").strip()
        if not row.get("device_us"):
            continue
        tick = int(row["device_us"])
        encounter = (row.get("encounter_id") or "").strip() or mid
        condition = (row.get("condition_id") or "").strip()

        if action == "mark" and label in ("pothole", "speed_bump"):
            points.append({
                "marker_id": mid,
                "encounter_id": encounter,
                "condition_id": condition,
                "label": label,
                "device_us": tick,
            })
        elif action == "start" and label in ("normal", "bad_road"):
            open_sections[encounter] = {
                "encounter_id": encounter,
                "condition_id": condition,
                "label": label,
                "start_us": tick,
                "end_us": None,
            }
        elif action == "end":
            sec = open_sections.pop(encounter, None)
            if sec is not None and tick > sec["start_us"]:
                sec["end_us"] = tick
                sections.append(sec)

    # Close any still-open sections at run end.
    for sec in open_sections.values():
        if run_end_us > sec["start_us"]:
            sec["end_us"] = run_end_us
            sections.append(sec)

    points.sort(key=lambda item: item["device_us"])
    sections.sort(key=lambda item: item["start_us"])
    return points, sections


class RunData:
    """Loaded, aligned, and filtered telemetry for one recorded TrackSense run."""

    def __init__(self, path: Path, manifest: dict, t_us: np.ndarray, fs_hz: float,
                 raw_imu: np.ndarray, filt_imu: np.ndarray,
                 left_valid: np.ndarray, right_valid: np.ndarray,
                 speed_kmh: np.ndarray, gps_lat: np.ndarray, gps_lon: np.ndarray,
                 gps_valid: np.ndarray, distance_m: np.ndarray,
                 points: list[dict], sections: list[dict], calibrated: bool, *,
                 left_calibrated: bool | None = None, right_calibrated: bool | None = None):
        self.path = Path(path)
        self.manifest = manifest
        self.run_id = manifest.get("run_id") or self.path.name
        self.name = manifest.get("name") or self.path.name
        self.t_us = t_us
        self.t_s = (t_us - t_us[0]) / 1e6 if len(t_us) else np.array([], dtype=np.float64)
        self.fs_hz = fs_hz
        self.raw_imu = raw_imu          # (N, 12) in g and deg/s (calibrated if available)
        self.filt_imu = filt_imu        # (N, 12) 0.5-15 Hz causal bandpass
        self.left_valid = left_valid    # (N,) bool
        self.right_valid = right_valid  # (N,) bool
        self.both_valid = left_valid & right_valid
        self.speed_kmh = speed_kmh      # (N,) float
        self.gps_lat = gps_lat          # (N,) float
        self.gps_lon = gps_lon          # (N,) float
        self.gps_valid = gps_valid      # (N,) bool
        self.distance_m = distance_m    # (N,) float cumulative meters
        self.points = points
        self.sections = sections
        self.calibrated = calibrated
        self.left_calibrated = calibrated if left_calibrated is None else bool(left_calibrated)
        self.right_calibrated = calibrated if right_calibrated is None else bool(right_calibrated)

    @property
    def duration_s(self) -> float:
        return float(self.t_s[-1]) if len(self.t_s) else 0.0

    @property
    def total_distance_m(self) -> float:
        return float(self.distance_m[-1]) if len(self.distance_m) else 0.0

    def time_to_index(self, device_us: int | float) -> int:
        if len(self.t_us) == 0:
            return 0
        idx = int(np.searchsorted(self.t_us, device_us))
        return max(0, min(len(self.t_us) - 1, idx))

    def distance_to_index(self, dist_m: float) -> int:
        if len(self.distance_m) == 0:
            return 0
        idx = int(np.searchsorted(self.distance_m, dist_m))
        return max(0, min(len(self.distance_m) - 1, idx))


def load_run(run_dir: Path, external_calibration: dict | None = None) -> RunData:
    """Load a run folder into aligned 375 Hz arrays with causal 0.5-15 Hz filtering."""
    run_dir = Path(run_dir)
    manifest = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    device = manifest["device"]
    acc_scale = float(device["accel_lsb_per_g"])
    gyro_scale = float(device["gyro_lsb_per_dps"])
    calibration = external_calibration if external_calibration is not None else manifest.get("calibration")

    left_t: list[float] = []
    left_v: list[list[float]] = []
    right_t: list[float] = []
    right_v: list[list[float]] = []
    gps_t: list[float] = []
    gps_v: list[list[float]] = []
    last_gps_id = None
    first_us = None
    last_us = None

    with (run_dir / "recording.csv").open("r", newline="", encoding="utf-8") as handle:
        reader = csv.reader(handle)
        header = next(reader)
        col = {name: i for i, name in enumerate(header)}
        i_lus, i_rus = col["left_us"], col["right_us"]
        i_lok, i_rok = col["left_ok"], col["right_ok"]
        i_l0 = col["left_ax_count"]
        i_r0 = col["right_ax_count"]
        i_gid = col["gps_observation_id"]
        i_grx = col["gps_device_rx_us"]
        i_gok = col["gps_valid"]
        i_lat = col["latitude"]
        i_lon = col["longitude"]
        i_spd = col["speed_kmh"]

        for row in reader:
            lus = int(row[i_lus])
            if first_us is None:
                first_us = lus
            last_us = lus
            if row[i_lok] == "1":
                left_t.append(lus / 1e6)
                left_v.append([
                    int(row[i_l0]) / acc_scale, int(row[i_l0 + 1]) / acc_scale, int(row[i_l0 + 2]) / acc_scale,
                    int(row[i_l0 + 3]) / gyro_scale, int(row[i_l0 + 4]) / gyro_scale, int(row[i_l0 + 5]) / gyro_scale,
                ])
            if row[i_rok] == "1":
                rus = int(row[i_rus])
                right_t.append(rus / 1e6)
                right_v.append([
                    int(row[i_r0]) / acc_scale, int(row[i_r0 + 1]) / acc_scale, int(row[i_r0 + 2]) / acc_scale,
                    int(row[i_r0 + 3]) / gyro_scale, int(row[i_r0 + 4]) / gyro_scale, int(row[i_r0 + 5]) / gyro_scale,
                ])
            if row[i_gok] == "1" and row[i_gid] != last_gps_id and row[i_spd] != "":
                last_gps_id = row[i_gid]
                gps_t.append(int(row[i_grx]) / 1e6)
                gps_v.append([float(row[i_lat]), float(row[i_lon]), float(row[i_spd])])

    # Prefer raw/gnss.csv when present so pre-run and full epoch history is available.
    gnss_csv = run_dir / "raw" / "gnss.csv"
    if gnss_csv.is_file():
        gt2: list[float] = []
        gv2: list[list[float]] = []
        with gnss_csv.open("r", newline="", encoding="utf-8") as handle:
            for row in csv.DictReader(handle):
                if row.get("valid") == "1" and row.get("speed_kmh") not in ("", None):
                    gt2.append(int(row["device_rx_us"]) / 1e6)
                    gv2.append([float(row["latitude"]), float(row["longitude"]), float(row["speed_kmh"])])
        if len(gt2) >= 2:
            gps_t, gps_v = gt2, gv2

    if first_us is None or last_us is None or last_us <= first_us:
        empty = np.zeros(0, dtype=np.float64)
        return RunData(
            run_dir, manifest, np.zeros(0, dtype=np.int64), NOMINAL_FS_HZ,
            np.zeros((0, 12)), np.zeros((0, 12)),
            np.zeros(0, dtype=bool), np.zeros(0, dtype=bool),
            empty, empty, empty, np.zeros(0, dtype=bool), empty, [], [], False,
        )

    fs_hz = float(device.get("poll_hz") or NOMINAL_FS_HZ)
    dt_us = 1e6 / fs_hz
    n_steps = int(math.floor((last_us - first_us) / dt_us)) + 1
    t_us = np.round(first_us + np.arange(n_steps, dtype=np.float64) * dt_us).astype(np.int64)
    t_s_abs = t_us / 1e6

    left_arr = np.asarray(left_v, dtype=np.float64) if left_v else np.zeros((0, 6))
    right_arr = np.asarray(right_v, dtype=np.float64) if right_v else np.zeros((0, 6))
    left_calibrated = False
    right_calibrated = False
    if isinstance(calibration, dict):
        if isinstance(calibration.get("left"), dict) and len(left_arr):
            left_arr = _apply_calibration_matrix(left_arr, calibration["left"])
            left_calibrated = True
        if isinstance(calibration.get("right"), dict) and len(right_arr):
            right_arr = _apply_calibration_matrix(right_arr, calibration["right"])
            right_calibrated = True
    calibrated = (
        (left_calibrated or right_calibrated) and
        (not len(left_arr) or left_calibrated) and
        (not len(right_arr) or right_calibrated)
    )

    left_interp, left_valid = _interp_stream(
        t_s_abs, np.asarray(left_t, dtype=np.float64), left_arr, MAX_IMU_GAP_S
    )
    right_interp, right_valid = _interp_stream(
        t_s_abs, np.asarray(right_t, dtype=np.float64), right_arr, MAX_IMU_GAP_S
    )
    raw_imu = np.hstack([left_interp, right_interp])
    filt_imu = causal_bandpass(raw_imu, fs_hz=fs_hz)

    gps_arr = np.asarray(gps_v, dtype=np.float64) if gps_v else np.zeros((0, 3))
    gps_interp, gps_valid = _interp_stream(
        t_s_abs, np.asarray(gps_t, dtype=np.float64), gps_arr, MAX_GPS_GAP_S
    )
    gps_lat = gps_interp[:, 0]
    gps_lon = gps_interp[:, 1]
    speed_kmh = np.where(gps_valid, np.maximum(0.0, gps_interp[:, 2]), 0.0)

    # Cumulative travel distance s(t) via trapezoidal integration (Eq. 2.7).
    speed_ms = speed_kmh / 3.6
    dt = 1.0 / fs_hz
    ds = np.zeros(len(t_us), dtype=np.float64)
    if len(t_us) > 1:
        ds[1:] = 0.5 * (speed_ms[1:] + speed_ms[:-1]) * dt
    distance_m = np.cumsum(ds)

    points, sections = resolve_annotations(run_dir / "annotations.csv", int(t_us[-1]))
    return RunData(
        run_dir, manifest, t_us, fs_hz, raw_imu, filt_imu,
        left_valid, right_valid, speed_kmh, gps_lat, gps_lon, gps_valid,
        distance_m, points, sections, calibrated,
        left_calibrated=left_calibrated, right_calibrated=right_calibrated,
    )


def snap_to_impact_peak(run: RunData, center_us: int, radius_s: float = PEAK_SEARCH_RADIUS_S) -> int:
    """Find the dominant vertical acceleration energy peak within +-radius_s of center_us."""
    if len(run.t_us) == 0:
        return center_us
    lo = run.time_to_index(center_us - int(radius_s * 1e6))
    hi = run.time_to_index(center_us + int(radius_s * 1e6))
    if hi <= lo:
        return int(run.t_us[lo])
    # Combined vertical acceleration energy across Left (col 2) and Right (col 8) filtered az.
    az_energy = np.abs(run.filt_imu[lo:hi + 1, 2]) + np.abs(run.filt_imu[lo:hi + 1, 8])
    # Short 30 ms boxcar smooth so single-sample spikes don't beat the true wheel impact.
    k = max(1, int(round(0.03 * run.fs_hz)))
    if k > 1 and len(az_energy) >= k:
        kernel = np.ones(k, dtype=np.float64) / k
        az_energy = np.convolve(az_energy, kernel, mode="same")
    best_offset = int(np.argmax(az_energy))
    return int(run.t_us[lo + best_offset])


def _window_stats(run: RunData, start_idx: int, end_idx: int) -> dict:
    s = max(0, min(len(run.t_us) - 1, start_idx))
    e = max(s, min(len(run.t_us) - 1, end_idx))
    sl = slice(s, e + 1)
    valid_gps = run.gps_valid[sl]
    if np.any(valid_gps):
        speeds = run.speed_kmh[sl][valid_gps]
        mean_spd = float(np.mean(speeds))
        min_spd = float(np.min(speeds))
        max_spd = float(np.max(speeds))
        mid_idx = (s + e) // 2
        if run.gps_valid[mid_idx]:
            lat, lon = float(run.gps_lat[mid_idx]), float(run.gps_lon[mid_idx])
        else:
            lat = float(np.mean(run.gps_lat[sl][valid_gps]))
            lon = float(np.mean(run.gps_lon[sl][valid_gps]))
        gps_ok = bool(np.mean(valid_gps) >= 0.8)
    else:
        mean_spd = min_spd = max_spd = None
        lat = lon = None
        gps_ok = False

    left_ok = bool(np.all(run.left_valid[sl]))
    right_ok = bool(np.all(run.right_valid[sl]))
    peak_az = float(np.max(np.maximum(np.abs(run.filt_imu[sl, 2]), np.abs(run.filt_imu[sl, 8]))))
    flags = []
    if not (left_ok and right_ok):
        flags.append("imu_dropout")
    band = speed_band_for(mean_spd)
    if not gps_ok:
        flags.append("no_gps")
    elif band == "out_of_range":
        flags.append("speed_out_of_range")
    if not run.calibrated:
        flags.append("uncalibrated")
    return {
        "mean_speed_kmh": round(mean_spd, 3) if mean_spd is not None else None,
        "min_speed_kmh": round(min_spd, 3) if min_spd is not None else None,
        "max_speed_kmh": round(max_spd, 3) if max_spd is not None else None,
        "speed_band": band,
        "latitude": round(lat, 7) if lat is not None else None,
        "longitude": round(lon, 7) if lon is not None else None,
        "peak_az_g": round(peak_az, 3),
        "left_ok": left_ok,
        "right_ok": right_ok,
        "flags": flags,
    }


def make_window_record(run: RunData, domain: str, label: str, start_us: int, end_us: int, *,
                       source_kind: str, source_key: str, encounter_id: str = "",
                       condition_id: str = "", marker_us: int | None = None,
                       route_group: str = "", status: str = "pending") -> dict:
    s_idx = run.time_to_index(start_us)
    e_idx = run.time_to_index(end_us)
    start_us = int(run.t_us[s_idx])
    end_us = int(run.t_us[e_idx])
    center_us = (start_us + end_us) // 2
    stats = _window_stats(run, s_idx, e_idx)
    return {
        "window_id": make_window_id(run.run_id, domain, start_us, end_us),
        "run_id": run.run_id,
        "run_name": run.path.name,
        "domain": domain,
        "label": label,
        "status": status,
        "source_kind": source_kind,
        "source_key": source_key,
        "encounter_id": encounter_id,
        "condition_id": condition_id,
        "route_group": route_group,
        "marker_us": marker_us,
        "start_us": start_us,
        "end_us": end_us,
        "center_us": center_us,
        "start_s": round((start_us - int(run.t_us[0])) / 1e6, 4),
        "end_s": round((end_us - int(run.t_us[0])) / 1e6, 4),
        "start_m": round(float(run.distance_m[s_idx]), 3),
        "end_m": round(float(run.distance_m[e_idx]), 3),
        **stats,
    }


def bounds_for_center(run: RunData, domain: str, center_us: int) -> tuple[int, int] | None:
    """Compute exact (start_us, end_us) for a Spatial (3.2 m) or Timed (0.64 s) window around center_us."""
    if len(run.t_us) < 2:
        return None
    t_min, t_max = int(run.t_us[0]), int(run.t_us[-1])
    if domain == "timed":
        half = int(round(0.5 * TIMED_WINDOW_S * 1e6))
        start_us = max(t_min, min(t_max - 2 * half, center_us - half))
        end_us = min(t_max, start_us + 2 * half)
        if end_us - start_us < int(0.95 * TIMED_WINDOW_S * 1e6):
            return None
        return start_us, end_us
    # Spatial: 3.2 m centered on distance at center_us.
    c_idx = run.time_to_index(center_us)
    s_center = float(run.distance_m[c_idx])
    s_max = float(run.distance_m[-1])
    if s_max < SPATIAL_WINDOW_M:
        return None
    s_start = max(0.0, min(s_max - SPATIAL_WINDOW_M, s_center - 0.5 * SPATIAL_WINDOW_M))
    s_end = s_start + SPATIAL_WINDOW_M
    start_us = int(run.t_us[run.distance_to_index(s_start)])
    end_us = int(run.t_us[run.distance_to_index(s_end)])
    if end_us <= start_us:
        return None
    return start_us, end_us


def generate_candidate_windows(run: RunData, domain: str, *,
                               snap_points: bool = True,
                               route_group: str = "") -> list[dict]:
    """Auto-generate candidate windows for either 'spatial' (3.2 m) or 'timed' (0.64 s)."""
    if len(run.t_us) < 2:
        return []
    windows: list[dict] = []
    point_intervals: list[tuple[int, int]] = []

    # 1. Point encounters (pothole, speed_bump) — highest precedence.
    for pt in run.points:
        center = snap_to_impact_peak(run, pt["device_us"]) if snap_points else pt["device_us"]
        bounds = bounds_for_center(run, domain, center)
        if bounds is None:
            continue
        start_us, end_us = bounds
        point_intervals.append((start_us, end_us))
        windows.append(make_window_record(
            run, domain, pt["label"], start_us, end_us,
            source_kind="point",
            source_key=f"point:{pt['encounter_id']}",
            encounter_id=pt["encounter_id"],
            condition_id=pt.get("condition_id", ""),
            marker_us=pt["device_us"],
            route_group=route_group,
        ))

    def overlaps_point(s_us: int, e_us: int) -> bool:
        return any(s_us < pe and e_us > ps for ps, pe in point_intervals)

    # 2. Sustained sections (normal, bad_road) tiled with 50% overlap.
    for sec in run.sections:
        if domain == "timed":
            win_us = int(round(TIMED_WINDOW_S * 1e6))
            stride_us = int(round(TIMED_STRIDE_S * 1e6))
            cur = sec["start_us"]
            tile_idx = 0
            while cur + win_us <= sec["end_us"]:
                s_us, e_us = cur, cur + win_us
                cur += stride_us
                tile_idx += 1
                if overlaps_point(s_us, e_us):
                    continue
                windows.append(make_window_record(
                    run, domain, sec["label"], s_us, e_us,
                    source_kind="section",
                    source_key=f"section:{sec['encounter_id']}:{tile_idx}",
                    encounter_id=sec["encounter_id"],
                    condition_id=sec.get("condition_id", ""),
                    route_group=route_group,
                ))
        else:
            s_start = float(run.distance_m[run.time_to_index(sec["start_us"])])
            s_end = float(run.distance_m[run.time_to_index(sec["end_us"])])
            cur_m = s_start
            tile_idx = 0
            while cur_m + SPATIAL_WINDOW_M <= s_end + 1e-6:
                i0 = run.distance_to_index(cur_m)
                i1 = run.distance_to_index(cur_m + SPATIAL_WINDOW_M)
                cur_m += SPATIAL_STRIDE_M
                tile_idx += 1
                if i1 <= i0:
                    continue
                s_us, e_us = int(run.t_us[i0]), int(run.t_us[i1])
                if overlaps_point(s_us, e_us):
                    continue
                windows.append(make_window_record(
                    run, domain, sec["label"], s_us, e_us,
                    source_kind="section",
                    source_key=f"section:{sec['encounter_id']}:{tile_idx}",
                    encounter_id=sec["encounter_id"],
                    condition_id=sec.get("condition_id", ""),
                    route_group=route_group,
                ))

    windows.sort(key=lambda w: (w["start_us"], -PRECEDENCE.get(w["label"], 0)))
    # Deduplicate any identical window_id produced by overlapping annotations.
    seen: set[str] = set()
    unique: list[dict] = []
    for win in windows:
        if win["window_id"] not in seen:
            seen.add(win["window_id"])
            unique.append(win)
    return unique


def extract_tensor_64x13(run: RunData, window: dict, *, use_filtered: bool = False) -> np.ndarray:
    """Extract a (64, 13) float32 tensor: 12 IMU channels (L then R) + speed_kmh.

    When use_filtered=False (default for export), returns raw unfiltered physical
    units (g, deg/s, km/h) with no software HPF/LPF applied.
    """
    s_idx = run.time_to_index(window["start_us"])
    e_idx = run.time_to_index(window["end_us"])
    if e_idx <= s_idx:
        return np.zeros((WINDOW_POINTS, 13), dtype=np.float32)

    imu_src = run.filt_imu if use_filtered else run.raw_imu
    seg_imu = imu_src[s_idx:e_idx + 1]
    seg_spd = run.speed_kmh[s_idx:e_idx + 1]
    domain = window["domain"]

    if domain == "timed":
        seg_t = run.t_us[s_idx:e_idx + 1].astype(np.float64)
        grid_t = np.linspace(float(window["start_us"]), float(window["end_us"]),
                             WINDOW_POINTS, endpoint=False)
        out = np.zeros((WINDOW_POINTS, 13), dtype=np.float32)
        for ch in range(12):
            out[:, ch] = np.interp(grid_t, seg_t, seg_imu[:, ch])
        out[:, 12] = np.interp(grid_t, seg_t, seg_spd)
        return out

    # Spatial (Model B): apply speed-dependent anti-aliasing only when use_filtered=True.
    if use_filtered:
        mean_v_ms = float(np.mean(seg_spd)) / 3.6
        if mean_v_ms > 0.1:
            spatial_nyquist = 10.0 * mean_v_ms
            if spatial_nyquist < LPF_CUTOFF_HZ:
                seg_imu = _causal_lpf_1d(seg_imu, run.fs_hz, 0.85 * spatial_nyquist)
    seg_d = run.distance_m[s_idx:e_idx + 1]
    d0 = float(seg_d[0])
    grid_d = d0 + np.arange(WINDOW_POINTS, dtype=np.float64) * SPATIAL_STEP_M
    # Ensure strictly monotonic distance coordinates for np.interp.
    keep = np.concatenate(([True], np.diff(seg_d) > 0))
    if np.count_nonzero(keep) < 2:
        # Degenerate zero-speed segment fallback: uniform index spacing.
        seg_d_mono = np.linspace(d0, d0 + SPATIAL_WINDOW_M, len(seg_d))
        seg_imu_mono = seg_imu
        seg_spd_mono = seg_spd
    else:
        seg_d_mono = seg_d[keep]
        seg_imu_mono = seg_imu[keep]
        seg_spd_mono = seg_spd[keep]

    out = np.zeros((WINDOW_POINTS, 13), dtype=np.float32)
    for ch in range(12):
        out[:, ch] = np.interp(grid_d, seg_d_mono, seg_imu_mono[:, ch])
    out[:, 12] = np.interp(grid_d, seg_d_mono, seg_spd_mono)
    return out


def save_review(run_dir: Path, run_id: str, route_group: str,
                spatial_windows: list[dict], timed_windows: list[dict]) -> Path:
    """Save non-destructive review.json inside run_dir atomically."""
    payload = {
        "schema": 1,
        "run_id": run_id,
        "updated_host_utc": utc_now(),
        "route_group": route_group,
        "spatial_windows": spatial_windows,
        "timed_windows": timed_windows,
    }
    target = Path(run_dir) / REVIEW_FILENAME
    tmp = Path(run_dir) / f"{REVIEW_FILENAME}.tmp"
    with tmp.open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2, allow_nan=False)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, target)
    return target


def load_review(run_dir: Path) -> dict | None:
    path = Path(run_dir) / REVIEW_FILENAME
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and data.get("schema") == 1:
            return data
    except (OSError, ValueError):
        return None
    return None


def quota_matrix(windows: list[dict], *, approved_only: bool = True) -> dict[str, dict[str, int]]:
    """Return 4 classes x (5 speed bands + out_of_range + no_gps + total) counts."""
    cols = [b[0] for b in SPEED_BANDS] + ["out_of_range", "no_gps", "total"]
    table = {cls: {c: 0 for c in cols} for cls in CLASSES}
    seen: set[str] = set()
    for w in windows:
        if approved_only and w.get("status") != "approved":
            continue
        wid = w.get("window_id")
        if wid in seen:
            continue
        seen.add(wid)
        cls = w.get("label")
        if cls not in table:
            continue
        band = w.get("speed_band") or speed_band_for(w.get("mean_speed_kmh"))
        if band not in table[cls]:
            band = "out_of_range"
        table[cls][band] += 1
        table[cls]["total"] += 1
    return table


def export_dataset(runs_root: Path, export_dir: Path, *,
                   include_runs: set[str] | list[str] | None = None,
                   include_out_of_range_speed: bool = False,
                   include_imu_dropout: bool = False) -> dict:
    """Export all approved Spatial & Timed windows across selected reviewed runs with strict ID deduplication."""
    runs_root = Path(runs_root)
    export_dir = Path(export_dir)
    export_dir.mkdir(parents=True, exist_ok=True)
    allowed_runs = set(include_runs) if include_runs is not None else None

    summary = {
        "schema": 1,
        "exported_host_utc": utc_now(),
        "signal_mode": "raw_unfiltered",
        "filtered": False,
        "runs_root": str(runs_root.resolve()),
        "source_runs": [],
        "domains": {},
    }

    for domain in ("spatial", "timed"):
        key = f"{domain}_windows"
        seen_ids: set[str] = set()
        tensors: list[np.ndarray] = []
        labels: list[int] = []
        meta_rows: list[dict] = []
        duplicates_skipped = 0
        filtered_out = 0

        for run_dir in discover_runs(runs_root):
            if allowed_runs is not None and run_dir.name not in allowed_runs:
                continue
            review = load_review(run_dir)
            if not review:
                continue
            approved = [w for w in review.get(key, []) if w.get("status") == "approved"]
            if not approved:
                continue
            run = load_run(run_dir)
            if run_dir.name not in summary["source_runs"]:
                summary["source_runs"].append(run_dir.name)
            for w in approved:
                flags = set(w.get("flags") or ())
                if not run.calibrated:
                    flags.add("uncalibrated")
                else:
                    flags.discard("uncalibrated")
                if not include_imu_dropout and "imu_dropout" in flags:
                    filtered_out += 1
                    continue
                if not include_out_of_range_speed and ("speed_out_of_range" in flags or "no_gps" in flags):
                    filtered_out += 1
                    continue
                wid = make_window_id(run.run_id, domain, int(w["start_us"]), int(w["end_us"]))
                if wid in seen_ids:
                    duplicates_skipped += 1
                    continue
                seen_ids.add(wid)
                tensor = extract_tensor_64x13(run, w, use_filtered=False)
                tensors.append(tensor)
                labels.append(CLASS_TO_INDEX[w["label"]])
                meta_rows.append({
                    "window_id": wid,
                    "run_id": run.run_id,
                    "run_name": run.path.name,
                    "domain": domain,
                    "label": w["label"],
                    "label_index": CLASS_TO_INDEX[w["label"]],
                    "encounter_id": w.get("encounter_id", ""),
                    "condition_id": w.get("condition_id", ""),
                    "route_group": w.get("route_group") or review.get("route_group", ""),
                    "start_us": w["start_us"],
                    "end_us": w["end_us"],
                    "center_us": w["center_us"],
                    "mean_speed_kmh": w.get("mean_speed_kmh", ""),
                    "min_speed_kmh": w.get("min_speed_kmh", ""),
                    "max_speed_kmh": w.get("max_speed_kmh", ""),
                    "speed_band": w.get("speed_band", ""),
                    "latitude": w.get("latitude", ""),
                    "longitude": w.get("longitude", ""),
                    "peak_az_g": w.get("peak_az_g", ""),
                    "calibrated": int(run.calibrated),
                    "flags": ";".join(sorted(flags)),
                })

        x_arr = np.stack(tensors, axis=0) if tensors else np.zeros((0, WINDOW_POINTS, 13), dtype=np.float32)
        y_arr = np.asarray(labels, dtype=np.int64)
        ids_arr = np.asarray([r["window_id"] for r in meta_rows], dtype=str)
        npz_path = export_dir / f"{domain}_windows.npz"
        np.savez_compressed(
            npz_path, X=x_arr, y=y_arr, window_ids=ids_arr,
            classes=np.asarray(CLASSES, dtype=str),
            channels=np.asarray(CHANNEL_NAMES, dtype=str),
            filtered=np.asarray(False),
        )

        csv_path = export_dir / f"{domain}_metadata.csv"
        fields = [
            "window_id", "run_id", "run_name", "domain", "label", "label_index",
            "encounter_id", "condition_id", "route_group", "start_us", "end_us", "center_us",
            "mean_speed_kmh", "min_speed_kmh", "max_speed_kmh", "speed_band",
            "latitude", "longitude", "peak_az_g", "calibrated", "flags",
        ]
        with csv_path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields)
            writer.writeheader()
            writer.writerows(meta_rows)

        summary["domains"][domain] = {
            "count": int(x_arr.shape[0]),
            "shape": list(x_arr.shape),
            "uncalibrated_count": sum(1 for r in meta_rows if r["calibrated"] == 0),
            "duplicates_skipped": duplicates_skipped,
            "filtered_out": filtered_out,
            "quota_matrix": quota_matrix(meta_rows, approved_only=False),
            "sha256": {
                npz_path.name: _file_sha256(npz_path),
                csv_path.name: _file_sha256(csv_path),
            },
        }

    summary_path = export_dir / "dataset_summary.json"
    summary_path.write_text(json.dumps(summary, indent=2, allow_nan=False), encoding="utf-8")
    return summary


def run_summary_entry(run_dir: Path) -> dict:
    """Lightweight metadata for one run folder without loading recording.csv."""
    run_dir = Path(run_dir)
    manifest = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    started = manifest.get("started_host_utc") or ""
    survey_day = started[:10] if len(started) >= 10 and started[4] == "-" else "unknown"
    review = load_review(run_dir)
    sp_app = sum(1 for w in (review.get("spatial_windows") or []) if w.get("status") == "approved") if review else 0
    tm_app = sum(1 for w in (review.get("timed_windows") or []) if w.get("status") == "approved") if review else 0
    return {
        "run_name": run_dir.name,
        "display_name": manifest.get("name") or run_dir.name,
        "run_id": manifest.get("run_id") or run_dir.name,
        "survey_day": survey_day,
        "duration_s": float((manifest.get("quality") or {}).get("duration_s") or 0.0),
        "calibrated": bool(manifest.get("calibration")),
        "has_review": review is not None,
        "spatial_approved": sp_app,
        "timed_approved": tm_app,
    }


def load_excluded_runs(runs_root: Path) -> set[str]:
    path = Path(runs_root) / SELECTION_FILENAME
    if not path.is_file():
        return set()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("excluded_runs"), list):
            return {str(name) for name in data["excluded_runs"]}
    except (OSError, ValueError):
        pass
    return set()


def save_excluded_runs(runs_root: Path, excluded: set[str] | list[str]) -> Path:
    runs_root = Path(runs_root)
    runs_root.mkdir(parents=True, exist_ok=True)
    target = runs_root / SELECTION_FILENAME
    tmp = runs_root / f"{SELECTION_FILENAME}.tmp"
    payload = {"schema": 1, "updated_host_utc": utc_now(), "excluded_runs": sorted(set(excluded))}
    with tmp.open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2, allow_nan=False)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, target)
    return target


def condition_breakdown(runs_root: Path, domain: str, *,
                        include_runs: set[str] | list[str] | None = None,
                        approved_only: bool = True,
                        in_memory_reviews: dict[str, dict] | None = None) -> list[dict]:
    """Group windows by (condition_id, label) across selected runs with speed-band counts."""
    allowed = set(include_runs) if include_runs is not None else None
    key = f"{domain}_windows"
    band_cols = [b[0] for b in SPEED_BANDS] + ["out_of_range", "no_gps"]
    groups: dict[tuple[str, str], dict] = {}
    seen_ids: set[str] = set()

    for run_dir in discover_runs(runs_root):
        if allowed is not None and run_dir.name not in allowed:
            continue
        info = run_summary_entry(run_dir)
        review = (in_memory_reviews or {}).get(run_dir.name)
        if review is None:
            review = load_review(run_dir)
        if not review:
            continue
        for w in review.get(key) or []:
            if approved_only and w.get("status") != "approved":
                continue
            wid = w.get("window_id")
            if wid in seen_ids:
                continue
            seen_ids.add(wid)
            cond = (w.get("condition_id") or "").strip()
            cls = w.get("label") or "unknown"
            gkey = (cond, cls)
            if gkey not in groups:
                groups[gkey] = {
                    "condition_id": cond,
                    "display_condition": cond or "(unassigned)",
                    "label": cls,
                    "days": set(),
                    "runs": set(),
                    "bands": {b: 0 for b in band_cols},
                    "total": 0,
                }
            g = groups[gkey]
            g["days"].add(info["survey_day"])
            g["runs"].add(run_dir.name)
            band = w.get("speed_band") or speed_band_for(w.get("mean_speed_kmh"))
            if band not in g["bands"]:
                band = "out_of_range"
            g["bands"][band] += 1
            g["total"] += 1

    result = []
    for g in groups.values():
        result.append({
            "condition_id": g["condition_id"],
            "display_condition": g["display_condition"],
            "label": g["label"],
            "days": sorted(g["days"]),
            "runs": sorted(g["runs"]),
            "bands": g["bands"],
            "total": g["total"],
        })
    result.sort(key=lambda item: (item["condition_id"] == "", item["label"], item["condition_id"]))
    return result


def rename_condition(runs_root: Path, old_condition_id: str, new_condition_id: str, *,
                     label_filter: str | None = None,
                     include_runs: set[str] | list[str] | None = None) -> dict:
    """Rename a road condition_id across Spatial & Timed windows in selected runs' review.json files."""
    old_clean = "" if old_condition_id == "(unassigned)" else (old_condition_id or "").strip()
    new_clean = (new_condition_id or "").strip()
    allowed = set(include_runs) if include_runs is not None else None
    runs_updated = 0
    windows_updated = 0
    touched_runs: list[str] = []

    for run_dir in discover_runs(runs_root):
        if allowed is not None and run_dir.name not in allowed:
            continue
        review = load_review(run_dir)
        if not review:
            continue
        changed = False
        for key in ("spatial_windows", "timed_windows"):
            for w in review.get(key) or []:
                cur = (w.get("condition_id") or "").strip()
                if cur != old_clean:
                    continue
                if label_filter and w.get("label") != label_filter:
                    continue
                if cur != new_clean:
                    w["condition_id"] = new_clean
                    windows_updated += 1
                    changed = True
        if changed:
            save_review(
                run_dir,
                review.get("run_id") or run_dir.name,
                review.get("route_group", ""),
                review.get("spatial_windows") or [],
                review.get("timed_windows") or [],
            )
            runs_updated += 1
            touched_runs.append(run_dir.name)
    return {
        "runs_updated": runs_updated,
        "windows_updated": windows_updated,
        "touched_runs": touched_runs,
    }


def list_survey_windows(runs_root: Path, domain: str, *,
                        include_runs: set[str] | list[str] | None = None,
                        class_filter: str | None = None,
                        band_filter: str | None = None,
                        approved_only: bool = True,
                        in_memory_reviews: dict[str, dict] | None = None) -> list[dict]:
    """Return individual windows across selected runs for Survey & Conditions drill-down."""
    allowed = set(include_runs) if include_runs is not None else None
    key = f"{domain}_windows"
    rows: list[dict] = []
    seen_ids: set[str] = set()

    for run_dir in discover_runs(runs_root):
        if allowed is not None and run_dir.name not in allowed:
            continue
        info = run_summary_entry(run_dir)
        review = (in_memory_reviews or {}).get(run_dir.name)
        if review is None:
            review = load_review(run_dir)
        if not review:
            continue
        for w in review.get(key) or []:
            if approved_only and w.get("status") != "approved":
                continue
            wid = w.get("window_id")
            if wid in seen_ids:
                continue
            seen_ids.add(wid)
            if class_filter and class_filter != "all" and w.get("label") != class_filter:
                continue
            band = w.get("speed_band") or speed_band_for(w.get("mean_speed_kmh"))
            if band_filter and band_filter != "All bands" and band != band_filter:
                continue
            rows.append({
                **w,
                "run_name": run_dir.name,
                "display_run_name": info["display_name"],
                "survey_day": info["survey_day"],
                "speed_band": band,
            })

    rows.sort(key=lambda item: (item["survey_day"], item["run_name"], item.get("start_us", 0)))
    return rows
