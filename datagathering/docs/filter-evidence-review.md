# IMU filtering evidence and pilot decision

Date: 2026-12-02. Focused scoping review, not a systematic review or an experimentally
validated filter design. Scope: two fixed wheel/suspension-side ICM-20649 IMUs,
nominal 375 Hz capture, four road classes, approximately 5–30 km/h, and future causal
ESP32 inference comparing spatial and fixed-time windows. Assumes nonrotating sensor
mounts; a sensor rotating with the wheel needs a different gravity/rotation model.

## Recommendation and implementation status

Keep the existing 375 Hz hardware-divider configuration and 50.4/51.2 Hz hardware
low-pass filters for an initial pilot. Do not add destructive high-pass filtering to
recording. Preserve the original counts, calibration, FIFO/timing metadata and video.
No firmware, GUI or preprocessing code was changed by this review.

A proposed first **experimental** preprocessing configuration is:

| Channels | Candidate processing | Status |
|---|---|---|
| Acceleration XYZ, each side | Saved coordinate transform; causal second-order Butterworth high-pass 0.3 Hz, then fourth-order Butterworth low-pass 40 Hz | Engineering hypothesis to compare against alternatives |
| Gyro XYZ, each side | Saved bias/coordinate correction; causal fourth-order Butterworth low-pass 40 Hz, initially no high-pass | Preserve slow angular response; test rather than assume the accel filter fits |
| Speed | Retain original GNSS speed/freshness independently | Do not apply the vibration bandpass to GPS |

Also compare acceleration with no high-pass after subtracting its stationary gravity
reference. A high-pass suppresses DC/slow motion; it does not exactly distinguish
changing gravity projection from true linear acceleration. There is no published
universal optimum for this exact mounting/vehicle/speed/class combination.

## Primary evidence screened

| Source | What was actually done | Applicability and limitations |
|---|---|---|
| [Wu et al., Sensors 2020, 20(19), 5564](https://www.mdpi.com/1424-8220/20/19/5564), DOI 10.3390/s20195564, §§3.1–3.2 | 50 Hz smartphone acceleration; 11th-order 2 Hz Butterworth high-pass; phone unfixed on a back seat, approximately 30 ± 5 km/h; low-speed screening | Supports filtering as a task-specific choice. Does not validate the same cutoff for wheel-mounted sensors at 5 km/h or low-speed speed bumps |
| [Vehicle Unpaved Road Response Spectrum Acquisition Based on Accelerometer and GPS Data, Sensors 2012, 12(8), 9951](https://www.mdpi.com/1424-8220/12/8/9951), DOI 10.3390/s120809951, §5 | Wheel-loader wheel acceleration acquired at 2 kHz, anti-alias filtering and reduction to 100 Hz; interest below 30 Hz for durability | Relevant to wheel signals and time-to-distance conversion. Its bandwidth is a durability objective, not evidence that all useful pothole-class information is below 30 Hz |
| [Smartphone Sensing of Road Surface Condition and Defect Detection, Sensors 2021, 21(16), 5433](https://www.mdpi.com/1424-8220/21/16/5433), DOI 10.3390/s21165433, §4 | Reports an experimentally chosen first-order 0.1–0.5 Hz bandpass with 16 Hz smartphone sampling | Contrasts sharply with the other study. The stated wheelbase/speed-to-frequency rationale is not a reliable general cutoff derivation; do not transplant its narrow band |
| [TDK ICM-20649 DS-000192 v1.1](https://product.tdk.com/system/files/dam/doc/product/sensor/mortion-inertial/imu/data_sheet/ds-000192-icm-20649-v1.1.pdf), Tables 15/17 and divider registers | Current supported DLPFs are accel 50.4 and gyro 51.2 Hz; wider choices include 111.4/119.5 Hz. Divider 2 is used with enabled filtering. Bypass instead selects 4500/9000 Hz modes | Cutoff is a -3 dB bandwidth, not a sharp boundary. A cutoff below output Nyquist does not alone prove sufficient stopband rejection |
| [SciPy butter](https://docs.scipy.org/doc/scipy/reference/generated/scipy.signal.butter.html) and [sosfiltfilt](https://docs.scipy.org/doc/scipy/reference/generated/scipy.signal.sosfiltfilt.html) | Documents filter order/cutoff, second-order sections and forward-backward processing | Use causal second-order-section filtering with persistent state for deployment-equivalent training; forward-backward filtering uses future data |

Only full-text methods and manufacturer/software documentation above support the
recommendations. Search snippets, reviews, patents and inaccessible papers were not
used as proof of an optimal cutoff. No effect sizes or cross-study accuracy ranking
are inferred from incomparable experiments.

## Why speed matters to filter selection

For a spatial sinusoidal road component of wavelength lambda, temporal frequency is
f = v/lambda at constant speed. A hypothetical 3 m wavelength produces:

- 5 km/h: v = 1.389 m/s, f = 0.463 Hz.
- 30 km/h: v = 8.333 m/s, f = 2.778 Hz.

This is an illustration of road input, not a complete tire/suspension model or a
single-frequency model of a pothole. It shows why a high fixed temporal high-pass
can suppress slow-speed information before spatial windowing ever sees it.
Distance-based windows cannot recover already filtered information or remove all
speed-dependent vehicle dynamics.

A fixed spatial grid also limits bandwidth. For the earlier proposed 128 points
including both endpoints over 3.2 m, delta_s = 3.2/127 = 0.02520 m. Spatial Nyquist
is 19.84 cycles/m, equivalent to 27.56 Hz at 5 km/h. Therefore a 40 Hz time-domain
low-pass alone does not anti-alias that grid at low speed. Apply an appropriate
anti-alias filter before distance resampling, or use a denser grid; 256 endpoint
samples would raise that illustrative minimum-speed limit to 55.34 Hz. Leave a
transition band below Nyquist. This is a design constraint, not a decision to change
model input shape. Declare and control the filtering when comparing representations.

## Pilot protocol before final data collection

1. Record engine-off stationary and engine-idling stationary baselines, normal and
   rough roads, potholes and speed bumps across the planned speed bands. Repeat
   physical encounters, retain video/IDs and check clipping and acquisition faults.
2. Inspect per-axis spectra/spectrograms, event waveforms and nuisance vibrations.
   Compare event-associated frequency content to normal-road/engine baselines;
   do not choose solely by how smooth a graph looks or total energy retained.
3. Compare hardware ~50 Hz and ~111/120 Hz settings in documented repeated pilot
   passes if high-frequency detail appears relevant. Existing ~50 Hz recordings
   cannot establish how much useful content was attenuated above that band. Wider
   filtering at 375 Hz is not automatically alias-safe. If needed, use a separately
   validated higher-rate logger/reference acquisition; current FIFO/UART capacity
   has not been established for a higher-rate full-assembly stream.
4. Offline, compare accel high-pass off / 0.1 / 0.3 / 0.5 / 2 Hz and low-pass
   20 / 40 / 50 Hz. These candidates are a small experiment, not paper-derived
   optima. Evaluate gyro processing separately. Apply calibration consistently and
   use measured per-side timing/rates; do not treat transport CSV rows as uniform
   dual-sensor samples or filter across missing-data gaps.
5. Use causal processing on continuous streams before window extraction. Preserve
   filter state across overlapping windows; initialize/reset at run boundaries or
   data gaps with an explicit warm-up policy. Do not fit a different filter to each
   window or use future samples that the deployed device cannot access.
6. Select using per-class precision/recall and macro-F1, particularly low-speed
   speed-bump/pothole recall, nuisance false detections and detection latency.
   Group splits by physical defect/session as appropriate; overlapping windows
   stay together. Use train/validation data for cutoff selection, then lock the
   pipeline before evaluating the untouched test set and held-out speed conditions.
7. Verify the chosen coefficients, units, sample-rate assumptions, initial state,
   delay and float32 behavior against an ESP32 causal implementation. Keep the
   same acquisition configuration during training and deployment. Do not add a
   notch just because engine energy is visible: it may overlap road-event energy.

## Search log

Web search, 2026-12-02, no date restriction, English accessible primary sources;
manufacturer and SciPy documentation included. Representative exact queries:

- `pothole detection unsprung acceleration bandpass filter cutoff frequency speed bump vehicle paper`
- `road anomaly detection accelerometer high pass low pass Butterworth 0.5 20 Hz wheel mounted`
- `ICM-20649 DS-000192 v1.1 accelerometer gyro DLPF 111.4 119.5 sample rate divider`
- `"pothole" "unsprung" "filter"`
- `"road" "wheel" "accelerometer" "low-pass" "100"`
- `"road impact factor" "filter" "frequency"`
- `"pothole" "band-pass" "0.5"`

This focused search establishes plausible pilot candidates and compatibility limits;
it does not claim exhaustive coverage or empirical validation on TrackSense hardware.
