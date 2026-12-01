# TrackSense

TrackSense records **two ICM-20649 IMUs and one NEO-M8N GNSS receiver** through an
ESP32-S3 N16R8 connected to a Linux or Windows laptop by USB. A passenger starts
runs and taps defect labels while recording continues.

The collection software saves acceleration and angular velocity from both IMUs,
GNSS speed/location, timestamps and annotations. It does not run classification,
3D rendering or XYZ position estimation. Acceleration X/Y/Z is measured data;
position X/Y/Z is not measured by an IMU and is unnecessary for this collection.

## 1. Connect the full assembly with power off

Use **four QwiicBus EndPoints**, two per link, and two straight-through Cat5e/Cat6
RJ45 cables:

```text
GPIO8/9   → cabin EndPoint → RJ45 cable → remote EndPoint → LEFT IMU
GPIO10/11 → cabin EndPoint → RJ45 cable → remote EndPoint → RIGHT IMU
GPIO18 RX ← NEO-M8N TX       GPIO17 TX → NEO-M8N RX
Laptop USB ↔ ESP32
```

| ESP32 printed pin | Connect to |
|---|---|
| 8 | Left cabin EndPoint SDA |
| 9 | Left cabin EndPoint SCL |
| 10 | Right cabin EndPoint SDA |
| 11 | Right cabin EndPoint SCL |
| 3V3 / GND | Cabin EndPoint 3.3 V / GND, using the documented power scheme |
| 18 / 17 | GNSS TX / RX; share GND |

Connect each remote EndPoint to its IMU using Qwiic/STEMMA QT. Firmware defaults
are **left 0x68, right 0x69**; set the right IMU AD0/address jumper high. Because
the buses are independent, both may use 0x68 if `RIGHT_ADDRESS` is changed to match
before upload. Wire by printed signals, not cable colors or physical pin position.

These RJ45 links carry differential I2C. Never connect them to a network switch or
PoE. Check GNSS breakout power ratings separately. Measure remote voltage under
load and verify the regulator can supply the assembly. Follow the full
[wiring and power guide](datagathering/docs/board-connections.md).

## 2. Upload the recording firmware in Arduino IDE

Open [TrackSenseCapture.ino](datagathering/firmware/TrackSenseCapture/TrackSenseCapture.ino).
Install Espressif **esp32 core 2.0.17** and the **Adafruit ICM20X**, **Adafruit BusIO**
and **Adafruit Unified Sensor** libraries. No custom project headers are required.
Keep the sketch's Adafruit include order if an older ICM20649 library is installed.

For the native USB connector used in our single-IMU check:

| Arduino Tools option | Value |
|---|---|
| Board | ESP32S3 Dev Module |
| Flash Size | 16 MB |
| PSRAM | OPI PSRAM |
| USB Mode | Hardware CDC and JTAG |
| USB CDC On Boot | **Enabled** |
| Upload Mode | UART0 / Hardware CDC |
| Arduino Runs On | Core 1; retain dual-core operation |

Select the ESP32 port (`/dev/ttyACM0` on the tested Linux setup; a COM port on
Windows), then upload. A separate USB-to-UART connector uses different USB CDC
settings: see the [detailed setup](datagathering/README.md#hardware-and-firmware).
**Close Serial Monitor before opening the recorder.** Only one program should
read the port. Re-upload the capture sketch after using the separate tester.

Configure the NEO-M8N separately for **38400 baud, 8N1, 5 Hz RMC/GGA output** and
verify the settings persist after power cycling. The ESP32 forwards NMEA; it does
not configure the GNSS receiver. Factory defaults may differ.

## 3. Install and launch the laptop GUI

Use Python **3.11+** with Tkinter. Setup is needed once.

Linux:

```sh
cd ~/Documents/school/TrackSense/datagathering
python3 -m venv .venv
.venv/bin/python -m pip install -r laptop/requirements.txt
./start_gui.sh
```

Windows PowerShell, from your `TrackSense\datagathering` folder:

```powershell
py -3 -m venv .venv
.venv\Scripts\python -m pip install -r laptop\requirements.txt
.\start_gui.bat
```

On later launches, run `start_gui.sh` or double-click `start_gui.bat`.
If Tk is missing, install `tk` on Arch, `python3-tk` on Ubuntu/Debian, or enable
Tcl/Tk in the Windows Python installer. See [installation help](datagathering/README.md#install-and-launch).

## 4. Record a run

1. **Connect** to the ESP32 port. Wait for both IMUs to show live data.
2. Park on level ground, engine off, with rigid mounts and aligned forward axes.
   Check the mounting checkbox, press **Calibrate · 20 s**, and remain still.
3. Wait for current GPS latitude/longitude outdoors. Press **Confirm IMU + GPS**
   when enabled. GPS readiness is a valid-fix check, not coordinate calibration.
4. Keep the default **Run 1**, **Run 2**, etc., or type a name. Press **Start Run**.
5. Tap **Pothole** or **Speed Bump** at encounters. **Normal Road** and **Bad Road**
   start sections; switching ends the previous section. Use **End Section** or
   **Undo Last Label** as needed. Unmarked time remains unlabeled.
6. For repeated passes over one defect at different speeds, reuse its optional
   **Defect ID**, such as `PH-001`. Review timing/location against video later.
7. Press **Stop Run**, wait for the save summary, inspect quality, and back up the
   entire run folder. Start another run only while mounts remain unchanged.

Reconnecting requires calibration again. A GNSS outage during a run leaves invalid
GPS fields while IMU recording continues. A USB/device failure preserves written
data and marks the run failed when possible. Reconnect and start a new run.
The passenger operates the GUI; keep the laptop awake and secure the USB cable.

## 5. Find the datasets

Default location: `TrackSense/datagathering/datasets/runs/`.

```text
run_001/
  recording.csv         # both IMUs + associated GNSS in each row
  annotations.csv       # labels, event times, Defect IDs and associated GNSS
  run.json              # name, device settings, calibration, quality, hashes
  raw/
    calibration.csv
    gnss.csv
    nmea.log
    serial.bin
    diagnostics.jsonl
run_002/
```

Each run gets a new folder. Raw counts stay unchanged. Calibration is saved in
`run.json` for reproducible processing; the live preview uses it. Stationary,
leveled Z is approximately **+1 g**, because gravity is retained.

`recording.csv` bundles both IMUs and the latest eligible GNSS reception, with
fix validity and age. The original GNSS/NMEA files remain available for later
alignment. GNSS reception time and button timestamps are approximate indicators
of defect location; they do not pinpoint the wheel impact. Use Defect IDs and
reviewed video to group repeated passes. Dataset preparation happens later;
no `prepared/` folder is needed now. See the [dataset guide](datagathering/docs/dataset-plan.md).

## Troubleshooting and verification

- **Blank native USB output:** enable USB CDC On Boot and upload again. Choosing
  the option without re-uploading does not change the installed program.
- **Port busy or data disappearing:** close Serial Monitor, tester and other
  serial programs before connecting the recorder.
- **USB disconnects / Linux error -71:** inspect the USB cable, connector, laptop
  port and supply. This error alone does not identify one physical cause.
- **Sensor acknowledges but reads zeros:** it may have reset into sleep. Correct
  wiring/power, then reset the ESP32. Capture firmware flags asleep/disabled sensors
  as invalid; it does not silently recalibrate or restart them during a run.
- **Confirm disabled:** both IMUs, a stationary baseline and fresh stationary
  5 Hz GNSS fixes are required. Follow the [calibration guide](datagathering/docs/calibration.md).
- **Only one IMU attached:** use the optional [tester](tester/README.md).
  Research recording requires both IMUs and the capture firmware.

The two-QwiicBus-link design is supported by the reviewed specifications and
software checks. It still needs a sustained test with both sensors, actual cables
and GNSS before field collection. See the [code review](datagathering/docs/code-review.md)
and [verification record](datagathering/docs/verification.md). The optional `tester/`
program stays separate from the recorder and its datasets.
