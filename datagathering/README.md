# TrackSense data gathering

A local desktop GUI records two ICM-20649 IMUs and NEO-M8N GNSS through ESP32-S3 USB.
It runs on Linux and Windows using Tkinter and pyserial. No route selection, terminal
annotation commands, web server, map, account or internet connection is needed.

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

Configure the NEO-M8N beforehand using u-center or the existing receiver setup tool:
UART **38400 baud, 8N1**, NMEA RMC/GGA at **5 Hz** (200 ms measurement period, navigation
rate 1), unnecessary sentences disabled. Save and power-cycle to verify persistence.
Factory modules may still be at 9600 baud/1 Hz. The firmware does not configure GNSS.
The GUI confirmation waits for fresh valid fixes; it does not calibrate coordinates.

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

## Use the GUI

1. Connect the ESP32, select its serial port, and press **Connect**. Opening the port
   may reset the board. Wait for live readings from both IMUs.
2. Follow [the calibration guide](docs/calibration.md). Park level, engine off,
   physically align/document forward axes and check the mounting attestation.
   Press **Calibrate · 20 s**, keep still and wait for valid GPS latitude/longitude.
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
   unchanged. A reconnect requires recalibration. Changing calibration during a run
   is prohibited. A GPS outage during a run does not stop IMU collection.

The passenger operates the GUI; the driver drives. Disable laptop sleep/USB suspend,
secure the laptop and cable, and reserve battery/disk capacity. Allow several hundred
MB per recording hour plus video; measure actual usage in a trial run.

The preview displays the latest values at 5 Hz, independent of full-rate recording;
it is not a spectrum or a substitute for inspecting high-rate impact signals.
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
| `recording.csv` | Raw 12-channel dual-IMU counts, per-sensor/read-completion timestamps, status/counters, associated GPS ID/time/age/validity, coordinates and speed |
| `annotations.csv` | Point/start/end/undo actions, encounter/physical IDs, MCU marker times and associated GPS; append-only history |
| `run.json` | Name/notes, unique identity, configuration, calibration snapshot, start/end GPS positions, quality, pending markers and final file hashes |
| `raw/calibration.csv` | Original stationary samples used to calculate the saved profile |
| `raw/gnss.csv` | Original RMC epochs including pre-run observations needed for the first bundled rows |
| `raw/nmea.log` | Timestamped NMEA sentences, including GGA quality details and corrupt sentences |
| `raw/serial.bin` | USB bytes received while recording; leading/trailing partial records are possible |
| `raw/diagnostics.jsonl` | Errors, rejected records and annotation requests for recovery/audit |

Device times are 64-bit microseconds since ESP32 boot; host/GNSS UTC are separate.
Left/right reads are sequential, not simultaneous sensor conversions. Polling is
nominally 375 Hz; internal nominal accel/gyro rates are 1125/1100 Hz with approximately
50 Hz hardware low-pass filters. Counts convert to g with /1024 and degrees/s with
/16.4, using the firmware scales saved in `run.json`.

Each read checks sensor power state as well as I2C success. Asleep/reset/disabled
sensors are flagged invalid, with their CSV channels left blank. The existing
`rows_with_bus_error` quality counter includes these invalid sensor reads. Correct
the cause and reconnect rather than silently restarting sensors during a run.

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
