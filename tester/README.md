# TrackSense 3D IMU tester

A separate local desktop application displays the estimated orientations of one or
two ICM-20649 IMUs, with optional experimental XYZ translation for live sensors.
It supports serial input and read-only orientation playback of a saved
`recording.csv`. No GPS fix, web server, browser, GPU library or internet is needed.
The existing data-gathering GUI, firmware behavior and dataset files are preserved.

## Launch on Linux or Windows

Use Python 3.11+, Tkinter and pyserial 3.5, the same dependencies as the recorder.
The launchers reuse `datagathering/.venv` if it exists, or use installed Python.
Follow the [recorder dependency setup](../datagathering/README.md#install-and-launch)
if needed. There is no additional pip dependency for 3D rendering: board geometry,
quaternion rotations, perspective projection and camera movement are computed in
Python and rendered on a Tk canvas.

From this `tester/` directory:

```sh
# Linux
./start_tester.sh
# Or with the recorder's environment:
../datagathering/.venv/bin/python viewer.py
```

```powershell
# Windows PowerShell
.\start_tester.bat
# Or with the recorder's environment:
..\datagathering\.venv\Scripts\python viewer.py
```

The batch launcher can also be double-clicked after dependencies are installed.
On Linux, install the distribution's Tk package if `python3 -m tkinter` fails; on
Windows, enable Tcl/Tk in the official Python installation. Close Arduino Serial
Monitor and the recording GUI before opening the same COM/USB serial port here.
The port selector prioritizes USB devices over legacy `ttyS…` entries; on this
Linux setup choose `/dev/ttyACM0`, then press Connect.

## Connect sensors

If the ESP32 already runs `TrackSenseCapture` and both IMUs initialize, select its
port and press **Connect**. The viewer accepts its raw IMU stream and ignores GNSS
messages; a GPS receiver/fix is not required by this application.

For one IMU, or for a dedicated viewer configuration, upload:

**`firmware/TrackSenseViewer/TrackSenseViewer.ino`**

This is a single-file sketch; no project-specific header or custom Arduino library
is needed. Install **Adafruit ICM20X**, **Adafruit BusIO** and **Adafruit Unified Sensor**.
The checked configuration is Espressif ESP32 core **2.0.17**, **ESP32S3 Dev Module**,
**16 MB flash**, **OPI PSRAM**, and dual core. The connected board uses native USB
on **`/dev/ttyACM0`**: select **USB Mode: Hardware CDC and JTAG** and **USB CDC On
Boot: Enabled** before uploading. This transport has been verified on the board.
For a separate USB-to-UART connector instead, use **USB CDC On Boot: Disabled**
and that connector's serial port. Use a USB data cable.

The viewer firmware polls at nominal **100 Hz**, uses ±30 g / ±2000 degrees/s and
approximately 50 Hz hardware low-pass filters, and streams raw signed counts at
**921600 baud** using the existing `B,` / `I,` protocol. It reports readiness for
each IMU and works with either one or both. Missing/failed measurements remain
flagged and are never interpreted as valid zeros. Its configuration/read checks
match the production sensor settings, using the installed Adafruit library and
checked I2C reads in the sketch.

For short direct connections to Adafruit breakouts, with power disconnected:

| ESP32-S3 | Left IMU | Optional right IMU |
|---|---|---|
| 3V3 | VIN and CS | VIN and CS |
| GND | GND | GND |
| GPIO8 | SDA | — |
| GPIO9 | SCL | — |
| GPIO10 | — | SDA |
| GPIO11 | — | SCL |
| Address | Default `0x68` | `0x69`, AD0 high |

Use printed GPIO labels, short leads, and VIN rather than the breakout's 3Vo output.
Do not ground AD0 if an address jumper ties it high. The two I2C buses are independent:
the right IMU may stay at default `0x68` if `RIGHT_ADDRESS` is changed in the sketch.
INT1/INT2/FSYNC are unused. No QwiicBus EndPoints are required for direct wiring;
the same firmware also works through the full assembly's QwiicBus links. Rewire
only while unpowered, then reset so sensors are initialized again.

Uploading the viewer sketch replaces the flashed program. Re-upload the main
`TrackSenseCapture` sketch before research data collection; 100 Hz viewer output
is not the 375 Hz collection configuration. This tester never creates datasets.

## If Arduino reports duplicate ICM20649 libraries

The older **Adafruit ICM20649 1.0.4** and **Adafruit ICM20X 2.0.7** both supply a
header named `Adafruit_ICM20649.h`. The older standalone library does not have the
DLPF methods used here. Both may remain installed: the sketch first includes
`Adafruit_ICM20X.h` to select the family library, then includes its sensor header.
These are installed Adafruit headers, not custom project files. Keep their order.
If the sketch was already open while files changed, close/reopen it before Verify.

ICM20X 2.0.7 also has a gyro-filter setter bug: it targets the accelerometer
configuration register. Both project sketches configure the correct gyro register
explicitly and retain register readback validation. The installed libraries are
unchanged. Do not remove the readback check or accept the wrong gyro configuration
as a workaround.

## If Arduino Serial Monitor is blank

Close the viewer and recorder so only Serial Monitor owns the serial port. For the
USB-to-UART connector, use USB CDC On Boot **disabled**, the actual `/dev/ttyUSB…`
or COM port, **921600 baud**, and **Newline** line endings. Send `INFO` or press
RESET once after opening the monitor. With no initialized IMUs, the firmware also
repeats its `B,` status every two seconds, with `left_ready`/`right_ready` false.
With an initialized IMU, `I,` sample records appear continuously. False readiness
means inspect sensor power, address and I2C wiring; do not interpret it as missing
USB output.

If using the native USB connector instead, enable **USB CDC On Boot**, upload with
that setting, and select the resulting native serial port (often `/dev/ttyACM…`).
The USB-to-UART and native USB connectors are different transports. N16R8 specifies
memory capacity, not which USB connector is present. A board photo/printed labels
can identify the connectors.

If Linux does not list an ESP32/USB-UART device at all, test the ESP32 with USB only
(disconnect IMU wiring while unpowered), use a known data cable and another port,
then check `python3 -m serial.tools.list_ports -v` and `lsusb`. `/dev/ttyS…` entries
are not the expected USB device. A missing USB device must be resolved before
sensor output or the 3D viewer can be checked.

For I2C diagnosis, send **`SCAN`** with Newline selected. `D,` records inspect the
left and right buses at `0x68`/`0x69`. A connected ICM-20649 should acknowledge and
report `whoami:225` (`0xE1`). In this configuration the low six bits of `gyro_config`
should be 29 (`0x1D`) and `accel_config` 31 (`0x1F`). A value of −1 means the register
could not be read. Request scans while diagnosing, not during an acquisition-rate
check, because diagnostic output can interrupt normal timing.

For one left IMU, `left_ready:true`, `right_ready:false` is correct.
`sensors_ready` indicates whether **both** sensors initialized and can therefore
remain false in that setup; the 3D viewer uses the individual readiness flags.

If the models appear but readouts say no measured samples, check the selected
port and the persistent notice below the view. If readings are all zero, the
viewer cannot initialize orientation from gravity and explains that the sensor
power/configuration should be checked. On the connected board, a sensor-only reset
was observed: the ICM still acknowledged at `0x68` but its configuration reverted
to defaults and readings became zero. Resetting the ESP32 reinitialized the IMU
and restored measurements. Always change wiring while unpowered; after reconnecting
or powering an IMU, reset the ESP32 before connecting the viewer. Initialization
is performed at firmware startup, not automatically after a sensor power loss.
If this repeats without rewiring, inspect power and connector stability.

## Camera and inspection controls

| Action | Mouse control | Keyboard/button alternative |
|---|---|---|
| Orbit around the scene | Left drag | Focus the canvas, then arrow keys |
| Pan sideways/up/down in the camera plane | Right/middle drag or Shift + left drag | Shift + arrow keys |
| Zoom | Mouse wheel; Linux wheel up/down also supported | Zoom +/− buttons, or +/− keys |
| Exact axis view | — | +X, −X, +Y, −Y, +Z, −Z buttons |
| Restore framing | — | Home button or H key |
| Inspect one board without occlusion | — | Show: Both / Left / Right |
| Hold a pose for inspection | — | Freeze display; Resume display to catch up |
| Estimate XYZ displacement | — | Calibrate gyro, then Start XYZ estimate |
| Clear experimental displacement | — | Reset XYZ |

Axis buttons place the camera on the named positive/negative world axis looking
toward the current camera target. At top/bottom views the camera remains defined;
it does not divide by a vanishing world-up cross product. Home centers the selected
sensor or both sensors and restores zoom. If panning moves objects off screen,
Home recovers them. Camera movement never changes the sensor orientation estimate.

Both board models have red **X**, green **Y** and blue **Z** local axes. The world
grid and axes stay fixed. The optional yellow arrow is the measured specific-force
vector transformed into world coordinates; it includes gravity and is capped in
display length at 3 g. Numeric acceleration is not capped. Numbers show g, raw
degrees/s and estimated roll/pitch/relative yaw. Missing/stale sensors are gray;
unreceived measurements are not presented as measured default values.

Freeze stops display updates only. The acquisition thread continues reading every
frame and updating orientation, and pan/orbit/zoom still work on the frozen pose.
Resume displays the current estimate. Disconnect/stream failures retain a clearly
marked last pose rather than claiming the sensor remains live.

## Orientation and gyro calibration

The viewer initializes tilt from gravity when acceleration magnitude is between
0.8 and 1.2 g. It integrates gyroscope samples using each IMU's own device timestamps
and normalized quaternions, with gravity feedback while acceleration passes that
gate. This avoids Euler-angle rendering singularities, but the displayed Euler
numbers still have conventional angle wrapping/singularities near vertical poses.
Linear acceleration can contaminate gravity even inside the gate: this is a
diagnostic attitude estimate, not a validated navigation/vehicle-motion solution.

**Calibrate gyro · 20 s** captures stationary samples from every initialized IMU
(only the connected one if there is one). Keep them still; GPS is not needed.
The shared recording calibration checks reject motion, bad gravity, missing reads
and sample gaps. A successful calibration subtracts each gyro's measured bias and
reinitializes its relative heading. A failed attempt retains the previous bias
and displays the rejection. Disconnect/restart clears the live calibration.

This viewer does **not** apply the recorder's mounting-level rotation to the model:
the purpose is to see the board's physical tilt. Its calibration is session-only,
not a replacement for the saved production calibration. The full recorder still
requires both IMUs and GPS confirmation; its default acceptance rules are unchanged.

**Reset relative yaw** sets the displayed heading reference to zero while retaining
tilt. It is separate from camera Home. Six-axis IMUs cannot establish true north or
drift-free yaw, or infer the initial yaw difference between two stationary boards.
Start from a known physical forward alignment when comparing relative headings.
A sensor-time gap longer than 0.2 seconds reinitializes orientation
from usable gravity and reports that heading restarted. Unknown/backward clocks
stop the source; a reported new firmware boot clears estimates/calibration visibly.
The quality line retains a pose-gap-reset count even after the immediate reset
message has passed.

Without XYZ capture, models rotate at fixed illustrative locations. The optional
experimental feature below makes the models translate using integrated acceleration;
it does not claim an accurate physical trajectory. Reliable free-space position
tracking requires an independent position reference and a separate estimation design.

## Experimental XYZ translation

This mode moves the **board model itself** in X/Y/Z, and shows estimated displacement
in centimetres. It uses the existing acceleration/gyro stream; no new firmware upload
or extra sensor is required. It is a live diagnostic experiment, not a measurement
of actual distance, navigation or research dataset preparation.

1. Keep the sensor(s) stationary and run **Calibrate gyro · 20 s**. XYZ start remains
   disabled until calibration succeeds and live orientation readings are valid.
2. Press **Start XYZ estimate**. Keep every available IMU still for the **two-second
   origin capture**. The status counts down. Movement, sample gaps or bad readings
   reject this capture; correct the cause and start again.
3. When the status says **move now**, gently translate the sensor along X, Y or Z
   for up to **five seconds**. The models move relative to their origin markers;
   numeric `XYZ estimated [cm]` values update alongside them. Start from rest.
4. **Stop XYZ estimate** ends early and retains the last experimental displacement.
   Capture also stops after five seconds, at a one-metre estimate limit, or when
   measurements/timing become invalid. These are demonstration bounds, not sensor
   accuracy guarantees or automatic corrections of drift.
5. **Reset XYZ** clears displacement and velocity. Start another estimate to capture
   a new stationary origin. **Home** reframes the current model positions without
   resetting the estimate; use it if a model moves out of view.

Keep the board's orientation roughly fixed for the clearest translation check.
The XYZ coordinates belong to the viewer's gravity/relative-heading frame, not to
the camera or a geographic map. Rotating/panning the camera does not alter them.
Models are enlarged for visibility: three scene units correspond to one metre of
estimated translation, while board mesh dimensions/layout are illustrative.

During the origin capture, stationary acceleration is transformed into the world
frame to obtain a gravity/constant-offset reference. During the short tracking
window, acceleration is rotated with the estimated attitude, that reference is
subtracted, and the result is integrated into velocity and displacement using
device timestamps. Attitude uses the calibrated gyro during this window instead
of gravity feedback, so translation acceleration is not immediately interpreted
as tilt. There is no artificial spring, damping or automatic zero-velocity rule
that would silently treat constant-velocity motion as rest.

This is still approximate. A stationary tare is not a full accelerometer calibration;
sensor bias, changing attitude errors and noise accumulate into substantial position
drift. For example, a residual 0.01 g acceleration error creates roughly 20 cm of
displacement error after two seconds. Rotation combined with translation can make
the estimate especially poor. Returning the board to its physical starting point
will not necessarily return the model to zero. Reset and repeat short captures.

Freeze holds the displayed pose/position while acquisition and any active capture
continue. Starting XYZ resumes the display if it was frozen. Resetting relative yaw
or starting gyro calibration cancels the old XYZ estimate because its frame/bias
reference would change. Device restart/disconnect also ends estimation. Existing
recordings remain read-only; XYZ capture is disabled during replay and no positions
are added to training data, GPS records or run manifests.

## Replay a recording

Press **Open recording…** and select a run's `recording.csv`; its `run.json` must
be in the same directory. Replay runs in timestamp order at recorded time scale,
using saved gyro biases when present. It reads original raw sensor columns, not
the bundled GPS fields, and does not edit or create run files. The saved mounting
rotation is intentionally not applied, so original board tilt remains inspectable.
Use Freeze for inspection or Stop/Disconnect to stop replay. Live calibration is
disabled for replay. Replay ends at the last pose; open the file again to replay it.

## Verification

Run from the TrackSense root with Tk available:

```sh
python -m unittest discover -s tester/tests -v
python -m unittest discover -s datagathering/tests -v
```

The viewer tests cover known gravity/yaw rotations, bias subtraction, gravity
convergence, acceleration gating, gap/reset handling, all six camera views, pan,
zoom bounds, malformed samples, one-sensor calibration without weakening the
recorder's two-sensor requirement, serial faults, read-only replay and actual Tk
mouse/button events including frozen-view inspection.

Tests use simulated measurements, not physical hardware. The Tk test skips when
no desktop/Tk exists. Before trusting the installation, verify sensor identity,
signed axes and still/slow-rotation responses on the actual board. Validate timing,
gyro bias stability and gravity feedback under your intended motions. The main
data-gathering hardware acceptance checklist still applies to research recordings.

Verified December 1, 2026:

- **10 viewer tests passed on Linux**, Python 3.14.10 / Tcl-Tk 8.6.16 / pyserial 3.5.
- **10 viewer tests passed on Windows Python under Wine**, official Windows Python
  3.11.9 / Tcl-Tk 8.6.12 / pyserial 3.5. Real Windows Tk widgets were exercised;
  this does not verify physical Windows USB/COM hardware or drivers.
- **11 recorder regression tests passed on Linux** after extending the shared
  stationary-calibration helper to select viewer sensors explicitly. Its default
  remains both sensors; the recorder's validation was not relaxed.
- The current native-USB viewer firmware compiled for ESP32-S3 with the settings
  above: **287,845 bytes** program storage, **19,468 bytes** static global data. Runtime allocations
  are additional. Firmware formatting, Python syntax and Linux launcher syntax passed.
- The duplicate-library failure was reproduced with the installed standalone
  ICM20649 1.0.4 and ICM20X 2.0.7 libraries. Both viewer and recording sketches
  compile with both still installed after selecting the family header first.
  The viewer sketch is one `.ino` file with no project-specific headers.

Those automated checks used simulated sensors. A subsequent physical check on
December 1, 2026 verified the connected ESP32-S3 on `/dev/ttyACM0`, native USB
output, ICM-20649 identity `0xE1` at left address `0x68`, and the corrected gyro/accel
register values 29/31. The corrected firmware was uploaded and 302 sample records
were received in an approximately three-second check, with no left-sensor read
errors. A separate viewer-worker check accepted the live left sensor, identified
the missing right sensor, and reported zero rejected records and no sequence gaps
over its short observation interval. The cumulative missed-slot counter was
nonzero from earlier USB/diagnostic activity; sustained timing and calibrated
accuracy still require the planned hardware acceptance checks.

No research dataset, prepared data, or removed initial-experiment code was created.

A subsequent live-render check addressed the port default and zero-reading case.
The UI now prioritizes USB ports, reports zero readings with a reset action, and
survives connection failure before any sensor snapshot exists. **12 viewer tests**
and **11 recorder regression tests** passed on Linux after these changes. The
firmware's reported readiness alone is not proof that a sensor has retained its
configuration after an independent power interruption.

The XYZ extension passes **18 tests on Linux and Windows Python/Tk under Wine**.
Added checks cover acceleration integration along every axis, constant-velocity
continuation, no displacement from ideal rotation alone, stationary reference
subtraction, attitude-feedback gating, time/displacement limits, origin rejection,
missing samples, and actual GUI board-coordinate movement/freeze/reset. The
translation tests use known synthetic motion; physical distance accuracy is not
validated and is not claimed.
