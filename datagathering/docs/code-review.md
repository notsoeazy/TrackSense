# Acquisition code and two-IMU design review

## December 3, 2026: UI and recovery review

- Serial parsing and research-file writes remain owned by the acquisition thread.
  Graph batches have independent bounded buffers/queue and can be dropped only
  for display, with visible discontinuities. Graphing requests no extra ESP32 data.
- Tk rendering, report dialogs and activity text stay on the main thread. Network
  and tile-cache I/O are isolated from both Tk and serial acquisition. The map
  thread owns no Tk view reference, preventing cross-thread Tk cleanup at shutdown.
- One calibration analysis produces acceptance and both-side report diagnostics,
  preserving the prior thresholds and raising API for existing callers.
- Feedback distinguishes requests from ESP32-acknowledged labels. Point/section
  annotation semantics and append-only undo remain unchanged. Controls are shared
  across tabs rather than duplicated with independent states.
- USB/stream failure finalizes files automatically and records the last sample,
  open section, pending markers and incomplete raw tail. No fake device timestamps
  are inserted. Flush/close attempts continue across individual I/O errors; failures
  remain explicit, with files/manifests available for recovery where disk permits.
- PNG tile size/signature/dimensions are validated before caching/rendering; map
  queues and memory images are bounded. Offline/timeout states do not disable GPS,
  labeling or recording. No new runtime package is needed.

See verification.md for the 32 tests, display-versus-recording comparison and actual
UI inspection. Hardware throughput, Windows and live tile availability remain
outside the executed checks; firmware/filter settings were untouched by this update.


## December 2, 2026: hardware-divider capture review

This section describes current protocol 2 firmware and its matching laptop code.
The earlier review below is historical; timed latest-register sampling and automatic
GPS setup have been replaced. No physical serial port was opened or firmware flashed.

| Finding | Resolution |
|---|---|
| Divider 0 plus a 375 Hz ESP32 timer did not set the IMUs to 375 Hz | Both hardware dividers are 2; filters remain enabled, configuration is read back |
| Two independent IMU clocks cannot be paired indefinitely by sample index | Drain each FIFO independently; rows carry new/empty/fault status per channel |
| Register snapshots can duplicate/skip updates when MCU and sensor clocks drift | Read each FIFO sample once; retain FIFO depth and separate read timestamps |
| Short FIFO reads can destroy packet alignment; overflow loses continuity | Stop the affected channel, increment a fault counter, require restart; no silent reset |
| First IMU can fill while the second initializes | Disable FIFO sources, reset each FIFO and clear overflow status immediately before streaming |
| Family library accepts ICM-20948 despite different scales | Require WHO_AM_I 0xE1 explicitly |
| GPS startup writes would replace the team's saved setup | Delete all UBX send/probe/configuration code; listen at 38400/8N1 only |
| Empty side in an asynchronous row could look like bus failure or break calibration | Status 0 means no new sample; calibration counts each side separately; preview caches independently with expiry |
| CSV row frequency could be mistaken for IMU frequency | New protocol/run schema; per-side sample counts/rates and FIFO-depth maxima; no change to old run files |

Register/source review:

- [TDK DS-000192 v1.1](https://product.tdk.com/system/files/dam/doc/product/sensor/mortion-inertial/imu/data_sheet/ds-000192-icm-20649-v1.1.pdf), sections 3, 4.14–4.15, 8.1, 8.3 and 9: 400 kHz maximum I2C, signed big-endian measurements, identity/power, hardware dividers, alignment, FIFO control/count/reset/overflow. Bank 2 divider values 2/0/2, gyro config 0x1D and accel config 0x1F match the selected ranges and approximately 50 Hz filters. Table 15/17 nominal ODR is 1125/(1+2); register prose also rounds gyro base to 1.1 kHz. Clock variation prevents an exact-rate guarantee.
- FIFO uses one queue, accel XYZ and gyro XYZ only (0x1E), snapshot/stop-on-full mode. Reading FIFO_COUNTH latches its low byte. Read only complete 12-byte samples. All runtime I2C access belongs to one acquisition task; no competing bank switches or FIFO reads.
- The installed Adafruit ICM20X 2.0.7 identifies both device families; explicit ICM-20649 identity and configuration readback prevent use of incompatible scales. Installed ICM20649 scale conversion is 1024 counts/g and 16.4 counts/(degrees/s). The existing direct gyro-DLPF correction remains necessary.
- [NXP PCA9615 rev. 2](https://www.nxp.com/docs/en/data-sheet/PCA9615.pdf): transparent differential I2C, supports the selected 400 kHz; differential supply must remain at least 3.0 V. No buffer programming is needed. Cable integrity and power drop require bench measurement.
- [u-blox NEO-M8 R14](https://content.u-blox.com/sites/default/files/NEO-M8-FW3_DataSheet_UBX-15031086.pdf) and [M8 protocol R28](https://content.u-blox.com/sites/default/files/products/documents/u-blox8-M8_ReceiverDescrProtSpec_UBX-13003221.pdf): receiver and ESP32 UART framing/baud must agree. Firmware expects the team's saved 38400/8N1, 5 Hz NMEA setup; it does not verify the physical module identity or configure constellations.
- [Espressif I2C API](https://docs.espressif.com/projects/arduino-esp32/en/latest/api/i2c.html) and installed Arduino-ESP32 3.3.12: check bus initialization, clock selection, I2C transfer lengths and task creation. A compile-time assertion requires a 1 ms RTOS tick for FIFO service. The lower-priority host/GPS loop gets a tick every acquisition iteration.

A successful six-axis FIFO read uses approximately 261 I2C clocks (health, overflow,
count, payload) per sensor: 1.305 ms for both at 400 kHz, plus a scheduler tick and
software/clock-stretching costs. This is a capacity estimate, not measured execution
time. FIFO depth makes backlog observable; it is not a reason to accept sustained
backlog. The host test uses a deliberately conservative 512-byte modeled FIFO; the
v1.1 datasheet specifies 4 kB with capacity dependent on DMP configuration.

Remaining hardware proof: verify all axes and packet order against controlled motion,
actual rates per side, FIFO depths remaining small without upward drift, zero drops/
faults/rejections, sustained host UART throughput, cable power/noise, saved GPS setup,
and GNSS solution latency. FIFO read times are **not conversion timestamps**; depth
is recorded for later timing review. Precise spatial alignment still needs a measured
timing error budget. No inference or dataset-window generator was added.


## Historical December 1 review

Reviewed December 1, 2026: the capture sketch, serial protocol/parser, calibration,
run writer, acquisition worker, recording GUI, launchers and tests. No hardware
was connected for this review. The separate tester remains outside data gathering.

## Findings fixed

| Priority | Finding | Correction |
|---|---|---|
| High | The acquisition task has higher priority than the USB/GNSS loop on core 1. Busy-waiting between reads and yielding only every 32 slots can leave the loop unable to drain the queue fast enough. | Yield a scheduler tick when the next sample deadline leaves sufficient time, then finish the short remainder. Keep explicit missed-slot/drop counters. |
| High | A two-sensor viewer stream could satisfy the recorder's old schema/readiness check, despite its different rate and lack of marker support. | Require `tracksense-capture-1` before calibration or recording. |
| High | Successful I2C reads alone did not detect an IMU that reset into its default sleep state. | Check both power registers before each measurement burst. Flag reads invalid if reset/sleep, stopped clock or disabled axes are detected. Preserve status and blank missing measurements instead of treating them as valid zeros. |
| Medium | A diagnostics write failure during finalization occurred before the cleanup block, leaving open file handles. | Include that write inside the cleanup block and test that all handles close on failure. |

An awake sensor's zero sample is not automatically rejected: zeros alone do not
prove failure. Runtime power checks catch the observed reset-to-sleep failure,
but do not continuously revalidate every range/filter register. Do not hot-plug
sensors or change configuration while recording. Hardware configuration readback
still runs during initialization. Automatic recovery/recalibration during a run
is deliberately absent; preserve the faulty run, fix the cause and reconnect.

## Two-IMU compatibility and timing

The intended assembly is two independent buses, four QwiicBus EndPoints and two
straight-through Cat5e/Cat6 RJ45 links. QwiicBus transparently transports I2C; it
requires no Ethernet stack or firmware packet conversion. Keep the cabin buses
separate: left GPIO8/9 and right GPIO10/11. Defaults are 0x68/0x69, but identical
addresses work on separate buses if firmware constants match the boards.

The ICM-20649 is limited to 400 kHz I2C. The PCA9615 supports that speed. Each
sensor poll now comprises a two-byte power read and twelve-byte measurement read.
Including addressing/register/ACK clocks, this is about 180 clocks per sensor,
360 per pair, or **0.90 ms at 400 kHz**. The nominal 375 Hz interval is 2.667 ms.
This leaves theoretical wire-time margin, but not a guarantee after software,
clock stretching, scheduling and installed-cable effects. At 100 kHz those reads
alone take 3.6 ms and cannot sustain 375 paired polls/s.

Reads are sequential, with separate 64-bit microsecond timestamps. The two IMUs
have independent internal clocks; paired rows are not simultaneous conversions.
GNSS is a separate UART stream. Each recording row holds all twelve raw IMU
channels plus the eligible preceding RMC observation, its validity and age.
Original GNSS epochs and NMEA remain available for later alignment.

Power and cable requirements are in the [connection guide](board-connections.md).
In particular, nominal 3.3 V distributed over a cable must still meet the PCA9615
3.0 V differential-supply minimum at the remote node. The exact ESP32 regulator
capacity, cable drop, pull-ups and vehicle noise have not been established.
Do not assume the product's advertised maximum cable reach at every clock rate.

## Scope and structure retained

- Firmware owns sensor configuration, timed reads, GNSS forwarding and marker
  timestamps. It contains no inference, 3D renderer or displacement estimator.
- Python owns NMEA validation, calibration, run files and serial acquisition.
  Tk widgets stay on the GUI thread; serial and disk work stay on the worker.
  Only display snapshots are coalesced; recording samples are not intentionally
  dropped to match the 5 Hz preview.
- Raw counts remain unchanged. Per-IMU tilt/gyro corrections are stored with the
  baseline; the preview applies them. A stationary pose does not calibrate yaw,
  accelerometer scale or GNSS coordinates. Gravity remains in acceleration.
- Runs use unique folders, atomic manifests, periodic flushing, final hashes,
  append-only annotations/undo and explicit failed/interrupted states.
- The installed Adafruit headers are used directly. The family include precedes
  the older duplicate sensor header. ICM20X 2.0.7's gyro-filter setter writes the
  wrong register; retain the checked in-sketch register correction. No installed
  library files or custom Arduino headers are needed. TinyGPSPlus is unnecessary
  because the host parses the retained NMEA.

## Lessons from the single-IMU session

1. Native USB `/dev/ttyACM0` needs Hardware CDC and JTAG with USB CDC On Boot enabled
   **at compile/upload time**. The Arduino IDE later showed CDC disabled again;
   re-uploading with that setting removed the stream. Preserve the documented
   settings whenever uploading either sketch.
2. Serial Monitor, tester and recorder must not compete for one port. Port
   enumeration alone does not prove that the running program sends telemetry.
3. Linux recorded actual USB disconnects and error -71. Incorrect CDC selection
   explains blank application output, but does not prove the cause of USB link
   errors. The cable, connector and power remain physical checks.
4. An ICM can acknowledge and retain its identity while sleeping after a reset.
   Identity/read ACK and a lit LED do not establish valid motion data.
5. Acceleration XYZ and angular velocity XYZ are continuous measurements, not
   just peaks. IMU-derived XYZ position drifts and is unnecessary for the thesis
   collection pipeline. Preserve full signals and extract approved features later.
6. GNSS fixes and human button timestamps do not locate a pothole exactly. Use a
   consistent Defect ID across passes and review location/timing against video.

## Proof and remaining acceptance

See [verification](verification.md) for the test/build results and reproducible
commands. The native host firmware check exercises the actual `readIMU` and
`acquire` functions against simulated I2C/timing/queue services. It checks signed
left/right reads, sensor power failures, legitimate zeros, and that yielding lets
the modeled lower-priority consumer drain the queue at nominal cadence. It is not
an electrical test or a FreeRTOS/USB throughput benchmark.

Before accepting research runs, use the actual four EndPoints, both installed
cables and GNSS for at least ten minutes. Require both channels, plausible gravity,
valid 5 Hz GNSS, approximately 375 paired rows/s and no dropped/missed/invalid
samples or parser rejections. Repeat under installed vibration, check clipping and
marker/video alignment, and verify interrupted-run recovery and backups.

## Sources checked

- [TDK ICM-20649 datasheet v1.1](https://product.tdk.com/system/files/dam/doc/product/sensor/mortion-inertial/imu/data_sheet/ds-000192-icm-20649-v1.1.pdf): I2C limit, measurement registers and power/reset behavior, especially pages 39–40.
- [NXP PCA9615 datasheet rev. 2](https://www.nxp.com/docs/en/data-sheet/PCA9615.pdf): transparent differential I2C, speed/cable relationship and supply limits.
- [SparkFun QwiicBus guide](https://learn.sparkfun.com/tutorials/sparkfun-qwiicbus-hookup-guide), read using its [PDF mirror](https://mm.digikey.com/Volume0/opasdata/d220001/medias/docus/5334/QwiicBus_Hookup_Guide_Web.pdf): EndPoint topology, power jumpers and pull-ups.
- [Adafruit ICM20649 pinouts](https://learn.adafruit.com/adafruit-icm20649-wide-range-6-dof-imu-accelerometer-and-gyro/pinouts): breakout power and address selection.
- [Espressif USB CDC setup](https://docs.espressif.com/projects/arduino-esp32/en/latest/tutorials/cdc_dfu_flash.html): native USB settings. Builds in this repository were checked with core 2.0.17, rather than assumed from the latest-core documentation.

The original source/requirement mapping remains in [paper-review.md](paper-review.md).
No fresh paper revision or GNSS receiver configuration was supplied in this review.
