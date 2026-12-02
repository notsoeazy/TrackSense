---
id: testing-and-metrics
title: Field Testing Protocol & Quantitative Evaluation Criteria
domain: 05-evaluation-plan
canonical_source: "TrackSense — Chapters 1–3 (Classification-Focused Revision)"
paper_sections: ["3.5.1 (Table 3.8)", "3.5.2 (Table 3.9)"]
tags: [evaluation, field-testing, 25-runs, confusion-matrix, macro-f1, paired-comparison, bootstrap-ci, haversine, latency, abstention]
depends_on: [dataset-and-collection, signal-processing-windowing, quantization-and-edge, telemetry-and-backend]
relates_to: [project-charter, version-diff, related-studies]
implemented_in: [datagathering/docs/verification.md]
---

# Field Testing Protocol & Quantitative Evaluation Criteria

## TL;DR (Agent Summary)
- **Test Circuit:** Independent, pre-mapped urban road route in **Naga City** surveyed on foot beforehand to create a fixed georeferenced ground-truth inventory across all 4 classes (including Normal Road control segments).
- **25 Planned Runs:** `5` passes × `5` speed bands (`5–10`, `>10–15`, `>15–20`, `>20–25`, `>25–30 km/h`) under comparable dry conditions. Raw synchronized IMU + GNSS logs are retained so **both INT8 models are evaluated on the exact same encounters**.
- **Primary Comparison (Paired Encounter-Level):**
  - Windows whose center-time falls inside an encounter interval are aggregated via a **locked common rule (mean probability → argmax)** into one predicted class per encounter.
  - **Abstentions** (missing eligible windows / invalid inputs) are tabulated explicitly and counted as **classification errors** for the true class; low-confidence predictions are **not** discarded in primary scoring.
  - **Headline Metric:** Paired $\Delta\text{Macro-F1} = \text{Macro-F1}_{\text{Model B (spatial)}} - \text{Macro-F1}_{\text{Model A (fixed-time)}}$ overall and per speed band, with **group-resampled 95% confidence intervals** (preserving matched encounters and repeat passes).
- **Secondary Metrics:** Window-level metrics, false positives on normal control segments, **ESP32-S3 latency** (preprocessing + inference separately vs. `320 ms` / `192 ms` stride deadlines), and **mean Haversine localization error** (provisional `3.0 m` objective).

---

## 1. Pre-Mapped Ground-Truth Field Testing (Sec 3.5.1, Table 3.8)
- **Route Selection Criteria:**
  1. Safe, lawful traversal across `5–30 km/h`.
  2. Continuous open-sky GNSS line of sight.
  3. Representative physical pavement conditions across all 4 classes (Potholes, Speed Bumps, Bad Road Surface, Normal Road control sections).
- **Band Assignment:** Determined by actual **measured GNSS speed** at each encounter; stops, deviations, and unavailable class-speed cells are logged transparently.

| Speed Band | Target Constraint | Passes |
|---|---|---:|
| Band 1 | `5 – 10 km/h` | 5 |
| Band 2 | `>10 – 15 km/h` | 5 |
| Band 3 | `>15 – 20 km/h` | 5 |
| Band 4 | `>20 – 25 km/h` | 5 |
| Band 5 | `>25 – 30 km/h` | 5 |
| **Total** | **Full `5–30 km/h` envelope** | **25** |

---

## 2. Encounter Matching & Outcome Definitions (Sec 3.5.1)
Each independently annotated defect traversal and normal control interval is paired across both models by `(encounter_id, ground_truth_class, pass_id, gnss_speed)`:
- **TP (True Positive):** Ground truth = class $c$ AND predicted = class $c$.
- **FN (False Negative):** Ground truth = class $c$ AND (predicted $\neq c$ OR abstention/missed).
- **FP (False Positive):** Predicted = class $c$ AND ground truth $\neq c$.
- **TN (True Negative):** Neither ground truth nor prediction is class $c$.

*(Encounter interval definitions and matching rules are finalized on validation data and locked before touching test data.)*

---

## 3. Evaluation Dimensions & Criteria (Sec 3.5.2, Table 3.9)

| Evaluation Dimension | Metric | Protocol / Target Status |
|---|---|---|
| **Overall Classification** | 4×4 Confusion Matrix, per-class P/R/F1, **Macro F1-Score**, Overall Accuracy, Support, Abstention Rate `[33]` | Both INT8 models on identical 25-run dataset; provisional dev target `Macro F1 ≥ 0.90`, per-class `≥ 0.88`. |
| **Speed-Band Robustness** | Per-band 4×4 Confusion Matrices + **Paired $\Delta\text{Macro-F1}$** (`Model B − Model A`) + 95% group-resampled CI | Positive $\Delta$ favors spatial (Model B); negative favors fixed-time (Model A). Do not claim superiority unless supported by data & uncertainty bounds. |
| **Spatial Localization (Secondary)** | **Mean Haversine Error ($d_{\text{error}}$)** `[35]` | Matched event GNSS coords vs. foot-survey reference (report reference method & uncertainty; consolidated report positions evaluated separately). `3.0 m` is a **provisional engineering objective**, not proof of lane-level GNSS accuracy. |
| **Embedded Latency (Secondary)** | **On-Device Preprocessing + Inference Time**, SRAM/Arena, Backlog | ESP32-S3 hardware timer on identical replayed streams. Deadlines: **Model A `320 ms`**, **Model B `192 ms` @ 30 km/h**. |

---

## Connected Nodes
- ← Dataset & grouped split rules: [dataset-and-collection.md](../03-ml-tinyml/dataset-and-collection.md)
- ← Dual windowing pipelines: [signal-processing-windowing.md](../01-theory/signal-processing-windowing.md)
- ← INT8 parity & Core 1 deadlines: [quantization-and-edge.md](../03-ml-tinyml/quantization-and-edge.md)
- ← Haversine & DBSCAN specs: [telemetry-and-backend.md](../04-telemetry-gis/telemetry-and-backend.md)
- ↔ Literature context: [related-studies.md](../01-theory/related-studies.md)
