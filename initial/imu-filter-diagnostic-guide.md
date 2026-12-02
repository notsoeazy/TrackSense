# TrackSense Initial IMU Filter Diagnostic Guide

> **Goal:** Collect a small, controlled set of test recordings on the mounted vehicle (2005 Mazda 3) so we can analyze the noise floor, engine vibration, and road-impact frequency spectrum and make a **final verdict**:
> - **Keep** the current hardware DLPF (`50.4 Hz` Accel / `51.2 Hz` Gyro — preset `3`), **OR**
> - **Switch** to the tighter hardware DLPF (`23.9 Hz` Accel / `23.9 Hz` Gyro — preset `4`), **OR**
> - **Fix** a mechanical mounting/bracket resonance first.

---

## 1. How the Python GUI Recording & Annotations Actually Work

Verified directly against [`datagathering/laptop/capture.py`](../datagathering/laptop/capture.py) and [`datagathering/laptop/gui.py`](../datagathering/laptop/gui.py):

- **Recording is continuous as soon as you press `Start Run`.** You do **NOT** need to press any annotation button for IMU or GPS data to be saved — every `375 Hz` dual-IMU sample (`recording.csv`) and every `5 Hz` GNSS fix (`raw/gnss.csv`, `raw/nmea.log`) is recorded continuously from **`Start Run`** until **`Stop Run`**.
- **Annotations only add timestamped labels (`annotations.csv`).** Each button sends a `MARK` token to the ESP32 and logs its device-clock timestamp. Unmarked time is still recorded in full — it just stays unlabeled.

### Exact GUI Button Behavior (Revamped Recorder)

| Button in GUI | Type | What It Does |
|---|---|---|
| **`Normal Road · start`** | Section | Starts a continuous `Normal Road` interval. Automatically ends `Bad Road` if one was active. Tapping it again while already active does nothing. |
| **`Bad Road · start`** | Section | Starts a continuous `Bad Road` interval. Automatically ends `Normal Road` if one was active. |
| **`End Section`** | Section | Closes the currently active `Normal Road` or `Bad Road` section (only enabled while a section is active). **Always press this before stopping/turning or pressing `Stop Run`.** |
| **`Pothole · point`** | Point | Drops a single instant timestamp marker right at impact. **Does NOT end an active `Normal Road` or `Bad Road` section.** |
| **`Speed Bump · point`** | Point | Drops a single instant timestamp marker right at impact. **Does NOT end an active `Normal Road` or `Bad Road` section.** |
| **`Defect ID`** (text box) | Optional tag | Type an ID (e.g., `SB-DIAG-1`, `PH-DIAG-1`) *before* tapping a button to group repeated passes over the same feature. Clear it when done so it doesn't stick to unrelated labels. |
| **`Undo Last Label`** | Correction | Logs an `undo` entry referencing your last press and restores the previous section state. |

*(Tip: The annotation bar stays visible across all tabs — Live Signals, Recording, and Location Map — so you can watch the live graphs while tagging.)*

---

## 2. Before You Start (Checklist)

1. **Firmware:** Upload the default [`TrackSenseCapture.ino`](../datagathering/firmware/TrackSenseCapture/TrackSenseCapture.ino) as-is (preset `3`: `50.4 Hz` Accel / `51.2 Hz` Gyro, `375 Hz` ODR, `±30 g`, `±2000 °/s`). **Do not change the filter yet.**
2. **Mounting:** Both ICM-20649 IMUs rigidly clamped on the front-left (`0x68`) and front-right (`0x69`) unsprung wheel assemblies (`+X` forward, `+Y` left, `+Z` up).
3. **Weather & Crew:** Dry road; 1 driver + 1 passenger operating the laptop GUI; dashcam running (`1080p / 60 FPS`).
4. **Calibrate Once (Parked, Engine OFF, Level Ground, Outdoors for GPS):**
   - Close Arduino Serial Monitor and launch `./start_gui.sh` (Linux) or `start_gui.bat` (Windows).
   - Select the ESP32 port → press **`Connect`** → wait for both IMUs to show live readings.
   - Check **`Level ground · engine off · fixed mounts · forward axes aligned`**.
   - Press **`Capture stationary baseline · 20 s`** and keep the car completely still.
   - Optionally click **`View baseline report`** to verify it passed.
   - Wait for a valid 5 Hz GPS fix outdoors, then press **`Confirm IMU + GPS`**.

---

## 3. The 5 Diagnostic Runs (~6 Minutes Total)

Keep the vehicle mounts untouched across all runs so you don't have to recalibrate. Before each run, type the **Run name** in the Recording tab and press **`Start Run`**.

### Phase 1: Stationary Tests (Parked, Level Ground)

#### Run 1 — `diag_01_engine_off` (~30 s)
- **What to do:** Engine **OFF**, A/C off, everyone still.
- **Buttons to press:**
  1. Press **`Start Run`** → wait **30 seconds** (do **not** press any annotation buttons — continuous recording saves everything automatically).
  2. Press **`Stop Run`**.
- **Measures:** Pure sensor + electrical noise floor.

#### Run 2 — `diag_02_engine_idle_rev` (~60 s)
- **What to do:** Start the engine in Park/Neutral.
  1. Press **`Start Run`**.
  2. Idle smoothly for **30 seconds** (15 s A/C off, then 15 s A/C on if you normally drive with A/C).
  3. Gently hold **~2,000–2,500 RPM** for **10 seconds** → back to idle for **10 seconds** → hold **~3,000 RPM** for **5–10 seconds**.
  4. Press **`Stop Run`**.
- **Buttons to press:** No annotation buttons needed (just note in the **Notes** field if you revved around 30 s and 50 s).
- **Measures:** Engine firing harmonics (`~25–30 Hz` idle, `~65–100 Hz` revving) and bracket vibration.

---

### Phase 2: Driving Tests (Short Pre-Checked Road Stretch)

Pick a safe, dry stretch with ~200–300 m of smooth **Normal Road**, at least **1 Speed Bump**, and at least **1 Pothole** (or a short **Bad Road** patch).

#### Run 3 — `diag_03_smooth_speeds` (~2–3 min)
- **What to do:** Drive on smooth normal road at three steady speeds (~15–20 s each if traffic allows): **~10 km/h**, **~20 km/h**, and **~30 km/h**.
- **Buttons to press:**
  1. Press **`Start Run`** once ready to roll.
  2. Once on the smooth section and moving steadily, press **`Normal Road · start`**.
  3. Hold ~10 km/h (~15–20 s) → smoothly accelerate to ~20 km/h (~15–20 s) → ~30 km/h (~15–20 s). *(No need to re-press `Normal Road · start` between speeds — GPS records your speed continuously.)*
  4. Before braking to turn or stop, press **`End Section`**.
  5. Press **`Stop Run`**.
- **Measures:** Baseline rolling tire/road noise across speed bands.

#### Run 4 — `diag_04_impacts_slow_med` (~2–3 min)
- **What to do:** Cross the **Speed Bump** and **Pothole** (and optional **Bad Road** patch) at **~10–15 km/h**, then again at **~20–25 km/h** *(only if safe for the car)*. Hit the pothole with **one wheel** (e.g., left wheel) on at least one pass to test bilateral separation.
- **Buttons to press:**
  1. Press **`Start Run`**.
  2. **Approaching Speed Bump:** Type `SB-DIAG-1` in **`Defect ID`**. Right as the front wheels hit the bump, tap **`Speed Bump · point`**.
  3. **Approaching Pothole:** Change **`Defect ID`** to `PH-DIAG-1`. Right as the wheel hits the pothole, tap **`Pothole · point`**.
  4. **If crossing a Bad Road patch:** Clear **`Defect ID`** (or type `BR-DIAG-1`), tap **`Bad Road · start`** when entering the rough patch, and tap **`End Section`** as soon as you leave it.
  5. *(Optional)* If you also want smooth road labeled in the same run, tap **`Normal Road · start`** on clean pavement and tap **`End Section`** before approaching the next bump/pothole so impact windows stay clean.
  6. Make sure no section is open (tap **`End Section`** if enabled), then press **`Stop Run`**.
- **Measures:** True pothole/speed-bump frequency bandwidth, peak `g` / `°/s` clipping check, and left-vs-right unilateral signature.

#### Run 5 — `diag_05_tap_check` (~20 s, optional — parked, engine OFF)
- **What to do:** Press **`Start Run`**, lightly tap the left IMU enclosure 3 times (3 s apart), then the right IMU enclosure 3 times (3 s apart), then press **`Stop Run`**. No annotation buttons needed.
- **Measures:** Natural mechanical ringing frequency of your 3D-printed enclosure/bracket.

---

## 4. How We Decide the Final Verdict

Once you collect the 5 run folders in `datagathering/datasets/runs/`, we will run an FFT / Power Spectral Density (PSD) + time-domain script on them and check:

| Check | Keep `50.4 & 51.2 Hz` (Preset `3`) | Action Needed |
|---|---|---|
| **1. Range Clipping** | Peaks stay well below `±30 g` and `±2000 °/s` | If gyro nears `±2000 °/s`, switch to `±4000 °/s`. If accel clips from high-freq ringing, check mount + try preset `4` (`23.9 Hz`). |
| **2. Engine / High-Freq Noise (`30–187.5 Hz`)** | Clean roll-off above `~50 Hz`; `0.5–15 Hz` impacts stand clearly above smooth-road & idle noise | **Switch to preset `4` (`23.9 Hz`)** if heavy `30–150 Hz` energy leaks past the 1st-order `15 Hz` software LPF. |
| **3. Bracket Resonance** | No sharp narrow-band spike above `40 Hz` in `diag_05` / `diag_03` | **Stiffen/tighten the physical mount** before changing filters. |
| **4. Impact Bandwidth** | Pothole/bump energy fits cleanly inside `0.5–15 Hz` | Keep preset `3` (`50.4 / 51.2 Hz`) and tune the **software LPF** cutoff if real wheel-hop energy extends to `~18–20 Hz`. |

---

## 5. What to Change in Firmware ONLY IF Switching to `23.9 Hz` (Preset `4`)

Sample rate stays **`375 Hz` (`IMU_RATE_DIVIDER = 2`)** — only the DLPF preset changes. In [`TrackSenseCapture.ino`](../datagathering/firmware/TrackSenseCapture/TrackSenseCapture.ino), change **one single variable** near the top:

```cpp
constexpr uint8_t IMU_DLPF_PRESET = 4;  // 23.9 Hz accel / 23.9 Hz gyro
```

All hardware register values, Bank-2 read-back verification masks (`0x25` / `0x27`), and host JSON metadata (`accel_dlpf_hz`, `gyro_dlpf_hz`, `dlpf_preset`) update automatically at compile time. Re-upload and re-run **Run 2** and **Run 4** (named `diag_23hz_02_...` and `diag_23hz_04_...`) to compare before/after spectra.

---

## Completed Firmware Improvements
- [x] **Single-variable IMU config & DS-000192 register map in `TrackSenseCapture.ino`:** Refactored into 4 top-level `constexpr` presets (`IMU_ACCEL_RANGE_SEL`, `IMU_GYRO_RANGE_SEL`, `IMU_DLPF_PRESET`, `IMU_RATE_DIVIDER`) with compile-time lookup tables, auto-derived Bank-2 read-back checks, and `sendInfo()` JSON metadata. Verified with host `g++ -Wall -Wextra -Werror` tests and real `xtensa-esp32s3-elf-g++` ESP32-S3 cross-compile.
