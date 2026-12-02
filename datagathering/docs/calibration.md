# IMU calibration and GPS readiness guide

The GUI records the original sensor counts. Calibration changes the live preview
and supplies reproducible parameters for future processing; it never overwrites
raw acceleration or gyroscope measurements. No firmware offset edits are needed.

This guide concerns the recording GUI. The separate [3D tester](../../tester/README.md)
can calibrate gyro bias for its available sensors without GPS. It displays physical
board tilt rather than applying the recorder's mounting-level rotation; it does
not replace the two-IMU/GPS confirmation required here.

## What calibration does

Each ICM-20649 needs its own correction because the two mounts can differ.

- **Gyroscope bias:** average stationary angular velocity, in degrees/second.
  Subtract this vector before applying the orientation correction.
- **Mounting tilt:** the stationary acceleration vector estimates gravity direction.
  A rotation matrix aligns that vector with reference +Z. Apply the same rotation
  to acceleration and bias-corrected gyroscope vectors.
- **Gravity is retained:** corrected stationary acceleration should be approximately
  `[0, 0, +1] g`, not `[0, 0, 0]`. Software high-pass filtering/gravity removal is
  a later processing stage. The preview does not claim to show gravity-free motion.
- **Accelerometer bias/scale:** not estimated from one stationary pose. Bias and
  tilt cannot be separated that way. Known reference poses and a separate procedure
  are needed if bench checks show substantial accelerometer bias or scale error.

The method uses the shortest rotation from measured gravity to +Z; it cannot
measure yaw, geographic heading or arbitrary forward-axis misalignment. Both boards
must be physically aligned to the documented vehicle forward direction. Use one
consistent convention for both boards, for example +X forward, +Y left, +Z up.
Photograph the board axes and brackets. The estimated leveled frame is a gravity
reference under these mounting assumptions, not a complete surveyed vehicle frame.
For unusual rotated/downward mounts, establish and document the full axis mapping
before collecting research data; do not use calibration to conceal an unknown mapping.

## Before calibrating

1. Rigidly install both IMUs. Check left/right identity, fasteners, strain relief,
   local Qwiic leads and all four QwiicBus EndPoints.
2. Put the vehicle on a reasonably level, stable surface with its normal survey
   load. Keep the steering straight and suspension settled. A slope is not a valid
   mounting-level reference: the IMUs cannot distinguish slope from mounting tilt.
3. Turn the engine off. Keep people from entering, leaving or rocking the vehicle.
4. Connect ESP32 USB and close Arduino Serial Monitor. Open TrackSense, select its
   port and press **Connect**. Both IMU statuses must show live data.
5. Put the GNSS antenna outdoors or with a clear sky view and wait for a valid fix.
   Satellite acquisition may take minutes. A stale coordinate is not a current fix.
6. Check **Level ground · engine off · fixed mounts · forward axes aligned** only
   when those statements are true.

## Capture and confirm

1. Press **Calibrate · 20 s**. Both sensors are captured continuously during the
   countdown. Do not move either sensor or the vehicle.
2. If calibration rejects motion, gaps or implausible gravity, correct the cause
   and retry the full capture. The GUI displays the reason.
3. A successful IMU baseline can wait for GPS. Keep the vehicle in the captured
   pose while waiting. Both latitude and longitude appear beside GPS status.
4. **Confirm IMU + GPS** becomes available only when all these conditions hold:
   - The 20-second IMU baseline passed its checks.
   - Both IMUs still have valid live readings (received within 0.5 seconds).
   - The latest two seconds still pass stationary checks and their mean acceleration
     vectors remain within 0.03 g of the captured baseline, for each IMU.
   - Five consecutive RMC observations have distinct valid GNSS UTC values, all
     indicate speed no greater than 2 km/h, and their reception times span at most
     1.5 seconds. Configure the receiver for 5 Hz output.
   - The latest fix is no more than one second old in both host and device timing.
   - The physical mounting/level-ground checkbox is checked.
5. Check the displayed latitude/longitude against the expected location before
   pressing **Confirm IMU + GPS**. The application cannot know whether the receiver
   has a systematic positioning error or antenna obstruction.
6. Press **Start Run**. Starting also requires a fresh valid fix and live IMUs.
   If GPS becomes invalid during the run, recording continues with explicit invalid
   GPS fields; restore reception or stop and investigate.

The GPS step is **fix acquisition/readiness**, not coordinate calibration. It does
not move coordinates to a known location, establish centimeter accuracy, estimate
heading, or compensate UART/GNSS latency. No map or network service is required.

## Provisional IMU acceptance limits

These conservative engineering starting values need verification on the actual
hardware. They are saved with each calibration, rather than treated as certified
sensor tolerances.

| Check | Limit |
|---|---|
| Baseline duration | At least 20 seconds by device timestamps |
| Sample coverage | At least 95% of the nominal poll count for that duration |
| Sequence/read integrity | No skipped slots, changing drop/miss counters, or failed IMU reads |
| Mean acceleration magnitude | Between 0.9 g and 1.1 g |
| Acceleration standard deviation | At most 0.02 g on every axis |
| Gyroscope standard deviation | At most 0.5 degrees/s on every axis |
| Absolute estimated gyro bias | At most 5 degrees/s on every axis |

The last three checks must pass independently for each IMU. Do not loosen limits
merely to make a bad installation pass. Inspect supply, wiring, vibration, sampling
and physical mounting first, then document any experimentally justified revision.

## What is saved

Calibration remains in memory until **Start Run**. Each run then stores:

- `raw/calibration.csv`: the raw baseline samples used for that profile.
- `run.json` → `calibration`: method/version, capture/confirmation times, device
  interval, sample count, limits, heading assumption and mounting attestation.
- Separate `left` and `right` results: acceleration means/deviations, gyroscope
  biases/deviations, the 3×3 sensor-to-level rotation and `accel_bias_applied: false`.
- `gps_at_confirmation`, the five confirmation observations, and GPS readiness limits. GPS start/end positions for the
  recording itself are saved separately in the run summary.

The same confirmed profile may be reused for subsequent runs during one USB
connection if the mounting arrangement is unchanged. Its original timestamps stay
visible in `run.json`. Recalibrate after remounting, bracket movement, suspicious
baseline changes or major temperature changes. Reconnecting deliberately discards
confirmation and requires a new calibration. Calibration is never updated silently
while recording or just because the vehicle has stopped.

For future processing, with column vectors:

```text
acceleration_g = rotation × (raw_acceleration_counts / 1024)
gyro_dps = rotation × (raw_gyro_counts / 16.4 − gyro_bias_dps)
```

Use the scales actually recorded in the device metadata if firmware settings change.
Use exactly the saved rotation rather than estimating a different one from a moving
road segment. Only after this correction should the approved common filtering and
window-generation pipeline be applied.

## Quick troubleshooting

- **No GPS / Confirm disabled:** check the antenna outdoors, receiver baud, RMC
  validity and actual 5 Hz output. The team must save 38400 baud, 8N1
  and 5 Hz RMC/GGA in u-center. Firmware only receives and does not repair settings.
  See [GPS configuration](gps-configuration.md) for detection limits and recovery.
  Old 1 Hz output may show coordinates but will not pass the five-fix readiness interval.
- **GPS speed fluctuates above 2 km/h while parked:** inspect reception/antenna;
  improve the fix instead of treating it as a valid stationary reference.
- **Pose changed:** return to the original pose or repeat the 20-second calibration.
- **Persistent acceleration far from 1 g:** check device identity/range/scales,
  physical motion and supply. A stationary offset subtraction is not a valid fix.
- **Raw XYZ are not zero:** expected; raw gravity and mounting tilt are preserved.
- **Corrected Z is about +1 g:** expected; tilt correction does not remove gravity.

## Hardware-divider capture revision (December 2, 2026)

Calibration now counts valid six-axis samples separately for each IMU. Empty FIFO
statuses (0) are expected for independent clocks and are excluded from statistics;
fault statuses (-1), sequence gaps and counter increases reject calibration.
Each requested side must supply at least 95% of nominal 375 Hz over the baseline.
Raw FIFO depths/read times are retained. A slow physical oscillator can fail this
threshold; characterize the hardware rather than altering recorded timestamps.

## Results window

Each completed or interrupted baseline attempt emits one nonblocking report. It
shows per-side count/read-rate estimate, coverage, acceleration means/gravity,
gyro bias, axis standard deviations, fault rows and maximum FIFO depth, with the
existing acceptance limits and all failure reasons. Both sides retain diagnostics
when one fails. Continue only closes the report; current GPS/pose confirmation is
still required. Retry obeys recording/readiness restrictions. The report can be
reopened from Recording setup and never modifies saved raw counts.
