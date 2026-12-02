# Verification

## December 3, 2026: recording UI and disconnect recovery

- **32/32 Linux tests passed** with actual Tk widgets. Python compilation and
  `git diff --check` passed. No physical serial port was opened or device flashed.
- Shared annotation/Start/Stop controls remain visible on Live Sensors, Recording
  setup and Location. Actual GUI callbacks exercise baseline report/reopening,
  confirmation, live-tab labels, undo, section stop, saved files and reconnect.
- Four graphs use independent full-rate six-axis batches, 10 seconds of bounded
  history and pixel extrema rendering. A sub-200 ms impulse is asserted in actual
  Canvas output; hidden graph rendering does no work. Numeric/status snapshots
  remain at 5 Hz. Display batches are bounded separately from research recording.
- Replaying 5,000 identical records with preview enabled/disabled produced
  **byte-identical recording.csv files**, including a brief injected impact.
  An undrained display queue remains bounded and does not send additional device
  commands. Existing INFO/MARK are the only host-to-device traffic.
- Simulated accidental USB loss without Stop Run preserves all complete received
  CSV rows, an incomplete raw serial tail, last sample time, an open road section,
  pending unacknowledged markers and verified file hashes. It adds no fictitious
  end acknowledgement. Periodic flush/fsync/atomic manifests remain approximately
  once per second; failure finalization attempts all outputs even after an error.
- Map tests use mocked 256×256 PNG tiles, offline errors, blocked requests, a
  stalled-DNS UI deadline, bad tile dimensions and visibility changes. Recording
  and marker acknowledgements continue during a blocked network request. Only
  the native Tk main thread creates/destroys Tk images and UI objects; the tile
  worker receives plain queues/events/paths, not a reference to the Tk view.
- Inspected real desktop captures at 1180×880 and 980×700 with synthetic telemetry:
  all four graphs, annotation controls, Stop Run, report and offline map state.
  Compact windows use a one-line activity bar with a separate log window.
  Representative graph redraw median was roughly 16–18 ms, maximum around 30 ms
  in the local inspection replay; this is not a hardware throughput benchmark.
- Current inspection screenshots are under
  `/home/notsoeazy/Documents/ChatGPT/Thesis/ui-review/`. They are labeled demo
  telemetry and are not evidence of a physical GPS fix or connected IMUs.
- No firmware, sampling, filter or dataset-window changes were made for this UI
  update. No new runtime dependency was added. Online tiles follow the
  [OpenStreetMap usage policy](https://operations.osmfoundation.org/policies/tiles/):
  application identification, attribution, visible-viewport requests and local caching.

Remaining proof: the complete assembly/laptop recording trial, actual Windows UI
and COM-port behavior, and live basemap provider availability. Power loss/process
kill can lose unflushed buffers, and software cannot recover bytes never received
from the device or guarantee writes to a failing/full disk. A disconnected run's
open section and pending markers require annotation review before training.


## Current revision: hardware divider 2, receive-only GPS (December 2, 2026)

Current firmware is `tracksense-capture-2`, protocol schema 2, with matching laptop
parser/calibration/GUI and run schema 3. Earlier entries below record prior builds
and behavior; automatic GPS setup and timed register snapshots are superseded.

- **21/21 Linux tests passed**, including actual Tk GUI/serial-worker lifecycle.
- A host C++ model compiles the complete sketch, verifies register settings and
  wrong-model rejection, exercises independent unequal-rate FIFOs with no repeated
  samples, single-side capture, queue-drop reporting, 50 ms backlog recovery,
  overflow shutdown, power/reset/read faults and short FIFO reads.
- Fake GPS has no transmit/baud-change API: the complete sketch compiles without
  either. NMEA forwarding, overflow recovery and INFO/MARK are exercised.
- Laptop checks cover independent calibration, per-side rates/counts, blank missing
  axes, preview expiry/fault handling, schema/status/FIFO validation and run storage.
- ESP32 Arduino core **3.3.12**, ICM20X **2.0.7**, S3 16 MB/OPI PSRAM, Hardware
  CDC/JTAG with CDC On Boot disabled: **342,928 bytes** sketch, **24,712 bytes**
  static globals. Compile only; **no flash or physical serial access**.

Compile using the installed Arduino CLI (or `arduino-cli` on PATH):

```sh
/opt/arduino-ide/resources/app/lib/backend/resources/arduino-cli compile \
  --fqbn 'esp32:esp32:esp32s3:FlashSize=16M,PSRAM=opi,USBMode=hwcdc,CDCOnBoot=default' \
  --build-path /tmp/tracksense-capture-build firmware/TrackSenseCapture
python -m unittest discover -s tests -v
```

Before accepting data, capture at least ten minutes on the complete installed
assembly. Require approximately 375 **actual samples/s per side**, stable small FIFO
depths without growth, zero sequence gaps, queue drops, acquisition faults and parser
rejections. Transport rows are variable-rate and may contain one or both sensors.
Verify stationary +1 g and all six axes/packet order using controlled motion. Verify
GPS after power-cycling its saved settings (38400/8N1, 5 Hz RMC/GGA), outdoors and
against video for latency. Repeat with engine vibration and the final cables; check
clipping, USB interruption recovery and backups. Compilation/tests establish software
behavior in models; they do not establish these electrical/timing measurements.


## Historical verification log

Updated December 1, 2026 after the acquisition-code and QwiicBus specification
review. No hardware was connected during this review; the earlier single-IMU
session is recorded separately below.

## Current firmware build

`TrackSenseCapture.ino` compiled successfully using:

- Arduino CLI 1.6.0 and Espressif Arduino ESP32 core **2.0.17**.
- ESP32S3 Dev Module, 16 MB flash, OPI PSRAM, Hardware CDC and JTAG,
  **USB CDC On Boot enabled**.
- Adafruit ICM20X **2.0.7**, BusIO **1.17.4**, Unified Sensor **1.1.15**.
- Sketch: **304,153 bytes**; statically allocated globals: **20,100 bytes**.
  Runtime queue, task stacks and library allocations are additional.
- Google-style clang-format check passed.

From `datagathering/`, with that core and those libraries installed:

```sh
arduino-cli compile \
  --fqbn 'esp32:esp32:esp32s3:FlashSize=16M,PSRAM=opi,USBMode=hwcdc,CDCOnBoot=cdc' \
  firmware/TrackSenseCapture
```

`CDCOnBoot=default` means disabled in the checked core. It is appropriate to a
separate USB-to-UART connector, not the native USB `/dev/ttyACM0` setup. Selecting
Enabled in Arduino IDE requires recompiling/uploading to change firmware behavior.
Current changes were compiled but **not uploaded** during this hardware-free review.
Core 3.x compatibility is not established by this build.

## Current software checks

- **Linux:** 15/15 acquisition tests passed on Python 3.14.10, Tk 8.6.16 and
  pyserial 3.5. This includes actual Tk widget callbacks and a host C++ check of
  the real firmware read/acquisition functions with simulated bus/scheduler services.
- **Windows Python under Wine:** 14 acquisition tests passed on official Python
  3.11.9, Tk 8.6.12 and pyserial 3.5. One host-firmware test skipped because no
  Windows `g++` is installed. This is not a physical Windows USB/COM-port test.
- **Separate tester regression:** all 18 tests passed on Linux; the recording
  application has no import/dependency on the 3D viewer or displacement estimator.

Checks cover dual-channel row storage without channel mixing; missing reads;
GNSS checksum, validity, freshness and causal association; calibration rejection;
GPS/operator confirmation; capture-firmware enforcement; immutable raw samples;
annotation/undo timestamps; run uniqueness, hashes and interrupted runs; cleanup
on diagnostics-write failure; and the GUI/serial-worker recording lifecycle.

The firmware host check exercises signed left/right reads, sleep/reset/disabled
sensor flags, legitimate zero measurements, and queue drainage under a simulated
lower-priority consumer. It does not measure electrical timing, actual FreeRTOS
scheduling or sustained USB throughput. Serial integration uses emulated firmware
bytes and accelerated device-time baselines.

Reproduce from `datagathering/`:

```sh
python -m unittest discover -s tests -v
python -m py_compile laptop/gui.py laptop/capture.py laptop/calibration.py laptop/telemetry.py
clang-format --style=Google --dry-run --Werror firmware/TrackSenseCapture/TrackSenseCapture.ino
```

Tk GUI checks skip without Tk/a desktop. The firmware host check skips without
`g++`. Existing `.venv` launchers can supply Python instead of a system interpreter.

## Earlier single-IMU findings

The actual ESP32-S3 native USB port identified as VID/PID 303a:1001 and
`/dev/ttyACM0`. The user subsequently confirmed one IMU working.

- Native USB output worked with Hardware CDC and JTAG and CDC On Boot enabled.
  A later Arduino build had CDC disabled; re-uploading with CDC enabled restored
  telemetry and an eight-second viewer-worker check received approximately 790
  rows with initialized orientation and no reported connection error.
- The left IMU acknowledged at 0x68 with WHO_AM_I 0xE1. Installed ICM20X 2.0.7's
  gyro-DLPF setter targets the wrong register; both sketches retain an explicit
  checked write to the correct register. Verified gyro/accel values were 29/31.
- A sensor reset left identity readable but configuration at defaults and output
  all zeros. Resetting the ESP32 restored configuration. The new capture-sketch
  power checks explicitly flag the asleep/disabled state rather than treating
  the successful I2C transaction as proof of valid sensor measurements.
- Arduino Serial Monitor held the port during part of troubleshooting. Close it
  and the tester before using the recorder.
- Linux also logged repeated USB disconnects and error -71. The precise physical
  cause remains unconfirmed. CDC configuration and physical USB integrity are
  separate issues; fixing the former does not certify the latter.

These findings do not establish two-IMU/GNSS/QwiicBus assembly performance.

## Full assembly acceptance still required

Use four QwiicBus EndPoints, both full-length RJ45 cables, two IMUs and GNSS:

1. Check exact board revisions, addresses, voltage ratings, regulator capacity,
   remote loaded voltage, pull-ups, strain relief and native-USB build settings.
2. Verify sensor identity, side assignment and physical forward-axis alignment.
3. Verify GNSS UART 38400 baud, actual 5 Hz output, outdoor fix and GGA quality.
4. Capture at least ten minutes. Inspect per-sample timing/skew; require
   approximately 375 actual samples/s per side, zero sequence gaps, acquisition faults, queue drops,
   invalid IMU rows and parser rejections in the acceptance recording.
5. Inspect stationary/engine-off/idling baselines and clipping. Repeat with the
   installed cables and vehicle vibration. Keep original calibration and counts.
6. Review marker timing and GNSS latency against visible/audible video cues.
7. Test USB removal/reset safely. Written partial runs must remain recoverable;
   reconnecting requires a new calibration/run rather than joining clock epochs.
8. Verify disk capacity and a second-drive backup, including final file hashes.

The [code review](code-review.md) records fixes and the theoretical timing budget;
the [board guide](board-connections.md) records the manufacturer references.
No shared conversion trigger, PPS alignment, coordinate calibration, inference or
prepared-dataset generator is claimed. The current firmware configures GNSS at
startup (see the later GPS update below); the GUI checks fix readiness. The optional [tester](../../tester/README.md) stays separate.

## December 2, 2026: live tab and single-IMU preview

- Added Live Sensors and Recording tabs, independent left/right live displays,
  acceleration graphs, six-axis numeric values and independently fresh GPS coordinates.
- Capture firmware now starts acquisition when either IMU initializes, skips the
  uninitialized side and marks its rows invalid. The existing parser turns those
  measurements into blanks. Calibration and recording still require both IMUs.
- All 17 Linux tests passed, including actual Tk rendering/lifecycle, single-side
  missing values and recording rejection, and simulated left-only/right-only/dual
  acquisition. `git diff --check` passed.
- Compiled with installed ESP32 core 3.3.12 and flashed successfully to
  `/dev/ttyACM0`, an observed QinHeng USB-to-serial bridge (1a86:55d3), using
  16 MB flash, OPI PSRAM, Hardware CDC/JTAG and **CDC On Boot disabled**.
  This connector differs from the earlier native USB connection documented above.
- Flash hashes verified. Firmware INFO responded, but `sensors_ready` was false:
  neither configured sensor initialized in the current physical setup. Physical
  single-IMU measurements and GPS fixes remain unverified. Power down before
  correcting wiring, then restart the ESP32 to initialize connected sensors.

## December 2, 2026: GPS startup configuration (offline only)

- Checked u-blox manual UBX-13003221 R28 for CFG-PRT, CFG-RATE, CFG-MSG,
  checksums, ACKs and configuration storage. Details and references are in
  [GPS configuration](gps-configuration.md).
- Added baud discovery, 38400/8N1 UART configuration, 200 ms navigation updates,
  RMC/GGA enablement, default extra-navigation-message suppression, and settings
  readback. Settings are reapplied in RAM each boot; receiver flash is not written.
- Startup progress prevents the recorder's receive timeout from expiring during
  slow configuration. INFO now reports `gnss_configured`; failure emits a diagnostic
  and allows available IMUs to continue.
- All **18 Linux tests passed**, including a host-C++ simulated GPS check of the
  actual firmware functions, error/timeout paths, readback mismatches, malformed
  packets and slow startup replies. Serial-worker tests use emulated firmware.
- ESP32 core **3.3.12** compile passed for COM/USB-to-UART operation, 16 MB flash,
  OPI PSRAM and CDC On Boot disabled: sketch **343,784 bytes**, static globals
  **24,712 bytes**. Formatting and `git diff --check` passed.
- Per user instruction, **no firmware was uploaded and no physical serial port was
  accessed** for this update. Actual GPS configuration, fix acquisition and output
  rate remain unverified. The attached board still runs its previously flashed code.
