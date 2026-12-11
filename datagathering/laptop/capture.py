"""Acquisition state, run storage, and serial worker for the desktop recorder."""
from collections import deque
import copy
import csv
import hashlib
import json
import math
import os
from pathlib import Path
import queue
import re
import threading
import time
import uuid

from calibration import CALIBRATION_SECONDS, corrected_values, stationary_result, stationary_report
from telemetry import SAMPLE_FIELDS, parse_gga, parse_rmc, parse_sample, utc_now

DEFAULT_OUTPUT = Path(__file__).resolve().parents[1] / "datasets" / "runs"
BASELINE_CACHE_NAME = "last_baseline.json"
BASELINE_CSV_NAME = "last_baseline.csv"
GPS_MAX_AGE_S = 1.0
STATIONARY_SPEED_KMH = 2.0
GPS_FIELDS = ["gps_observation_id", "gps_device_rx_us", "gps_utc", "gps_valid",
              "gps_age_ms", "latitude", "longitude", "speed_kmh"]
ANNOTATION_FIELDS = ["marker_id", "action", "encounter_id", "condition_id", "class",
                     "device_us", "requested_host_utc", "ack_host_utc", "undo_of",
                     *GPS_FIELDS]


def file_hash(path):
    with Path(path).open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def validate_device(device):
    if (not isinstance(device, dict) or device.get("schema") != 2 or
            device.get("firmware") != "tracksense-capture-2"):
        raise RuntimeError("Unsupported device protocol; upload TrackSenseCapture firmware")
    if device.get("sensors_ready") is not True:
        raise RuntimeError("At least one IMU must initialize; check power, wiring and addresses")
    if not isinstance(device.get("boot_id"), str) or not device["boot_id"]:
        raise RuntimeError("Device INFO is missing its boot identifier")
    for key in ("poll_hz", "accel_lsb_per_g", "gyro_lsb_per_dps"):
        value = device.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
            raise RuntimeError(f"Invalid firmware scale/rate: {key}")


def next_run_number(root):
    numbers = [int(match[1]) for p in Path(root).glob("run_*")
               if (match := re.fullmatch(r"run_(\d+)", p.name))]
    return max(numbers, default=0) + 1


def _existing_run_names(root):
    root = Path(root)
    if not root.is_dir():
        return [], None
    runs = sorted(
        ((int(match[1]), p) for p in root.glob("run_*")
         if p.is_dir() and (match := re.fullmatch(r"run_(\d+)", p.name))),
        key=lambda item: item[0],
    )
    names = []
    for _, run_dir in runs:
        manifest_path = run_dir / "run.json"
        if not manifest_path.is_file():
            continue
        try:
            name = (json.loads(manifest_path.read_text(encoding="utf-8")).get("name") or "").strip()
            if name:
                names.append(name)
        except (OSError, ValueError, TypeError):
            continue
    return names, (names[-1] if names else None)


def deduplicate_run_name(root, desired_name):
    """Ensure desired_name does not duplicate an existing run name (appending -1, -2, ...)."""
    name = (desired_name or "").strip()
    if not name:
        return f"Run {next_run_number(root)}"
    existing, _ = _existing_run_names(root)
    existing_lower = {n.lower() for n in existing}
    if name.lower() not in existing_lower:
        return name
    return next_suggested_run_name(root, name)


def next_suggested_run_name(root, previous_name=None):
    """Suggest the next run name, remembering the previous base name and auto-incrementing."""
    existing, latest = _existing_run_names(root)
    existing_lower = {n.lower() for n in existing}
    base = (previous_name if previous_name is not None else latest or "").strip()
    if not base:
        return f"Run {next_run_number(root)}"
    match = re.fullmatch(r"(.*?)([-\s_]+)(\d+)", base)
    if match:
        stem, sep, num = match.group(1), match.group(2), int(match.group(3))
        candidate_num = num + 1
        while f"{stem}{sep}{candidate_num}".lower() in existing_lower:
            candidate_num += 1
        return f"{stem}{sep}{candidate_num}"
    match_tight = re.fullmatch(r"(.*?)(\d+)", base)
    if match_tight and match_tight.group(1):
        stem, num = match_tight.group(1), int(match_tight.group(2))
        candidate_num = num + 1
        while f"{stem}{candidate_num}".lower() in existing_lower:
            candidate_num += 1
        return f"{stem}{candidate_num}"
    candidate_num = 1
    while f"{base}-{candidate_num}".lower() in existing_lower:
        candidate_num += 1
    return f"{base}-{candidate_num}"


def _valid_saved_calibration(calibration):
    if not isinstance(calibration, dict):
        return False
    sides = [side for side in ("left", "right") if isinstance(calibration.get(side), dict)]
    if not sides:
        return False
    for side in sides:
        entry = calibration[side]
        bias = entry.get("gyro_bias_dps")
        rot = entry.get("rotation_sensor_to_level")
        if (not isinstance(bias, list) or len(bias) != 3 or
                not isinstance(rot, list) or len(rot) != 3 or
                any(not isinstance(r, list) or len(r) != 3 for r in rot)):
            return False
    return True


def _load_baseline_csv(path):
    if not path.is_file():
        return []
    rows = []
    with path.open("r", newline="", encoding="utf-8") as handle:
        reader = csv.reader(handle)
        header = next(reader, None)
        if header != SAMPLE_FIELDS:
            return []
        for raw in reader:
            if len(raw) != len(SAMPLE_FIELDS):
                return []
            rows.append(["" if cell == "" else int(cell) for cell in raw])
    return rows


def save_last_baseline(root, device, calibration, report=None, baseline=None):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema": 1,
        "saved_host_utc": utc_now(),
        "device": copy.deepcopy(device),
        "calibration": copy.deepcopy(calibration),
        "report": copy.deepcopy(report),
    }
    tmp_json = root / f"{BASELINE_CACHE_NAME}.tmp"
    with tmp_json.open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2, allow_nan=False)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp_json, root / BASELINE_CACHE_NAME)
    if baseline is not None:
        tmp_csv = root / f"{BASELINE_CSV_NAME}.tmp"
        with tmp_csv.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(SAMPLE_FIELDS)
            writer.writerows(baseline)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_csv, root / BASELINE_CSV_NAME)


def load_last_baseline(root):
    root = Path(root)
    cache = root / BASELINE_CACHE_NAME
    if cache.is_file():
        try:
            payload = json.loads(cache.read_text(encoding="utf-8"))
            if (isinstance(payload, dict) and isinstance(payload.get("device"), dict) and
                    _valid_saved_calibration(payload.get("calibration"))):
                return {
                    "device": payload["device"],
                    "calibration": payload["calibration"],
                    "report": payload.get("report"),
                    "baseline": _load_baseline_csv(root / BASELINE_CSV_NAME),
                    "source": BASELINE_CACHE_NAME,
                }
        except (OSError, ValueError, TypeError):
            pass
    # Fallback: recover the most recent calibrated run's profile if no cache file exists yet.
    runs = sorted(
        ((int(match[1]), p) for p in root.glob("run_*")
         if p.is_dir() and (match := re.fullmatch(r"run_(\d+)", p.name))),
        reverse=True,
    )
    for _, run_dir in runs:
        manifest_path = run_dir / "run.json"
        if not manifest_path.is_file():
            continue
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            if (isinstance(manifest, dict) and isinstance(manifest.get("device"), dict) and
                    _valid_saved_calibration(manifest.get("calibration"))):
                return {
                    "device": manifest["device"],
                    "calibration": manifest["calibration"],
                    "report": None,
                    "baseline": _load_baseline_csv(run_dir / "raw" / "calibration.csv"),
                    "source": run_dir.name,
                }
        except (OSError, ValueError, TypeError):
            continue
    return None


def saved_baseline_summary(root):
    saved = load_last_baseline(root)
    if not saved:
        return None
    cal = saved["calibration"]
    return {
        "sides": [side for side in ("left", "right") if side in cal],
        "captured_host_utc": cal.get("original_captured_host_utc") or cal.get("captured_host_utc"),
        "source": saved["source"],
    }


class RunWriter:
    def __init__(self, root, name, notes, device, calibration, baseline, *,
                 capture_options=None, active_imus_at_start=None, gps_ready_at_start=None):
        root = Path(root)
        root.mkdir(parents=True, exist_ok=True)
        number = next_run_number(root)
        while True:
            self.path = root / f"run_{number:03d}"
            try:
                self.path.mkdir()
                break
            except FileExistsError:
                number += 1
        self.files = {}
        self.writers = {}
        self.count = self.gaps = self.bad = self.near_rail = self.rejected = 0
        self.gps_rows = self.gps_valid_rows = self.rows_with_gps = 0
        self.first = self.last = self.first_rmc = self.last_rmc = None
        self.side_count = [0, 0]
        self.side_first = [None, None]
        self.side_last = [None, None]
        self.max_fifo_bytes = [0, 0]
        self.closed = False
        options = dict(capture_options) if capture_options is not None else {
            "allow_no_gps": False, "allow_partial_imu": False, "allow_uncalibrated": False,
        }
        self.manifest = {"schema": 3, "run_id": uuid.uuid4().hex,
                         "name": name.strip() or f"Run {number}", "notes": notes,
                         "status": "recording", "started_host_utc": utc_now(),
                         "device": copy.deepcopy(device), "calibration": copy.deepcopy(calibration),
                         "capture_options": options,
                         "active_imus_at_start": (list(active_imus_at_start)
                                                  if active_imus_at_start is not None
                                                  else ["left", "right"]),
                         "gps_ready_at_start": (True if gps_ready_at_start is None
                                                else bool(gps_ready_at_start)),
                         "calibrated_at_start": calibration is not None,
                         "baseline_reused": bool(calibration and calibration.get("reused_from_previous", False)),
                         "gps_association": "latest RMC reception at or before left_us; max age 1 s",
                         "gps_start": None, "gps_end": None,
                         "requires_label_review": True,
                         "software_sha256": {p.name: file_hash(p) for p in Path(__file__).parent.glob("*.py")}}
        try:
            (self.path / "raw").mkdir()
            for name, fields in (
                ("recording.csv", SAMPLE_FIELDS + GPS_FIELDS),
                ("annotations.csv", ANNOTATION_FIELDS),
                ("raw/gnss.csv", ["observation_id", "device_rx_us", "gnss_utc", "valid",
                                  "latitude", "longitude", "speed_kmh"]),
            ):
                self.writers[name] = csv.writer(self.open(name, "x"))
                self.writers[name].writerow(fields)
            self.open("raw/serial.bin", "xb")
            self.open("raw/nmea.log", "x")
            self.open("raw/diagnostics.jsonl", "x")
            with (self.path / "raw/calibration.csv").open("x", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                writer.writerow(SAMPLE_FIELDS)
                writer.writerows(baseline)
                f.flush()
                os.fsync(f.fileno())
            self.save_manifest()
        except Exception:
            for f in self.files.values():
                f.close()
            raise

    def open(self, name, mode):
        kwargs = {} if "b" in mode else {"encoding": "utf-8", "newline": ""}
        self.files[name] = (self.path / name).open(mode, **kwargs)
        return self.files[name]

    def event(self, kind, **details):
        self.files["raw/diagnostics.jsonl"].write(json.dumps(
            {"host_utc": utc_now(), "kind": kind, **details}, allow_nan=False) + "\n")

    def sample(self, row, gps):
        if self.last:
            self.gaps += row[0] - self.last[0] - 1
        if self.first is None:
            self.first = row
        self.last = row
        self.count += 1
        self.bad += int(row[4] < 0 or row[5] < 0)
        for side in range(2):
            self.max_fifo_bytes[side] = max(self.max_fifo_bytes[side], row[20+side])
            if row[4+side] == 1:
                self.side_count[side] += 1
                if self.side_first[side] is None:
                    self.side_first[side] = row[1+side]
                self.side_last[side] = row[1+side]
        self.rows_with_gps += int(bool(gps[3]))
        self.near_rail += int(any(isinstance(x, int) and abs(x) >= 32700 for x in row[8:20]))
        self.writers["recording.csv"].writerow(row + gps)
        if gps[3]:
            position = dict(zip(GPS_FIELDS, gps))
            if self.manifest["gps_start"] is None:
                self.manifest["gps_start"] = position
            self.manifest["gps_end"] = position

    def gnss(self, observation):
        self.gps_rows += 1
        self.gps_valid_rows += observation["valid"]
        if self.first_rmc is None:
            self.first_rmc = observation["device_us"]
        self.last_rmc = observation["device_us"]
        self.writers["raw/gnss.csv"].writerow([
            observation[k] for k in ("id", "device_us", "utc", "valid", "lat", "lon", "speed")])

    def quality(self):
        duration = (self.last[1] - self.first[1])/1e6 if self.last else 0
        gps_duration = (self.last_rmc-self.first_rmc)/1e6 if self.gps_rows > 1 else 0
        per_side = {}
        for i, side in enumerate(("left", "right")):
            span = ((self.side_last[i]-self.side_first[i])/1e6
                    if self.side_count[i] > 1 else 0)
            per_side[f"{side}_samples"] = self.side_count[i]
            per_side[f"{side}_observed_hz"] = (self.side_count[i]-1)/span if span else None
            per_side[f"{side}_max_fifo_bytes"] = self.max_fifo_bytes[i]
        return {**per_side, "sample_rows": self.count, "duration_s": duration,
                "observed_row_hz": (self.count-1)/duration if duration else None,
                "sequence_gaps": self.gaps, "rows_with_bus_error": self.bad,
                "near_rail_rows": self.near_rail, "rejected_records": self.rejected,
                "gps_observations": self.gps_rows, "valid_gps_observations": self.gps_valid_rows,
                "observed_gps_hz": (self.gps_rows-1)/gps_duration if gps_duration else None,
                "sample_gps_coverage": self.rows_with_gps/self.count if self.count else 0,
                "queue_drops_during_run": self.last[6]-self.first[6] if self.last else 0,
                "acquisition_faults_during_run": self.last[7]-self.first[7] if self.last else 0}

    def save_manifest(self):
        self.manifest["quality"] = self.quality()
        self.manifest["last_sample_device_us"] = self.last[3] if self.last else None
        temporary = self.path / "run.json.tmp"
        with temporary.open("w", encoding="utf-8") as f:
            json.dump(self.manifest, f, indent=2, allow_nan=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temporary, self.path / "run.json")

    def flush(self):
        errors = []
        for name, f in self.files.items():
            try:
                f.flush()
                os.fsync(f.fileno())
            except OSError as exc:
                errors.append(f"{name}: {exc}")
        if errors:
            raise OSError("Could not flush: "+"; ".join(errors))
        self.save_manifest()

    def finish(self, status, reason, pending):
        if self.closed:
            return self.manifest
        self.manifest.update(status=status, reason=reason, ended_host_utc=utc_now(),
                             unacknowledged_markers=copy.deepcopy(pending))
        errors = []
        try:
            self.event("closed", status=status, reason=reason)
        except OSError as exc:
            errors.append(str(exc))
        try:
            self.flush()
        except OSError as exc:
            errors.append(str(exc))
        finally:
            for name, f in self.files.items():
                try:
                    f.close()
                except OSError as exc:
                    errors.append(f"{name}: {exc}")
            self.closed = True
        if errors:
            self.manifest.update(status="failed", finalization_errors=errors)
        try:
            self.manifest["sha256"] = {name: file_hash(self.path/name) for name in self.files}
            self.manifest["sha256"]["raw/calibration.csv"] = file_hash(self.path/"raw/calibration.csv")
            self.save_manifest()
        except OSError as exc:
            errors.append(str(exc))
        if errors:
            raise OSError("Run needs recovery: "+"; ".join(errors))
        return self.manifest


class Capture:
    """All state is owned by the acquisition thread, including calibration and disk I/O."""
    def __init__(self, output=DEFAULT_OUTPUT, *, allow_no_gps=False,
                 allow_partial_imu=False, allow_uncalibrated=False):
        self.output = Path(output)
        self.allow_no_gps = bool(allow_no_gps)
        self.allow_partial_imu = bool(allow_partial_imu)
        self.allow_uncalibrated = bool(allow_uncalibrated)
        self.device = self.last = None
        self.last_sample_host = 0.
        self.latest_sides = [None, None]
        self.latest_side_host = [0., 0.]
        self.gps = deque(maxlen=256)
        self.gps_sequence = 0
        self.gps_log = deque(maxlen=120)
        self.gps_log_seq = 0
        self.gps_nmea_count = 0
        self.gps_error_count = 0
        self.last_nmea_host = 0.
        self.last_gps_error_host = 0.
        self.gps_satellites = None
        self.gps_fix_quality = None
        self.last_gga_host = 0.
        self.recent = deque(maxlen=3200)
        self.baseline = []
        self.calibration = None
        self.calibration_report = None
        self.calibration_sides = ()
        self.preview_enabled = False
        self.preview_rows = deque(maxlen=1024)
        self.preview_epoch = 0
        self.calibrating = False
        self.confirmed = False
        self.calibration_message = "Park level, engine off, align forward axes, then Calibrate."
        self.run = None
        self.pending = {}
        self.pending_requests = {}
        self.outgoing = deque()
        self.active_section = None
        self.history = []
        self.notices = deque()
        self.rejected = 0
        self.last_annotation = "No labels yet"
        self.last_summary = None
        self.previous_baseline_info = saved_baseline_summary(self.output)

    def _persist_baseline(self, include_csv=False):
        if not self.device or not self.calibration:
            return
        try:
            save_last_baseline(
                self.output, self.device, self.calibration,
                report=self.calibration_report,
                baseline=self.baseline if include_csv else None,
            )
            self.previous_baseline_info = saved_baseline_summary(self.output)
        except OSError as exc:
            self.notices.append(("log", f"Warning: could not cache baseline for reuse: {exc}"))

    def set_options(self, *, allow_no_gps=None, allow_partial_imu=None, allow_uncalibrated=None):
        if self.run:
            raise ValueError("Stop the run before changing recording requirements")
        if self.calibrating:
            raise ValueError("Wait for calibration to finish before changing recording requirements")
        if allow_no_gps is not None:
            self.allow_no_gps = bool(allow_no_gps)
        if allow_partial_imu is not None:
            self.allow_partial_imu = bool(allow_partial_imu)
        if allow_uncalibrated is not None:
            self.allow_uncalibrated = bool(allow_uncalibrated)
        if (not self.allow_no_gps and self.confirmed and
                not (self.calibration and (self.calibration.get("gps_confirmed") or
                                           self.calibration.get("reused_from_previous")))):
            self.confirmed = False
            self.calibration_message = "IMU baseline ready. Waiting for GPS and confirmation."
        if not self.allow_partial_imu and self.confirmed and len(self._calibrated_sides()) < 2:
            self.confirmed = False
            self.calibration_message = "Baseline only covers one IMU. Enable single-IMU mode or recalibrate both IMUs."

    def _append_gps_log(self, text):
        self.gps_log_seq += 1
        self.gps_log.append((self.gps_log_seq, text))

    def ingest(self, raw, now=None):
        now = time.monotonic() if now is None else now
        try:
            line = raw.decode("ascii").strip()
            if line.startswith("B,"):
                device = json.loads(line[2:])
                validate_device(device)
                if self.device and device != self.device:
                    raise RuntimeError("ESP32 restarted or configuration changed. Reconnect and recalibrate.")
                self.device = device
            elif line.startswith("I,") and self.device:
                row = parse_sample(line)
                if self.last and (row[0] <= self.last[0] or row[1] <= self.last[3] or
                                  row[6] < self.last[6] or row[7] < self.last[7]):
                    raise RuntimeError("Device sequence/clock reset; reconnect and recalibrate")
                self.last = row
                self.last_sample_host = now
                for side in range(2):
                    if row[4+side] == 1:
                        self.latest_sides[side] = row
                        self.latest_side_host[side] = now
                    elif row[4+side] < 0:
                        self.latest_sides[side] = None
                self.recent.append(row)
                if self.preview_enabled:
                    self.preview_rows.append(row)
                if self.run:
                    self.run.sample(row, self.gps_at(row[1]))
                if self.calibrating:
                    self.baseline.append(row)
                    elapsed = (row[1]-self.baseline[0][1])/1e6
                    self.calibration_message = f"Keep still: {elapsed:.1f}/{CALIBRATION_SECONDS:.0f} s"
                    if elapsed >= CALIBRATION_SECONDS:
                        self.calibrating = False
                        sides = self.calibration_sides or ("left", "right")
                        self.calibration_report = stationary_report(self.baseline, self.device, sides=sides)
                        if self.calibration_report["passed"]:
                            self.calibration = self.calibration_report["profile"]
                            self.calibration["captured_host_utc"] = utc_now()
                            self.calibration["confirmed_by_operator"] = False
                            self.allow_uncalibrated = False
                            if len(self._calibrated_sides()) == 2:
                                self.allow_partial_imu = False
                            self._persist_baseline(include_csv=True)
                            self.notices.append(("options_synced", {
                                "allow_uncalibrated": self.allow_uncalibrated,
                                "allow_partial_imu": self.allow_partial_imu,
                            }))
                            self.calibration_message = (
                                "IMU baseline ready. Review report and confirm."
                                if self.allow_no_gps else
                                "IMU baseline ready. Waiting for GPS and confirmation."
                            )
                        else:
                            self.calibration = None
                            self.calibration_message = self.calibration_report["errors"][0]+"; retry calibration."
                        self.preview_rows.clear()
                        self.preview_epoch += 1
                        self.notices.append(("calibration_finished", copy.deepcopy(self.calibration_report)))
            elif line.startswith("N,"):
                _, tick, sentence = line.split(",", 2)
                tick = int(tick)
                if tick < 0:
                    raise ValueError("Negative GNSS timestamp")
                if self.run:
                    self.run.files["raw/nmea.log"].write(f"{tick}\t{utc_now()}\t{sentence}\n")
                try:
                    rmc = parse_rmc(sentence)
                    gga = parse_gga(sentence) if rmc is None else None
                except ValueError as exc:
                    self.gps_error_count += 1
                    self.last_gps_error_host = now
                    self._append_gps_log(f"{tick/1e6:8.3f}s  [BAD: {exc}] {sentence}")
                    raise
                self.gps_nmea_count += 1
                self.last_nmea_host = now
                self._append_gps_log(f"{tick/1e6:8.3f}s  {sentence}")
                if gga is not None:
                    self.gps_satellites = gga["satellites"]
                    self.gps_fix_quality = gga["quality"]
                    self.last_gga_host = now
                if rmc is not None:
                    if self.gps and tick < self.gps[-1]["device_us"]:
                        raise RuntimeError("GNSS clock moved backwards; reconnect")
                    self.gps_sequence += 1
                    observation = dict(zip(("utc", "valid", "lat", "lon", "speed"), rmc))
                    observation.update(id=self.gps_sequence, device_us=tick, host_monotonic=now)
                    self.gps.append(observation)
                    if self.run:
                        self.run.gnss(observation)
            elif line.startswith("M,"):
                _, token, tick = line.split(",")
                tick = int(tick)
                if tick < 0:
                    raise ValueError("Negative marker timestamp")
                if token not in self.pending:
                    raise ValueError("Unexpected marker acknowledgement")
                annotation = self.pending.pop(token)
                request_id = self.pending_requests.pop(token, None)
                if self.run:
                    annotation.update(device_us=tick, ack_host_utc=utc_now())
                    annotation.update(zip(GPS_FIELDS, self.gps_at(tick)))
                    self.run.writers["annotations.csv"].writerow([annotation.get(k, "") for k in ANNOTATION_FIELDS])
                    label = annotation['class'].replace('_', ' ') or 'last label'
                    verb = {"mark": "Logged", "start": "Started", "end": "Ended", "undo": "Undid"}[annotation['action']]
                    if annotation['action'] == 'start' and self.active_section and self.active_section['encounter'] == annotation['encounter_id']:
                        self.active_section['start_device_us'] = tick
                    self.last_annotation = f"{verb} {label} at {tick/1e6:.3f} s"
                    self.notices.append(("marker_acknowledged", {
                        "action": annotation["action"],
                        "label": annotation["class"],
                        "condition": annotation["condition_id"],
                        "request_id": request_id,
                    }))
                    self.notices.append(("log", self.last_annotation))
            elif line.startswith("E,"):
                if "nmea" in line.lower():
                    self.gps_error_count += 1
                    self.last_gps_error_host = now
                    self._append_gps_log(f"[ESP32 ERR] {line}")
                if self.run:
                    self.run.event("device_message", line=line)
            elif line and self.run:
                self.run.event("device_message", line=line)
        except (ValueError, KeyError, TypeError, UnicodeError) as exc:
            self.rejected += 1
            if self.run:
                self.run.rejected += 1
                self.run.event("rejected_record", reason=str(exc), raw_hex=raw.hex())

    def gps_at(self, tick):
        # shortcut: UART reception association; measure solution latency before spatial processing.
        for observation in reversed(self.gps):
            if observation["device_us"] <= tick:
                age_ms = (tick-observation["device_us"])/1000
                valid = observation["valid"] and age_ms <= GPS_MAX_AGE_S*1000
                return [observation["id"], observation["device_us"], observation["utc"],
                        int(bool(valid)), age_ms,
                        observation["lat"] if valid else "", observation["lon"] if valid else "",
                        observation["speed"] if valid else ""]
        return ["", "", "", 0, "", "", "", ""]

    def active_sides(self, now):
        if not self.device:
            return ()
        return tuple(side for i, side in enumerate(("left", "right"))
                     if self.latest_sides[i] is not None and now-self.latest_side_host[i] <= 0.5)

    def _calibrated_sides(self):
        if not self.calibration:
            return ()
        return tuple(side for side in ("left", "right") if side in self.calibration)

    def sensor_ready(self, now):
        return len(self.active_sides(now)) >= (1 if self.allow_partial_imu else 2)

    def gps_ready(self, now, stationary=False):
        if not self.gps or not self.sensor_ready(now):
            return False
        latest = self.gps[-1]
        if (not latest["valid"] or not latest["utc"] or now-latest["host_monotonic"] > GPS_MAX_AGE_S or
                abs(self.last[3]-latest["device_us"]) > GPS_MAX_AGE_S*1e6):
            return False
        if not stationary:
            return True
        if len(self.gps) < 5:
            return False
        fixes = list(self.gps)[-5:]
        return (all(o["valid"] and o["utc"] and o["speed"] <= STATIONARY_SPEED_KMH for o in fixes) and
                len({o["utc"] for o in fixes}) == 5 and
                0 < fixes[-1]["device_us"]-fixes[0]["device_us"] <= 1_500_000)

    def confirmation_problem(self, now):
        if not self.calibration:
            return self.calibration_message
        calibrated = self._calibrated_sides()
        if not self.allow_partial_imu and len(calibrated) < 2:
            return "Baseline only covers one IMU. Enable single-IMU mode or recalibrate both IMUs."
        active = self.active_sides(now)
        if not self.sensor_ready(now):
            return ("Waiting for fresh readings from at least one IMU."
                    if self.allow_partial_imu else "Waiting for fresh readings from both IMUs.")
        missing = [side for side in calibrated if side not in active]
        if missing:
            return f"Waiting for fresh readings from calibrated IMU ({', '.join(missing)})."
        if not self.allow_no_gps:
            if not self.gps_ready(now):
                return "IMU baseline ready. Waiting for a fresh valid GPS fix outdoors."
            if not self.gps_ready(now, stationary=True):
                return "Waiting for five distinct stationary GPS fixes (5 Hz output; speed ≤ 2 km/h)."
        recent = [row for row in self.recent if row[1] >= self.last[1]-2_100_000]
        try:
            check = stationary_result(recent, self.device, minimum_seconds=2, sides=calibrated)
            if not all(math.dist(check[side]["accel_mean_g"], self.calibration[side]["accel_mean_g"]) <= .03
                       for side in calibrated):
                return "Pose changed after calibration. Return to the captured pose or recalibrate."
        except ValueError as exc:
            return str(exc)
        return None

    def can_confirm(self, now):
        return self.confirmation_problem(now) is None

    def begin_calibration(self, now):
        if self.run:
            raise ValueError("Stop the run before calibrating")
        sides = self.active_sides(now)
        if len(sides) < (1 if self.allow_partial_imu else 2):
            raise ValueError("Waiting for valid live data from " +
                             ("at least one IMU" if self.allow_partial_imu else "both IMUs"))
        self.baseline = []
        self.calibration = None
        self.calibration_report = None
        self.calibration_sides = sides
        self.preview_rows.clear()
        self.preview_epoch += 1
        self.confirmed = False
        self.calibrating = True
        side_note = "" if len(sides) == 2 else f" ({sides[0]} IMU only)"
        self.notices.append(("log", f"Stationary baseline started{side_note}; keep still for 20 s"))
        self.calibration_message = f"Keep the vehicle still for 20 seconds{side_note}."

    def confirm(self, now, attested=False):
        if attested is not True:
            raise ValueError("Confirm level ground, engine off and aligned fixed mounts first")
        problem = self.confirmation_problem(now)
        if problem:
            raise ValueError(problem)
        gps_ok = self.gps_ready(now, stationary=True)
        self.confirmed = True
        self.calibration["confirmed_by_operator"] = True
        self.calibration["confirmed_host_utc"] = utc_now()
        self.calibration["gps_confirmed"] = bool(gps_ok)
        if gps_ok:
            self.calibration["gps_at_confirmation"] = {k: v for k, v in self.gps[-1].items() if k != "host_monotonic"}
            self.calibration["gps_confirmation_observations"] = [
                {k: v for k, v in observation.items() if k != "host_monotonic"}
                for observation in list(self.gps)[-5:]]
            self.calibration["gps_readiness_limits"] = {"max_age_s": GPS_MAX_AGE_S,
                                                       "stationary_speed_kmh": STATIONARY_SPEED_KMH,
                                                       "minimum_consecutive_fixes": 5}
        else:
            self.calibration["gps_at_confirmation"] = None
            self.calibration["gps_confirmation_observations"] = []
            self.calibration["gps_readiness_limits"] = None
        self.calibration["operator_attestation"] = "Level ground, fixed mounts and physically aligned forward axes"
        self._persist_baseline(include_csv=False)
        sides = self._calibrated_sides()
        side_note = "" if len(sides) == 2 else f" ({sides[0]} IMU only)"
        gps_note = "" if gps_ok else " without GPS"
        self.calibration_message = f"Calibration confirmed{side_note}{gps_note}. Keep mounts unchanged."
        self.notices.append(("log", f"IMU baseline{' and GPS' if gps_ok else ''} confirmed{side_note}{gps_note}"))

    def apply_previous_baseline(self, now):
        if self.run:
            raise ValueError("Stop the run before applying a previous baseline")
        if self.calibrating:
            raise ValueError("Wait for calibration to finish before applying a previous baseline")
        if not self.device:
            raise ValueError("Connect to the ESP32 before applying a previous baseline")
        saved = load_last_baseline(self.output)
        if not saved:
            raise ValueError("No previous baseline found in the datasets folder")
        saved_dev = saved.get("device") or {}
        for key in ("accel_lsb_per_g", "gyro_lsb_per_dps"):
            if saved_dev.get(key) != self.device.get(key):
                raise ValueError(
                    f"Previous baseline {key} ({saved_dev.get(key)}) does not match connected device ({self.device.get(key)}); recalibrate"
                )
        prev_cal = copy.deepcopy(saved["calibration"])
        cal_sides = tuple(side for side in ("left", "right") if side in prev_cal)
        if not self.allow_partial_imu and len(cal_sides) < 2:
            raise ValueError("Previous baseline only covers one IMU; enable single-IMU mode or recalibrate both IMUs")
        active = self.active_sides(now)
        if active and not all(side in cal_sides for side in active):
            missing = ", ".join(side for side in active if side not in cal_sides)
            raise ValueError(f"Previous baseline is missing calibration for live IMU ({missing}); recalibrate")
        prev_cal["reused_from_previous"] = True
        prev_cal["reused_host_utc"] = utc_now()
        prev_cal.setdefault("original_captured_host_utc", prev_cal.get("captured_host_utc"))
        prev_cal["original_boot_id"] = saved_dev.get("boot_id")
        prev_cal["reused_source"] = saved.get("source", BASELINE_CACHE_NAME)
        self.calibration = prev_cal
        self.baseline = saved.get("baseline") or []
        self.calibration_report = copy.deepcopy(saved.get("report"))
        self.calibration_sides = cal_sides
        self.confirmed = True
        self.allow_uncalibrated = False
        if len(cal_sides) == 2:
            self.allow_partial_imu = False
        self.preview_rows.clear()
        self.preview_epoch += 1
        self.previous_baseline_info = saved_baseline_summary(self.output)
        captured = (prev_cal.get("original_captured_host_utc") or "")[:19].replace("T", " ")
        side_label = "both IMUs" if len(cal_sides) == 2 else f"{cal_sides[0]} IMU only"
        stamp_part = f" · captured {captured} UTC" if captured else ""
        self.calibration_message = f"Previous baseline applied ({side_label}{stamp_part}). Keep mounts unchanged."
        self.notices.append(("options_synced", {
            "allow_uncalibrated": self.allow_uncalibrated,
            "allow_partial_imu": self.allow_partial_imu,
        }))
        self.notices.append(("baseline_applied", copy.deepcopy(self.calibration_report)))
        self.notices.append(("log", f"Applied previous baseline ({side_label}{stamp_part})"))

    def start_problem(self, now):
        if self.run:
            return "A run is already recording"
        if self.calibrating:
            return "Wait for calibration to finish before starting"
        active = self.active_sides(now)
        if not self.allow_partial_imu:
            if len(active) < 2:
                return "Wait for live data from both IMUs before starting"
        elif not active:
            return "Wait for live data from at least one IMU before starting"
        calibrated = self._calibrated_sides()
        if not self.allow_uncalibrated:
            if not self.confirmed or not self.calibration:
                return "Confirm calibration before starting"
            if not self.allow_partial_imu and len(calibrated) < 2:
                return "Both IMUs must be calibrated before starting"
            if not all(side in calibrated for side in active):
                return "Recalibrate so every live IMU has a baseline before starting"
            if (not self.allow_no_gps and not self.calibration.get("gps_confirmed", False) and
                    not self.calibration.get("reused_from_previous", False)):
                return "Confirm calibration with GPS before starting"
        if not self.allow_no_gps and not self.gps_ready(now):
            return "Wait for a fresh GPS fix before starting"
        return None

    def _active_calibration_usable(self, active):
        if not self.calibration:
            return False
        calibrated = self._calibrated_sides()
        if not active or not all(side in calibrated for side in active):
            return False
        if self.confirmed:
            if (not self.allow_no_gps and not self.calibration.get("gps_confirmed", False) and
                    not self.calibration.get("reused_from_previous", False)):
                return self.allow_uncalibrated
            return True
        # Preserve a passing 20 s baseline even if Start Run was pressed with allow_uncalibrated
        # before clicking Confirm, rather than silently discarding it.
        return self.allow_uncalibrated

    def start(self, name, notes, now):
        problem = self.start_problem(now)
        if problem:
            raise ValueError(problem)
        active = self.active_sides(now)
        use_calibration = self._active_calibration_usable(active)
        cal_payload = None
        if use_calibration:
            cal_payload = copy.deepcopy(self.calibration)
            cal_payload["confirmed_by_operator"] = bool(self.confirmed)
        options = {
            "allow_no_gps": self.allow_no_gps,
            "allow_partial_imu": self.allow_partial_imu,
            "allow_uncalibrated": self.allow_uncalibrated,
        }
        self.run = RunWriter(
            self.output, deduplicate_run_name(self.output, name), notes, self.device,
            cal_payload,
            self.baseline if use_calibration else [],
            capture_options=options,
            active_imus_at_start=active,
            gps_ready_at_start=self.gps_ready(now),
        )
        for observation in self.gps:
            if observation["device_us"] >= self.last[1]-GPS_MAX_AGE_S*1e6:
                self.run.gnss(observation)
        self.pending.clear()
        self.pending_requests.clear()
        self.history.clear()
        self.active_section = None
        self.last_annotation = "Recording; unmarked intervals remain unlabeled"
        self.notices.append(("started", str(self.run.path.resolve())))

    def request_marker(self, action, encounter, condition, label, undo_of="", request_id=None):
        token = uuid.uuid4().hex
        annotation = {"marker_id": token, "action": action, "encounter_id": encounter,
                      "condition_id": condition, "class": label, "undo_of": undo_of,
                      "requested_host_utc": utc_now()}
        self.pending[token] = annotation
        if request_id is not None:
            self.pending_requests[token] = request_id
        self.run.event("marker_requested", **annotation)
        self.outgoing.append(f"MARK {token}\n".encode("ascii"))
        self.notices.append(("log", f"Requested {action}: {label.replace('_', ' ') or 'last label'}; waiting for device acknowledgement"))
        return token

    def annotate(self, label, condition="", request_id=None):
        if not self.run:
            raise ValueError("Start a run before adding labels")
        if label not in {"pothole", "speed_bump", "normal", "bad_road", "end"}:
            raise ValueError("Unknown annotation class")
        if label in {"normal", "bad_road"} and self.active_section and self.active_section["label"] == label:
            return
        previous = copy.deepcopy(self.active_section)
        markers = []
        if label in {"normal", "bad_road", "end"} and self.active_section:
            s = self.active_section
            markers.append(self.request_marker("end", s["encounter"], s["condition"], s["label"]))
            self.active_section = None
        if label != "end":
            encounter = uuid.uuid4().hex
            action = "start" if label in {"normal", "bad_road"} else "mark"
            markers.append(self.request_marker(action, encounter, condition.strip(), label, request_id=request_id))
            if action == "start":
                self.active_section = dict(encounter=encounter, condition=condition.strip(), label=label)
        if markers:
            self.history.append((markers, previous))
            self.last_annotation = "Label sent; waiting for ESP32 timestamp"

    def undo(self):
        if not self.run or not self.history:
            raise ValueError("No label to undo")
        markers, previous = self.history.pop()
        self.request_marker("undo", "", "", "", undo_of=";".join(markers))
        self.active_section = previous
        self.last_annotation = "Undo sent; original records will remain in the annotation history"

    def finish(self, status, reason):
        if not self.run:
            return
        run = self.run
        run.manifest["last_sample_device_us"] = run.last[3] if run.last else None
        run.manifest["open_section_at_end"] = copy.deepcopy(self.active_section)
        try:
            summary = run.finish(status, reason, self.pending)
            self.last_summary = {"path": str(run.path.resolve()), **summary}
            self.notices.append(("finished", self.last_summary))
        finally:
            self.run = None
            self.pending.clear()
            self.pending_requests.clear()
            self.outgoing.clear()
            self.active_section = None

    def set_preview(self, enabled):
        if enabled != self.preview_enabled:
            self.preview_enabled = enabled
            self.preview_rows.clear()
            self.preview_epoch += 1

    def preview_batch(self):
        rows = list(self.preview_rows)
        self.preview_rows.clear()
        batch = []
        for row in rows:
            if self.calibration:
                values = corrected_values(row, self.calibration, self.device)
            else:
                values = [([v/self.device["accel_lsb_per_g"] for v in row[start:start+3]] +
                           [v/self.device["gyro_lsb_per_dps"] for v in row[start+3:start+6]])
                          if row[4+i] == 1 else None for i, start in enumerate((8, 14))]
            batch.append((row[0], row[1], row[2], values[0], values[1], row[4], row[5]))
        return {"epoch": self.preview_epoch, "rows": batch}

    def snapshot(self, now):
        gps = self.gps[-1] if self.gps else None
        active = self.active_sides(now)
        calibrated = self._calibrated_sides()
        problem = self.confirmation_problem(now) if not self.confirmed and not self.run else None
        start_problem = self.start_problem(now) if not self.run else None
        gps_stationary = self.gps_ready(now, stationary=True)
        values = [None, None]
        for i, row in enumerate(self.latest_sides):
            if row is None or now-self.latest_side_host[i] > .5:
                continue
            if self.calibration:
                values[i] = corrected_values(row, self.calibration, self.device)[i]
            else:
                start = 8+6*i
                values[i] = ([v/self.device["accel_lsb_per_g"] for v in row[start:start+3]] +
                             [v/self.device["gyro_lsb_per_dps"] for v in row[start+3:start+6]])
        return {"device_ready": bool(self.device), "sensors_ready": self.sensor_ready(now),
                "all_sensors_ready": len(active) == 2,
                "active_sides": list(active),
                "calibrated_sides": list(calibrated),
                "allow_no_gps": self.allow_no_gps,
                "allow_partial_imu": self.allow_partial_imu,
                "allow_uncalibrated": self.allow_uncalibrated,
                "device_us": self.last[3] if self.last else None,
                "left_ok": values[0] is not None,
                "right_ok": values[1] is not None,
                "gps_ready": self.gps_ready(now),
                "gps_stationary_ready": gps_stationary,
                "gps_confirmed": bool(self.calibration and self.calibration.get("gps_confirmed")),
                "gps_live": bool(gps and gps["valid"] and gps["utc"] and
                                 now-gps["host_monotonic"] <= GPS_MAX_AGE_S),
                "gps_rx_live": bool(self.gps_nmea_count and now-self.last_nmea_host <= 2.0),
                "gps_nmea_count": self.gps_nmea_count,
                "gps_error_count": self.gps_error_count,
                "gps_satellites": self.gps_satellites if self.last_gga_host and now-self.last_gga_host <= 2.0 else None,
                "gps_fix_quality": self.gps_fix_quality if self.last_gga_host and now-self.last_gga_host <= 2.0 else None,
                "gps_log": list(self.gps_log),
                "gps": copy.deepcopy(gps),
                "gps_age_s": max(0., now-gps["host_monotonic"]) if gps else None,
                "calibrating": self.calibrating,
                "can_confirm": not self.confirmed and not self.run and problem is None,
                "confirmation_message": problem or ("IMU and GPS ready (no map/Wi-Fi needed). Confirm calibration."
                                                    if gps_stationary else
                                                    "IMU ready. Confirm calibration (without GPS)."),
                "confirmed": self.confirmed, "calibration_message": self.calibration_message,
                "calibration_ready": bool(self.calibration),
                "baseline_reused": bool(self.calibration and self.calibration.get("reused_from_previous")),
                "has_previous_baseline": self.previous_baseline_info is not None,
                "previous_baseline_info": copy.deepcopy(self.previous_baseline_info),
                "values": values,
                "can_start": not self.run and start_problem is None,
                "start_message": start_problem,
                "will_use_calibration": self._active_calibration_usable(active),
                "recording": bool(self.run), "path": str(self.run.path) if self.run else "",
                "run_calibrated": self.run.manifest["calibrated_at_start"] if self.run else None,
                "run_baseline_reused": self.run.manifest["baseline_reused"] if self.run else None,
                "run_active_imus": list(self.run.manifest["active_imus_at_start"]) if self.run else [],
                "run_gps_at_start": self.run.manifest["gps_ready_at_start"] if self.run else None,
                "quality": self.run.quality() if self.run else {},
                "pending": len(self.pending), "undo_available": bool(self.history),
                "active_section": copy.deepcopy(self.active_section),
                "last_annotation": self.last_annotation, "rejected": self.rejected}


class SerialWorker(threading.Thread):
    def __init__(self, port, output=DEFAULT_OUTPUT, *, allow_no_gps=False,
                 allow_partial_imu=False, allow_uncalibrated=False):
        super().__init__(daemon=True, name="tracksense-acquisition")
        self.port_name = port
        self.model = Capture(output, allow_no_gps=allow_no_gps,
                             allow_partial_imu=allow_partial_imu,
                             allow_uncalibrated=allow_uncalibrated)
        self.commands = queue.Queue()
        self.snapshots = queue.Queue(maxsize=1)
        self.events = queue.Queue()
        self.preview_batches = queue.Queue(maxsize=1)
        self.stop_deadline = None
        self.disconnect_after_stop = False

    def submit(self, action, **details):
        self.commands.put((action, details))

    def handle_command(self, action, details, now):
        if action == "preview":
            self.model.set_preview(bool(details.get("enabled")))
            return
        if self.stop_deadline is not None and action not in {"disconnect", "stop"}:
            raise ValueError("Finishing the run; wait for pending markers")
        if action == "options":
            self.model.set_options(
                allow_no_gps=details.get("allow_no_gps"),
                allow_partial_imu=details.get("allow_partial_imu"),
                allow_uncalibrated=details.get("allow_uncalibrated"),
            )
        elif action == "calibrate":
            self.model.begin_calibration(now)
        elif action == "apply_previous_baseline":
            self.model.apply_previous_baseline(now)
        elif action == "confirm":
            self.model.confirm(now, attested=details.get("attested", False))
        elif action == "start":
            self.model.start(details.get("name", ""), details.get("notes", ""), now)
        elif action == "annotate":
            self.model.annotate(details["label"], details.get("condition", ""),
                                request_id=details.get("request_id"))
        elif action == "undo":
            self.model.undo()
        elif action in {"stop", "disconnect"}:
            if action == "disconnect":
                self.disconnect_after_stop = True
            if self.model.run and self.stop_deadline is None:
                self.model.annotate("end")
                self.stop_deadline = now + 2
        else:
            raise ValueError("Unknown acquisition command")

    def run(self):
        import serial
        buffer = bytearray()
        try:
            with serial.Serial(self.port_name, 921600, timeout=.05, write_timeout=1) as port:
                self.events.put(("connected", self.port_name))
                buffer = bytearray()
                started = last_rx = last_flush = last_info = time.monotonic()
                last_snapshot = last_preview = 0.
                port.write(b"INFO\n")
                while True:
                    chunk = port.read(min(port.in_waiting or 1, 8192))
                    now = time.monotonic()
                    if chunk:
                        last_rx = now
                        if self.model.run:
                            self.model.run.files["raw/serial.bin"].write(chunk)
                        buffer.extend(chunk)
                        while b"\n" in buffer:
                            line, _, rest = buffer.partition(b"\n")
                            buffer = bytearray(rest)
                            if len(line) > 4096:
                                raise RuntimeError("Serial record exceeds 4096 bytes; check baud/firmware")
                            self.model.ingest(line, now)
                        if len(buffer) > 4096:
                            raise RuntimeError("Unterminated serial data; check baud/firmware")
                    if not self.model.device and now-last_info >= 1:
                        port.write(b"INFO\n")
                        last_info = now
                    if now-last_rx > 5 or (not self.model.device and now-started > 10):
                        raise RuntimeError("Device timed out. Check the USB cable, port and firmware.")
                    if self.model.device and (not self.model.last and now-started > 10 or
                                              self.model.last and now-self.model.last_sample_host > 5):
                        raise RuntimeError("IMU stream stopped; reconnect and inspect the device")
                    while not self.commands.empty():
                        action, details = self.commands.get_nowait()
                        try:
                            self.handle_command(action, details, now)
                        except ValueError as exc:
                            self.events.put(("warning", str(exc)))
                    while self.model.outgoing:
                        port.write(self.model.outgoing.popleft())
                    if self.stop_deadline is not None and (not self.model.pending or now >= self.stop_deadline):
                        pending = bool(self.model.pending)
                        self.model.finish("interrupted" if pending else "complete",
                                          "Marker acknowledgement timeout" if pending else "Operator stopped")
                        self.stop_deadline = None
                    if self.disconnect_after_stop and not self.model.run:
                        break
                    if self.model.run and now-last_flush >= 1:
                        self.model.run.manifest["active_section_checkpoint"] = copy.deepcopy(self.model.active_section)
                        self.model.run.flush()
                        last_flush = now
                    while self.model.notices:
                        self.events.put(self.model.notices.popleft())
                    if self.model.preview_enabled and now-last_preview >= .05:
                        batch = self.model.preview_batch()
                        try:
                            previous = self.preview_batches.get_nowait()
                            if previous["epoch"] == batch["epoch"]:
                                # Coalesce unread preview batches (bounded to 1024 rows) so
                                # >50 ms Tk redraws never create dashed gaps on the live plot.
                                batch["rows"] = (previous["rows"] + batch["rows"])[-1024:]
                        except queue.Empty:
                            pass
                        self.preview_batches.put_nowait(batch)
                        last_preview = now
                    if now-last_snapshot >= .2:
                        snapshot = self.model.snapshot(now)
                        snapshot["stopping"] = self.stop_deadline is not None
                        try:
                            self.snapshots.get_nowait()
                        except queue.Empty:
                            pass
                        self.snapshots.put_nowait(snapshot)
                        last_snapshot = now
                while self.model.notices:
                    self.events.put(self.model.notices.popleft())
        except Exception as exc:
            if self.model.run:
                self.model.run.manifest["incomplete_serial_tail_bytes"] = len(buffer)
            if self.model.calibrating:
                self.model.calibrating = False
                sides = self.model.calibration_sides or ("left", "right")
                report = stationary_report(self.model.baseline, self.model.device, sides=sides)
                report["passed"] = False
                report["errors"].insert(0, f"Capture interrupted: {exc}")
                self.model.calibration_report = report
                self.model.notices.append(("calibration_finished", report))
            try:
                self.model.finish("failed", str(exc))
            except Exception as close_exc:
                self.events.put(("error", f"Could not finalize run: {close_exc}. Preserve the run folder."))
            self.events.put(("error", str(exc)))
        finally:
            while self.model.notices:
                self.events.put(self.model.notices.popleft())
            self.events.put(("disconnected", self.port_name))
