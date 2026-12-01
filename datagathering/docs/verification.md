# Verification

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
   approximately 375 paired rows/s, zero sequence gaps, missed slots, queue drops,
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
prepared-dataset generator is claimed. GNSS is configured separately; the GUI
checks readiness. The optional [tester](../../tester/README.md) stays separate.
