# TrackSense data gathering

A local desktop GUI records two ICM-20649 IMUs and NEO-M8N GNSS through ESP32-S3 USB.
It runs on Linux and Windows using Tkinter and pyserial. No route selection, terminal
annotation commands, web server, account or internet connection is needed for recording.
An optional Location tab displays an online map when tiles are available.

**Connect → calibrate → confirm IMU + GPS → Start Run → tap labels → Stop Run.**

The separate [3D tester](../tester/README.md) is available for orientation inspection.
Dataset preparation and model training are deferred. No `prepared/`
folder is created. Existing recordings from the earlier terminal prototype remain
untouched; the new GUI writes to `datasets/runs/`.

The recorder contains no 3D renderer or XYZ position estimator. It retains the
continuous measured acceleration/gyro channels, not just their peaks. The recorder
requires `TrackSenseCapture` firmware; even a two-IMU tester stream is rejected.

## Hardware and firmware

See [the board-connections guide](docs/board-connections.md) for complete wiring.

```text
Left IMU  <-> wheel EndPoint <== Cat5e ==> cabin EndPoint <-> ESP32 I2C0
Right IMU <-> wheel EndPoint <== Cat5e ==> cabin EndPoint <-> ESP32 I2C1
NEO-M8N   <---------------- UART2 ---------------------> ESP32
Laptop    <---------------- USB ----------------------> ESP32
```

| Function | GPIO | Connection |
|---|---:|---|
| Left SDA / SCL | 8 / 9 | Left cabin QwiicBus EndPoint |
| Right SDA / SCL | 10 / 11 | Right cabin QwiicBus EndPoint |
| GPS RX / TX | 18 / 17 | NEO-M8N TX / RX, following the working test |
| Ground | GND | Common ground |

Use four EndPoints total. The Cat5e links carry differential I2C, not Ethernet/IP;
never connect them to a network switch or PoE. Follow the exact EndPoint board's
power/RJ45 pinout. Check far-end supply voltage, pull-ups and cable integrity. Keep
local single-ended I2C leads short. The firmware uses 400 kHz buses and left `0x68`,
right `0x69`; change `RIGHT_ADDRESS` if your independent right bus uses default `0x68`.

Upload `firmware/TrackSenseCapture/TrackSenseCapture.ino` using Arduino IDE 2.
Install **Adafruit ICM20X**, **Adafruit BusIO** and **Adafruit Unified Sensor**.
The sketch includes the ICM20X family header first to avoid selecting the older
standalone ICM20649 library when both are installed; preserve that include order.
The previously verified build used ESP32 core 2.0.17, ESP32S3 Dev Module, 16 MB flash,
OPI PSRAM and dual-core operation. For the connected board's native `/dev/ttyACM0`
port, use **USB Mode: Hardware CDC and JTAG** and **USB CDC On Boot: Enabled**.
For a separate USB-to-UART connector, use USB CDC On Boot **disabled** instead.
Use 921600 baud and close Arduino Serial Monitor before connecting the GUI.
Native USB transport was verified with the viewer; the full recording assembly
still requires its own hardware acceptance checks.

Recheck these Tools settings before every upload: Arduino previously rebuilt with
CDC disabled, which left native USB application output blank. The independent USB
disconnect/error -71 observed on Linux still requires cable/connector/power checks.

The team preconfigures and saves the NEO-M8N settings in u-center. The ESP32
**only receives** GPS at **38400 baud, 8N1**, expecting **5 Hz RMC/GGA**. It sends
no UBX commands, probes no other baud and changes no satellite settings. INFO says
`gnss_mode: preconfigured-receive-only`; this does not certify receiver settings
or a valid fix. See [GPS configuration](docs/gps-configuration.md) for verification.
The laptop/ESP32 connection remains **921600 baud**, independently of GPS.

This revision requires the matching laptop code: firmware protocol **schema 2**,
`tracksense-capture-2`, and run manifest schema **3**. Old recordings are untouched.

Use 3.3 V logic. Check whether your GNSS breakout actually accepts 5 V at VCC; a bare
receiver is different. Start with laptop USB power. Do not combine external 5 V and
USB without checking the board's isolation/backfeed arrangement. Secure all vehicle
wiring clear of steering, suspension travel, heat and rotating components.

## Install and launch

Use Python **3.11 or newer**. Only pyserial is a pip dependency; Tkinter is a Python
GUI component. The dataset location is anchored to this project, regardless of the
terminal's current directory.

Linux:

```sh
cd ~/Documents/school/TrackSense/datagathering
python3 -m venv .venv
.venv/bin/python -m pip install -r laptop/requirements.txt
./start_gui.sh
```

If `import tkinter` fails, install your distribution's Tk support first: on
Debian/Ubuntu, `sudo apt install python3-tk python3-venv`; on Arch, `sudo pacman -S tk`.
Check with `python3 -m tkinter`. If the serial port reports permission denied, use
your distribution's serial-access group (often `dialout` or `uucp`), then sign out
and back in. Do not run the GUI as root or make device nodes world-writable.

Windows PowerShell, inside `TrackSense\datagathering`:

```powershell
py -3 -m venv .venv
.venv\Scripts\python -m pip install -r laptop\requirements.txt
.\start_gui.bat
```

Install official Python with **Tcl/Tk and IDLE** enabled. If needed, modify the Python
installation to add that component. Check with `py -3 -m tkinter`. The batch launcher
can also be double-clicked after setup; PowerShell activation is not required.
Install the board's USB-UART driver if its COM port is missing.

Direct launch: `python laptop/gui.py`. The old `python laptop/record.py` now launches
the same GUI; its previous CLI arguments/session JSON workflow have been retired.
For a different storage root: `python laptop/gui.py --output /path/to/datasets/runs`.

## Test live sensors before recording

1. Close Arduino Serial Monitor and the separate tester so the serial port is free.
   Launch the GUI, select the ESP32 port and press **Connect**.
2. The **Live Sensors** tab opens first. It shows separate left/right acceleration
   (g) and rotation (degrees/s) values, four six-axis graphs and GPS coordinates.
   No calibration or Start Run is needed; viewing alone creates no dataset run.
3. Connect one or both IMUs before powering up. Keep connected sensors still: acceleration magnitude
   should be about 1 g and rotation near zero. Gently tilt/rotate the left IMU,
   then the right; only the corresponding panel should respond to that movement.
4. Put the GPS antenna outdoors with a clear sky view. Wait for valid latitude,
   longitude and speed, and compare coordinates with a known location. The team
   must save the receiver settings beforehand; see its setup above. The optional
   **Location** tab adds an online map. Loss of valid fixes clears current coordinates
   within one second and marks any retained map position as last known.
5. Press **Disconnect**: live values and coordinates should clear. Reconnect to
   repeat. Power down before changing sensor wiring. The capture firmware
   streams with either IMU initialized at boot. The missing channel has no values
   or graph trace. Restart the ESP32 after adding a sensor; hot-plug discovery is not supported.
6. Open **Recording setup** for baseline capture, report and confirmation.
   Annotation buttons, Start/Stop, speed and activity feedback are shared across all
   tabs, so you can inspect live impacts while labeling. Switching tabs keeps acquisition running.

Single-IMU mode works for live testing, and optional overrides in **Recording setup**
(`Allow without GPS`, `Allow single IMU`, and `Allow without calibration`) allow bench,
indoor, degraded-hardware, or mobile runs when full prerequisites cannot be met. All
three overrides are unchecked by default to protect standard road surveys, require at
least one initialized IMU on the ESP32, and are recorded explicitly in `run.json`
(`capture_options`, `active_imus_at_start`, `gps_ready_at_start`, `calibrated_at_start`).
The serial protocol retains both channel slots and uses a zero validity flag for the
missing IMU; the laptop converts those measurements to blanks, never valid zero readings.
Firmware INFO `sensors_ready` means at least one sensor initialized and streaming is
available.

Each IMU display expires after 0.5 seconds without fresh samples. GPS display
freshness is independent of IMU health; recording still requires both IMUs and GPS.
Graphs retain full-rate six-axis samples for a rolling 10 seconds and redraw at up
to 20 FPS. Pixel min/max rendering preserves narrow peaks. Hidden/minimized graphs
stop display work; returning starts a fresh visible history. The bounded preview
queue may show a gap if the GUI falls behind; it never removes recording samples.

## Use the GUI

1. Connect the ESP32, select its serial port, and press **Connect**. Opening the port
   may reset the board. Wait for live readings from both IMUs.
2. Follow [the calibration guide](docs/calibration.md). Park level, engine off,
   physically align/document forward axes and check the mounting attestation.
   Press **Capture stationary baseline · 20 s**, keep still and review the automatic
   results window. It reports both IMUs even if one fails; **View baseline report**
   reopens it. Wait for valid GPS latitude/longitude before confirmation.
3. Press **Confirm IMU + GPS** when enabled. It requires a stable baseline, unchanged
   stationary pose and five distinct valid GPS fixes at the configured output rate.
4. Use the automatic name **Run 1**, **Run 2**, etc., or edit it. Notes are optional.
   Press **Start Run**. The GUI prints the actual save path and records continuously.
5. Tap **Pothole** or **Speed Bump** for point encounters. **Normal Road** and
   **Bad Road** start sections; switching between them ends the preceding section.
   **End Section** closes it. Point markers can coexist with a section; mixed
   conditions still require later review. Unmarked intervals remain unlabeled.
6. **Undo Last Label** adds a reversal record; original annotations are preserved.
   An optional Defect ID (such as PH-001) associates repeated passes with one physical
   feature. It is not required while driving and may be established during review.
7. Press **Stop Run**. Any active section ends automatically. The software waits up
   to two seconds for marker acknowledgements, flushes files, hashes them and shows
   a summary. Missing acknowledgements mark the run interrupted.
8. Record another run with the same confirmed calibration only if the mounts remain
   unchanged. After an unexpected disconnect or restart when you cannot stop for 20 s,
   press **Apply previous baseline** to reload the last saved baseline (`last_baseline.json`)
   and resume immediately; reused runs are flagged with `baseline_reused: true` in `run.json`.
   Changing calibration during a run is prohibited. A GPS outage during a run does not stop
   IMU collection.

The passenger operates the GUI; the driver drives. Disable laptop sleep/USB suspend,
secure the laptop and cable, and reserve battery/disk capacity. Allow several hundred
MB per recording hour plus video; measure actual usage in a trial run.

Numeric/status values refresh at 5 Hz; graphs consume full-rate samples through a
separate bounded display path and draw at up to 20 FPS. This is not a spectrum.
Stationary calibrated Z should be about +1 g. Calibration does not remove gravity.

## Where the data go

```text
datagathering/datasets/runs/
  run_001/
    recording.csv
    annotations.csv
    run.json
    raw/
      calibration.csv
      gnss.csv
      nmea.log
      serial.bin
      diagnostics.jsonl
  run_002/
```

The software never overwrites an existing run. Names are editable display metadata;
folders use the next available run number and `run.json` contains a unique run ID.
Attach dashcam files under `video/` inside the applicable run when needed; the GUI
neither captures nor automatically aligns video.

| File | Contents |
|---|---|
| `recording.csv` | Independent six-axis IMU samples in up to 12 columns, FIFO depths, read timestamps, status/counters, associated GPS ID/time/age/validity, coordinates and speed |
| `annotations.csv` | Point/start/end/undo actions, encounter/physical IDs, MCU marker times and associated GPS; append-only history |
| `run.json` | Name/notes, unique identity, configuration, calibration snapshot, start/end GPS positions, quality, pending markers and final file hashes |
| `raw/calibration.csv` | Original stationary samples used to calculate the saved profile |
| `raw/gnss.csv` | Original RMC epochs including pre-run observations needed for the first bundled rows |
| `raw/nmea.log` | Timestamped NMEA sentences, including GGA quality details and corrupt sentences |
| `raw/serial.bin` | USB bytes received while recording; leading/trailing partial records are possible |
| `raw/diagnostics.jsonl` | Errors, rejected records and annotation requests for recovery/audit |

Device times are 64-bit microseconds since ESP32 boot; host/GNSS UTC are separate.
Both ICM-20649 accelerometers and gyros use **hardware divider 2**, nominally
1125/(1+2) = **375 Hz**, with 50.4/51.2 Hz DLPFs, ±30 g and ±2000 dps.
Counts convert to g with /1024 and degrees/s with /16.4. Datasheet register prose
also rounds the gyro base to 1.1 kHz; its DLPF table specifies 1125 Hz. Actual
part clocks differ: use the measured **left/right rates**, not an exact 375 Hz assumption.

The ESP32 drains each sensor FIFO independently. A transport row can contain a
sample from either or both sensors; **row count is not per-IMU sample count**.
`left_ok`/`right_ok` mean **1=new sample, 0=no sample, -1=channel fault**. Missing
axes become CSV blanks. Never treat a blank as zero or forward-fill it for training.
`left_fifo_bytes`/`right_fifo_bytes` preserve the byte counts before each read;
12 bytes comprise accel XYZ followed by gyro XYZ. `left_us`/`right_us` timestamp
FIFO read starts for valid samples, **not conversion times**. FIFO depth exposes
buffered samples, so timestamps need latency review when backlog grows. Two values
in one row are not proof of simultaneous conversion. Align streams in preprocessing.

FIFO overflow, failed health checks or short I2C reads stop that channel until
ESP32 restart. This preserves framing; there is no silent FIFO reset or invented
replacement sample. `acquisition_faults`, sequence gaps and queue drops expose
failures; the historical quality key `rows_with_bus_error` counts fault rows.
Calibration requires enough actual samples from each side and rejects faults/gaps.

The main table attaches the most recent RMC **received at or before** each left-IMU
read. Age is explicit; after one second or an invalid fix, location/speed are blank
and `gps_valid=0`. No future observation is attached to an earlier sample, and no
indefinite last-speed filling occurs. This is a reception-time association, not
precision GNSS solution-time synchronization. Keep the original GNSS epochs for
later latency-aware alignment/interpolation. Point annotations need video review
because human reaction and transport delays differ from the actual wheel impact.

A `run.json` exists as soon as the run starts and is updated about once per second.
A crash may leave status `recording`; treat it as incomplete. Disconnects/errors
preserve written data and mark the run failed when possible. Closing the GUI during
a run offers to stop and save. Power loss can lose the latest unflushed bytes. Disk
write errors are reported; preserve the entire folder if finalization fails.

## Before accepting a run

A clean stop is not a research-quality certification. Check sample gaps, bus errors,
near-rail counts, GPS coverage and measured IMU/GPS rates in `run.json`. Review the
annotations and video, and copy each closed run to a second drive before deleting
anything. Verify hashes after copying. Raw locations/video may identify people and
routes; keep them in approved restricted storage. Datasets are ignored by Git.

See [dataset organization](docs/dataset-plan.md) and [verification](docs/verification.md).
The [code review](docs/code-review.md) records the fixes, specifications and
remaining two-QwiicBus-link acceptance work.
Run focused software checks with:

```sh
.venv/bin/python -m unittest discover -s tests -v
# Windows: .venv\Scripts\python -m unittest discover -s tests -v
```

GUI tests need a desktop/Tk and skip when unavailable. Hardware acceptance still
requires the actual board, full cable lengths, GNSS antenna and installed mounts.

## Activity feedback, maps and accidental disconnection

The shared activity panel distinguishes **Requested** labels from **Logged** labels:
Logged means the ESP32 returned its marker timestamp. It does not mean a machine
learning model detected a pothole. The panel retains 500 lines; in smaller windows,
it becomes a one-line status with **Open activity log**. Original annotation history
and requests remain in the run files independently of that display.

The Location tab uses native Tk PNG tiles; no additional Python package is required.
Only the map needs internet. Tile/DNS failures hide the basemap, while coordinates,
GPS-reported speed, graphs, labels and recording keep working. Retry manually after
restoring internet. No tile requests start while Location is hidden. Visible tiles
are cached for seven days under `~/.cache/TrackSense/tiles` (or Windows
`%LOCALAPPDATA%/TrackSense/tiles`). Viewed tile areas are sent to OpenStreetMap;
attribution is visible. There is no offline-area download feature.

USB loss or stream timeout automatically closes an active run as failed/interrupted,
without requiring Stop Run. Complete received records are flushed and hashed. The
manifest records the last received sample time, open section and pending markers;
any incomplete serial tail remains in `raw/serial.bin` and is counted in the manifest,
not appended as a corrupt CSV row. An open section is retained for review; software
does not fabricate an ESP32 end acknowledgement after the device disappears.
Reconnect for a new baseline/run. Periodic flush/fsync and atomic manifest replacement
run approximately once per second, plus finalization on detected disconnection.

This cannot recover bytes never received from the ESP32, guarantee writes to a full/
failing disk, or save all unflushed buffers after a forced process kill or power loss.
Preserve the entire run folder on any finalization error. Run files are appended
during acquisition, not held only in memory until Stop Run.
