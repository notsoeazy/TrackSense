# Dataset organization for the GUI

Each **run** is one uninterrupted Start-to-Stop recording of both IMUs and GNSS.
There is no required route/campaign selection and no prepared dataset yet.

```text
TrackSense/                       Git root
  datagathering/
    firmware/
    laptop/
    docs/
    datasets/
      runs/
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

The default root is relative to the installed project, not the terminal directory.
Automatic names are Run 1, Run 2, etc.; editable names never affect filesystem paths.
Folders are allocated exclusively so existing data cannot be overwritten. A unique
run ID, start/end UTC and firmware boot identity are retained in `run.json`.

## Bundled measurements

`recording.csv` contains independent IMU samples batched into transport rows plus GPS context. Its 12 sensor columns
remain raw counts even when the GUI displays corrected values. Failed I2C reads
become empty sensor cells with status 0, never valid zero acceleration.

GPS context includes observation ID, RMC UTC, reception timestamp, age, validity,
latitude/longitude and speed. It uses the last observation received at or before
the left read, no older than one second. GPS is slower than the IMUs, so many rows
reference the same GPS observation. Repetition does not create new measurements.
Invalid/stale observations leave speed/coordinates blank. Original epochs are in
`raw/gnss.csv`, including recent pre-run epochs needed to interpret initial rows.

This deterministic association bundles the data for inspection while retaining the
information needed for later time/latency alignment. It does not assert that the
GPS solution was measured at the time its UART sentence was received. Two IMUs
also have separate FIFO-read times; transport rows are not synchronized conversions.

## Labels and repeated passes

Point encounters receive unique encounter IDs automatically. Normal/Bad Road labels
form sections with matching start/end encounter IDs. Every marker is acknowledged
with the MCU time and references its available GPS context. Optional condition IDs
(e.g. PH-001) identify the same physical defect across runs and speeds.

Annotation undo is append-only. An `undo` row names the marker IDs it reverses in
`undo_of`; a Normal-to-Bad-Road transition is one undoable group of two markers.
Review must apply these reversal records, not train directly on every CSV row.
Unacknowledged marker requests are retained in diagnostics and the run manifest.
Unmarked data are unknown, not automatically Normal Road. Point markers and rough
sections can overlap; review their physical meaning and class assignment later.

The complete GPS trace stays with sample rows/epochs; `run.json` stores start/end
positions as a summary. Coordinates alone do not establish exact pothole identity.
Confirm nearby/repeated features against video or field notes. Human reaction and
USB queueing mean tap timestamps are approximate encounter cues.

## Calibration and quality

The calibration profile is copied into each run and cannot change during recording.
The stationary source rows stay in `raw/calibration.csv`; processing can reproduce
bias subtraction and tilt rotation without changing raw sensor values. See
[calibration.md](calibration.md) for assumptions, provisional limits and GPS readiness.

`run.json` is created at start, atomically updated, and finalized with status,
quality counters and SHA-256 hashes. A status of complete means the operator stopped
cleanly; it is not an acceptance decision. Keep failed/incomplete runs for review.
Back up closed runs and retain a separate documented acceptance decision.

## Deferred processing

No `prepared/`, filters/window tensors, normalization or training splits are generated
now. When processing is implemented, it will align both IMUs and GNSS, apply each
run's saved calibration, review labels and derive both windowing methods from the
same eligible source data. Each model input is 64×13 (12 inertial channels + speed).
All traversals/windows from the same physical feature/control segment must share
one training/validation/test partition. Version that future dataset separately.

## Protocol 2 acquisition input

Select `left_ok == 1` or `right_ok == 1` separately to recover each six-axis stream.
Status 0 is absence in this transport row; -1 is a stopped channel. Keep FIFO depth,
read time and sequence/drop/fault counters when reviewing continuity. Do not build
128×13 model inputs directly by taking 128 CSV rows: transport row frequency varies.
Use the reviewed alignment/resampling pipeline later for both spatial and time
windows. Characterize FIFO service delay and GNSS solution-to-UART latency first;
current timestamps are reception/read times, not shared conversion timestamps.
