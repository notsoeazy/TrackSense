---
id: version-diff
title: Paper Version Diff (Original vs. Classification-Focused Revision)
domain: 00-overview
canonical_source: "Diff of 1PDNrsRBD3s3cxZhsJ77T3exGTO6e-um1kgQIEPL7oFI vs 11IdUI4NIHfu42naKRtU4GsaJlCva7lo0iDQ5S-xJdpk"
paper_sections: ["Abstract", "Ch 1", "Ch 2", "Ch 3", "References"]
tags: [diff, revision, scope-changes, removed-features, governance]
depends_on: [project-charter]
relates_to: [signal-processing-windowing, dataset-and-collection, telemetry-and-backend, survey-report-ui, testing-and-metrics]
implemented_in: []
---

# Paper Version Diff: Original vs. Classification-Focused Revision

## TL;DR (Agent Summary)
- The **Classification-Focused Revision** (`11IdUI4...`) is the **canonical** manuscript.
- The revision reframed TrackSense from a broad IoT/Web GIS hazard-alerting product into a **rigorous controlled experiment** comparing **Model A (fixed-time windowing)** vs. **Model B (distance-based spatial windowing)** on matched INT8 1D-CNNs.
- **Do NOT re-introduce removed features** (pitch/slope estimation, driver proximity alerts, peak-shock severity, synthetic Quarter-Car validation/test padding, live vehicle tracking) unless the user explicitly asks.

---

## Major Paradigm & Section-by-Section Changes

| Area | Original Draft (`1PDNrs...`) | Canonical Revision (`11IdUI...`) |
|---|---|---|
| **Core Contribution** | Build an IoT + TinyML + Web GIS hazard detection and driver-alerting platform. | **Compare fixed-time (Model A) vs. distance-based (Model B)** windowing with matched INT8 1D-CNNs across 5 speed bands; map report is a secondary demo. |
| **Title / Framing (Ch 1)** | Emphasized manual-survey bottlenecks, raw-streaming bandwidth gaps, and driver safety alerts. | Emphasizes speed-dependence of vibration signals and empirical comparison of windowing methods; explicitly states it is **not** a navigation or driver-assistance system. |
| **Sec 2.1.4 (Pitch / Grade)** | *Road Incline and Pitch Angle Estimation*: Complementary filter ($\alpha=0.98$), road grade $G=\tan(\theta)\times 100\%$, AASHTO Stopping Sight Distance ($d_{SSD}$), DPWH slope risk bands (<6%, 6–10%, ≥10%). | Replaced by *Sensor Orientation and Gravitational Effects*: notes gravity projection & calibration; **explicitly does NOT estimate road grade or pitch outputs.** |
| **Sec 2.1.5 (Filtering)** | Claimed bandpass isolates signatures "without introducing phase distortion". | Corrected: notes causal filters **can introduce phase delay**; cutoffs must be validated on recorded signals; identical preprocessing in training & inference. |
| **Sec 2.1.8 (Windowing)** | Assumed spatial windowing "eliminates velocity dependency" and guarantees translation invariance. | Framed neutrally as an **empirical hypothesis**; notes spatial windowing does not eliminate amplitude/suspension effects and flatten+dense is not strictly translation-invariant. |
| **Sec 3.1.1 (Speed Bands)** | `5–10`, `11–15`, `16–20`, `21–25`, `26–30` (gaps between integers). | Continuous non-overlapping intervals: `5–10`, `>10–15`, `>15–20`, `>20–25`, `>25–30 km/h`. |
| **Sec 3.1.1 (Balancing)** | *Synthetic Data Generation and Training Padding*: Python Quarter-Car simulation to pad sparse classes. | *Empirical Data Augmentation and Training Balancing*: empirical augmentation on **training windows only**; no unvalidated simulated multi-axis signals in val/test. |
| **Sec 3.1.1 (Segmentation)** | Spatial windowing only (`3.2 m`, `64×13`). | **Matched Dual Pipelines**: Model A (`0.64 s`, `0.32 s` stride, ~100 Hz resample) vs Model B (`3.2 m`, `1.6 m` stride, `0.05 m` step, speed-dependent anti-aliasing). Both `64×13`. |
| **Sec 3.1.2 (Splitting)** | Stratified random 80/20 split + 5-fold stratified CV. | **Disjoint route/location-group partitioning BEFORE windowing** (80% dev / 20% holdout, up to 5 grouped CV folds) to prevent overlapping-window leakage `[45]`. |
| **Sec 3.1.2 (Targets)** | Hard quality gate (`Macro F1 ≥ 0.90`, per-class `≥ 0.88`). | Marked as **provisional development targets** (not guaranteed outcomes); settings/thresholds locked on validation data before test. |
| **Sec 3.1.4 (Telemetry Payload)** | Included `hazard_class`, `peak_acceleration_g`, `pitch_angle`, `waveform_z` (64-sample array). | Streamlined to `event_id`, `device_id`, `timestamp`, `latitude`, `longitude`, `speed_kmh`, `condition_class`, `confidence`. Removed shock/pitch/waveform; added `event_id` for MQTT QoS 1 idempotency. |
| **Sec 3.1.4 (DBSCAN)** | Mandatory PostGIS DBSCAN ($\varepsilon=5\text{ m}$) merging into "verified hazard markers". | Individual event records retained for evaluation; class-aware 5 m consolidation is an **optional visualization aid** only. |
| **Sec 3.1.5 (Mapping UI)** | *Web GIS Application*: Google Maps tiles, real-time green vehicle tracker, geofenced driver proximity alert banner, inspection card with peak $g$, slope %, 64-pt waveform. | *Survey Report*: Map + legend + record table (Pothole, Speed Bump, Bad Road Surface). **No** live tracking, proximity warnings, severity/slope, crowdsourcing, or status management. |
| **Sec 3.5 (Evaluation)** | Single-model 5 m radius TP matching; Wilson score CIs + stratified bootstrap; 3.0 m lane-width claim. | **Paired encounter-level evaluation** (mean prob + argmax), explicit abstentions as errors, paired $\Delta\text{Macro-F1} = \text{Model B} - \text{Model A}$ with group-resampled 95% CI, separate preprocessing + inference latency (`320 ms` vs `192 ms` stride deadlines), 3.0 m target marked provisional. |
| **References** | 43 references; `[40]` cited SMARTCOMP 2017. | 45 references; `[40]` updated to Sensors 2017 SmartRoadSense; added `[44]` DPWH DO 120 s.2019 (RBIA) and `[45]` Dehghani et al. 2019 (overlapping window leakage). |
| **Table 2.2 Typo Fix** | Proposed System listed "Corrugation" as 4th class. | Fixed to "Bad Road Surface". |

---

## Connected Nodes
- ← Canonical charter: [project-charter.md](project-charter.md)
- → Implementation conflicts: [paper-vs-implementation.md](../02-hardware/paper-vs-implementation.md)
- → Updated windowing spec: [signal-processing-windowing.md](../01-theory/signal-processing-windowing.md)
- → Updated evaluation spec: [testing-and-metrics.md](../05-evaluation-plan/testing-and-metrics.md)
