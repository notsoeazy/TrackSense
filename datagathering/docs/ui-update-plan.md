# Recording UI finalization plan

Status: implemented and checked with the workflow refinements below, 2026-12-03.
Filtering research and changes are deferred. Firmware acquisition and raw recording
remain as currently implemented.

## Agreed behavior and planning assumptions

- Keep the existing Live Sensors and Recording tabs.
- Show a results window after each completed 20-second calibration attempt.
- Show all six axes for each IMU in graphs, alongside numeric values.
- Add live GPS position on a map and a clear speed display in km/h.
- Preserve the current annotation behavior: Pothole and Speed Bump are point
  markers; Normal Road and Bad Road are start/end sections. End Section and Undo
  Last Label remain. Do not implement the alternative unified annotation workflow.
- Original IMU output counts, calibration profiles, annotations and GPS logs remain
  the research record. Display changes must not alter those measurements.

Planning defaults, rather than previously finalized user choices: graphs show a
rolling 10 seconds, target 20 redraws/s, and use an online basemap. These defaults
will be checked for responsiveness on the actual laptop before being called final.

## 1. Calibration completion report

Rename the action to **Capture stationary baseline · 20 s**. Retain the parked,
engine-off, fixed-mount and aligned-forward-axis instructions and attestation.
Show elapsed/remaining capture time, then open one nonblocking results window per
attempt, including failed attempts. Closing the window must not interrupt reception.

The report compares Left and Right side by side:

| Item | Display |
|---|---|
| Overall outcome | Baseline passed / failed; specific failure reasons |
| Capture duration | Actual baseline duration |
| Samples | Valid six-axis samples per IMU; expected nominal count/coverage |
| Observed rate | Per-side samples over their own timestamp spans; label as read-time estimate |
| Acceleration mean | X/Y/Z in g, plus gravity-vector magnitude |
| Gyro bias | X/Y/Z in degrees/s |
| Stationarity | Per-axis acceleration and gyro standard deviations, with current acceptance limits |
| Acquisition health | Sequence gaps, drop/fault counter changes, per-side faults and FIFO backlog summary |
| GPS | Separate valid/waiting/stale status and speed; not a GPS calibration result |
| Data handling | Original counts remain unchanged; corrections/profile are saved with each run |

On success, offer **Continue** and **Repeat baseline**. Continue closes the report;
it does not bypass the existing IMU/GPS confirmation checks. On failure, offer
**Retry baseline** and **Close**, with concrete reasons such as movement or too few
left-side samples. Retry is enabled only when capture prerequisites are satisfied.
Provide **View baseline report** so dismissing the window does not lose the result.

The report is observational. It must not introduce new acceptance thresholds or
claim yaw alignment, accelerometer scale calibration, dynamic gravity removal or
GPS position calibration. Preserve the current confirmation checks before Start Run.

Implementation ownership: extend calibration analysis to return structured metrics
and failure reasons for both sides, even when one side fails. Use that same analysis
for acceptance and report rendering, retaining a raising wrapper if current callers
need it. Do not duplicate calibration rules in GUI code. Capture owns attempt state
and completion events; GUI owns the results window. Aborted/disconnected attempts
show an explicit interrupted status and never a passed report from a previous boot.

## 2. Six-axis Live Sensors view

Use four timestamped graphs in a two-by-two layout:

| | Left IMU | Right IMU |
|---|---|---|
| Top | Acceleration X/Y/Z, g | Acceleration X/Y/Z, g |
| Bottom | Gyro X/Y/Z, degrees/s | Gyro X/Y/Z, degrees/s |

Include axis legends, time markings, numeric scale labels and latest numeric values.
Keep X/Y/Z colors consistent. Clearly identify the existing calibrated preview once
a baseline is available; do not mix corrected and uncorrected history in one trace.
Clear/restart history when the preview calibration changes or a new connection starts.

Graph history must come from full-rate timestamped samples, independently for each
sensor. The current five-Hz snapshots of latest values are not enough: they can
miss short impacts. Do not manufacture synchronized pairs from asynchronous rows.
Use pixel-width min/max rendering where needed so narrow peaks remain visible;
missing samples and faults create visible breaks rather than false connecting lines.

Separate three rates in explanatory text: nominal sensor output 375 Hz, measured
per-side reception rate, and graph redraw rate. Keep nominal ODR out of FPS labels.
The target is 20 redraws/s, not 375 screen redraws/s.

Pause graph drawing and graph-only history delivery when Live Sensors is hidden.
Continue serial reception, calibration, GPS handling, annotations and raw recording.
On return, start a clearly fresh graph history rather than implying hidden history
was retained. Also pause redraws when minimized; resume without connecting over gaps.

Implementation ownership: reuse Tk Canvas first; no plotting dependency is planned.
The worker publishes bounded timestamped preview batches through a separate display
path. Keep status snapshots coalesced and recording loss detection unchanged.
Bound display queues/history; if the display falls behind, mark a preview gap rather
than delaying recording or replaying an unbounded UI backlog. All Tk calls stay on
the GUI thread.

## 3. GPS map and speed

Add a **Location** tab so maps do not crowd the graphs or annotation controls.
Show latitude/longitude, GPS validity, fix age, speed in km/h and one current-position
marker. Keep a compact speed/fix indicator on Recording so the passenger does not
need to switch tabs during labeling. Location works after Connect, without requiring
calibration or an active run.

Use the existing checksum-validated RMC coordinates and receiver-reported speed.
Update position/speed only from fresh valid fixes; expected GPS updates are 5 Hz.
On an invalid/stale fix, show unavailable speed and label any retained marker
**Last known location**, with its age. Never substitute zero speed for a missing fix.
On disconnect/reconnect, clear the current marker/status to avoid mixing boot epochs.
Provide zoom and **Center on vehicle**; manual map panning must remain usable.
Do not add route editing, geocoding, accounts or annotation markers on the map.

Use an online tile basemap with visible provider attribution. Implementation uses
native Tk PNG rendering and a dedicated standard-library network/cache thread,
without a new dependency. Tile usage terms were reviewed; Windows still needs a
physical desktop/COM-port check. Tile requests must be asynchronous, have bounded timeouts/work,
and cease new requests when Location is hidden. Do not add a provider framework.

Internet/tile failures show **Map unavailable** while valid GPS coordinates/speed and
recording continue. Map tiles require internet and disclose the viewed area to the
tile provider. Offline map downloads are outside this update. Test failure behavior
with network access disabled; never let a tile request block capture or Stop Run.

## 4. Recording and annotation clarity

Preserve the working sequence:

**Connect → stationary baseline → review report → Confirm IMU + GPS → Start Run
→ annotate → Stop Run → saved summary.**

- Pothole / Speed Bump: one timestamped point marker, requiring later event review.
- Normal Road / Bad Road: start a section; selecting the other ends the preceding
  section and starts the new one. Clicking the active class again does not restart it.
- End Section: close the active section, leaving subsequent data unlabeled.
- Undo Last Label: append a reversal record and restore the previous active-section
  state. Original annotations and sensor data stay intact.

Show the active section prominently using readable names and elapsed time, plus
marker acknowledgement/pending state. Disable End Section when no section is active.
Keep point markers usable within a road section. Add short helper text explaining
point versus section controls. Do not add start/end encounters in this update.

Keep elapsed recording time, per-side sample counts/rates, acquisition faults/drops,
GPS freshness and save path visible without overwhelming the passenger. Put detailed
quality/FIFO information in the report and saved-run summary. The completion summary
must distinguish saved files from a declaration of research-quality acceptance.

## Delivery sequence and affected layers

1. **Calibration report:** laptop/calibration.py analysis, laptop/capture.py attempt
   state/events, laptop/gui.py report window; calibration/capture/Tk tests.
2. **Full-rate graphs:** capture worker preview batches/visibility commands and GUI
   graph buffers/render scheduling; serial/GUI tests. Preserve the existing recorder
   path and validate bounded display work before adding the map.
3. **Location tab:** GUI map widget and validity handling, worker snapshot fields only
   where necessary, laptop/requirements.txt if the widget is adopted; mock-map tests
   and desktop integration checks.
4. **Workflow clarity:** annotation/status labels, button readiness, calibration report
   reopening and saved-run summary; annotation/lifecycle regression checks.
5. **Documentation:** README, calibration and verification guides describe the new
   screens, map internet requirement, display rates and unchanged raw-data handling.

No firmware/protocol changes are planned. Extend existing model/worker ownership;
introduce no new service or generic UI framework. A small map-view module is justified
only if needed to isolate tile-widget lifecycle from the recorder window.

## Acceptance checks

- Successful and failed 20-second attempts each produce exactly one accurate report;
  both sensors have available diagnostics even if one fails. Reopening works;
  interrupted attempts and reconnects cannot reuse an old passed result.
- Continue does not enable Start Run without current IMU/GPS confirmation. Retry
  respects prerequisites. Raw counts and saved calibration/run records remain intact.
- A short synthetic impact between the former 200 ms snapshots appears in a graph;
  all twelve axes are visible with correct units, side assignment and independent
  timestamps. Faults/gaps and calibration changes never produce fabricated continuity.
- Hidden/minimized graphs stop drawing. Switching tabs repeatedly does not leak
  timers or buffers. Deliberately slow rendering never blocks recording.
- Valid, invalid, stale, missing and independent GPS/IMU states display correctly.
  No fix is plotted at 0,0 as a placeholder. Tile timeout/offline state leaves the
  serial worker, labels, coordinate/speed display and Stop Run responsive.
- Existing point/section switching, End Section, undo, pending acknowledgements,
  stop/disconnect recovery and file hashes pass regression tests.
- Replay representative full-rate telemetry with graphs/map visible and hidden,
  compare recorded sequences/counts/values for equality, and exercise bounded queues.
  Mock tile service and serial ports in automated tests; no live network/hardware
  dependence for the test suite.
- Manually check Linux and Windows layout, keyboard focus, units/legends, dialogs,
  resize/minimize behavior and map dependency packaging. Measure responsiveness on
  the actual laptop. A full-assembly recording remains the final throughput check.

## Deferred scope

Filter selection or implementation, firmware sampling changes, model training,
spatial/time window generation, automatic pothole classification, offline basemaps,
route editing, and changes to annotation semantics.

## Implemented refinements from the final workflow request

- Annotation controls, Start/Stop, speed and activity feedback live outside the tabs,
  so Live Sensors is directly usable during annotation. Active road sections have
  a highlighted button and acknowledged-device-time duration.
- The activity log distinguishes requested versus acknowledged markers, retains
  500 lines and opens separately on small screens to preserve graph space.
- Calibration analysis has one source for acceptance and both-side diagnostics;
  completion/failure reports are nonmodal and reopenable.
- Preview is a bounded independent stream; map requests run on a separate thread.
  Neither path sends new sensor requests. No firmware/filter changes in this UI update.
- Accidental USB loss saves a last-sample boundary, open section, unacknowledged
  markers, complete CSV rows, incomplete raw tail and hashes. File finalization
  attempts to flush/close all outputs even after an individual I/O error.
- Persistent writes are checkpointed approximately once per second. Forced process
  termination/power loss and bytes that never reached the laptop remain limitations.
- Offline/tile/DNS failures disable the basemap without disabling capture or GPS.

See verification.md for executed tests and visual inspection, rather than treating
all of the original proposed acceptance checks as completed on physical hardware.
