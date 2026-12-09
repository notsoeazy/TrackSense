# TrackSense Dataset Curator & Windowing Studio

A desktop GUI for inspecting recorded runs (`datasets/runs/run_*`), reviewing and adjusting auto-generated **Spatial (Model B · 3.2 m)** and **Timed (Model A · 0.64 s)** windows, checking GPS locations, and exporting deduplicated **`64 × 13`** training datasets.

## Launch

Requires Python 3.11+ with `numpy`, `matplotlib`, and `tkinter` (install via `pip install -r curator/requirements.txt`).

- **Linux:**
  ```sh
  cd datagathering
  ./start_curator.sh
  ```
- **Windows:**
  Double-click `start_curator.bat` inside `datagathering\`, or run `.\start_curator.bat` in PowerShell.

Custom paths (optional):
```sh
python3 curator/gui.py --runs /path/to/runs --prepared /path/to/prepared
```

---

## Basic Curation Workflow

1. **Select a Run** from the top dropdown (`run_001`, `run_002`, …).
   - The curator loads `recording.csv`, `annotations.csv`, `run.json`, and `raw/gnss.csv`, resolves any `undo` records, applies the run's saved calibration (if present), computes the **0.5–15 Hz causal bandpass** signal, and integrates GNSS speed into travel distance.
   - If `review.json` already exists in that run folder, your previous review progress is restored automatically. Otherwise, candidate windows are auto-generated for both tabs.
2. **Set a Route Group** (optional, top bar, e.g., `Magsaysay-North`).
   - Saved onto every window in the run so downstream training can split by disjoint route/location groups without data leakage.
3. **Review Point Events First (`Spatial Windows` tab):**
   - Set **Filter** to `Point events` to inspect `pothole` and `speed_bump` taps first.
   - Point taps are automatically peak-snapped (`±2 s`) to the strongest vertical acceleration impact. The dashed vertical line shows your original tap so you can see the offset.
   - Use **`◀` / `▶`** (or arrow keys) to nudge the window, **Snap to Peak** to re-center, and optionally toggle **`64×13 Extracted Preview`** + **`Filtered (0.5–15 Hz)`** to compare filtered vs. raw extracted waves.
   - Optionally fill in **Condition ID** (e.g., `PH-001`) to link repeated passes over the same physical defect.
   - Press **`A`** (Approve & Next) or **`R`** (Reject & Next).
4. **Approve Clean Sections & Sync Tabs:**
   - Switch **Filter** back to `All` (or `Pending`) and click **Approve Clean Sections** to batch-approve `normal` and `bad_road` section tiles that have no `imu_dropout`, `speed_out_of_range`, or `no_gps` flags.
   - Click **Sync Points → Timed** to copy your fine-tuned point-event centers, classes, and approvals to the **Timed Windows (Model A · 0.64 s)** tab, then review/approve the Timed tab as well.
5. **Inspect GPS Locations (`Location` tab):**
   - Click **View on Map** (or switch to the **Location (GPS Map)** tab) to verify where the selected window occurred along the run's GPS track and check its recorded speed (`km/h`). Works offline with track + pins even when map tiles are unavailable.
6. **Save & Pause Anytime (`Ctrl+S`):**
   - Click **Save Review (`Ctrl+S`)** to write `review.json` inside the run folder.
   - Raw files (`recording.csv`, `annotations.csv`, `run.json`) are **never modified**. You can close the app and reopen the same run later to continue right where you left off.
7. **Check Quotas & Export (`Dataset & Export` tab):**
   - View the live **`4 classes × 5 speed bands`** coverage tables (`5–10`, `10–15`, `15–20`, `20–25`, `25–30 km/h`) across all reviewed runs.
   - Enter an export folder name (e.g., `dataset_v1`) and click **Export Approved Dataset (Spatial + Timed)**.

---

## Keyboard Shortcuts

Active on the **Spatial** and **Timed** tabs when not typing in a text box (`Esc` exits a text box):

| Key | Action |
|---|---|
| `A` | Approve selected window & advance to next |
| `R` | Reject selected window & advance to next |
| `←` / `→` | Nudge selected window left / right (`±0.2 m` Spatial, `±0.05 s` Timed) |
| `1` / `2` / `3` / `4` | Set class to `pothole` / `speed_bump` / `normal` / `bad_road` |
| `Ctrl+S` | Save `review.json` for the current run |

---

## What Is Saved vs. What Is Exported

### Per-Run Review State (Resumable)
Saved inside each run folder at `datasets/runs/run_XXX/review.json`:
- Stores window bounds (`start_us`, `end_us`, `center_us`), deterministic `window_id` (`SP-…` / `TM-…`), class, `status` (`approved` / `rejected` / `pending`), speed stats, GPS coordinates, `condition_id`, and `route_group`.
- Never modifies raw sensor logs.

### Exported Dataset (Raw Unfiltered, Combined Across Reviewed Runs)
Written to `datasets/prepared/<export_name>/`:
- `spatial_windows.npz` & `timed_windows.npz`:
  - `X`: float32 array of shape `(N, 64, 13)` containing **raw unfiltered** physical units — 12 IMU channels (`left_ax..gz`, `right_ax..gz` in `g` and `°/s`, with saved calibration applied if the run was calibrated, and **no software HPF/LPF applied**) plus **channel 12 = GPS speed in `km/h`**. This keeps a clean raw master dataset so a separate filtering tool can generate multiple filtered copies with different filter configurations.
  - `y`: integer class indices (`0=normal`, `1=pothole`, `2=speed_bump`, `3=bad_road`).
  - `window_ids`: reproducible deterministic IDs (`SP-<hash>` / `TM-<hash>`). Duplicates are automatically skipped during export.
  - `filtered`: `False`.
- `spatial_metadata.csv` & `timed_metadata.csv`:
  - One row per exported window with `window_id`, `run_id`, `run_name`, `route_group`, `encounter_id`, `condition_id`, `label`, `start_us`, `end_us`, `mean_speed_kmh`, `min_speed_kmh`, `max_speed_kmh`, `speed_band`, `latitude`, `longitude`, `calibrated`, and `flags`.
- `dataset_summary.json`:
  - Source runs list, exported counts, duplicates skipped, `4 × 5` quota matrices, and SHA-256 hashes.
