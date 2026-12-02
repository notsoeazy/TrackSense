---
id: dataset-and-collection
title: Field Data Collection, Speed Bands, Partitioning & Balancing
domain: 03-ml-tinyml
canonical_source: "TrackSense — Chapters 1–3 (Classification-Focused Revision)"
paper_sections: ["2.1.7", "2.1.11", "3.1.1 (Parts 1–3)", "3.1.2 (Part 4)"]
tags: [dataset, speed-bands, ordinances, naga-city, augmentation, grouped-split, leakage, annotation]
depends_on: [road-taxonomy, signal-processing-windowing]
relates_to: [cnn-architecture-training, testing-and-metrics, wiring-power-calibration]
implemented_in: [datagathering/docs/dataset-plan.md, README.md]
---

# Field Data Collection, Speed Bands, Partitioning & Balancing

## TL;DR (Agent Summary)
- **Operating Speed Envelope:** **`5–30 km/h`** grounded in Philippine RA 4136 `[37]`, DOTr-DPWH-DILG JMC 2018-001 `[38]`, and **Naga City Ordinance No. 2019-099** `[39]` (30–40 km/h urban streets, 20 km/h commercial/school zones).
- **5 Non-Overlapping Speed Bands:** `5–10`, `>10–15`, `>15–20`, `>20–25`, `>25–30 km/h`.
- **Survey Coverage & Target Quotas:** `30–50 km` of urban asphalt & concrete roads in Naga City / Camarines Sur; target `100` spatial windows per class per band = **`500` windows/class** (`2,000` total target).
- **Leakage Prevention (Critical):** Assign **disjoint route/location groups** (~80% development / ~20% holdout, up to 5 grouped CV folds) **BEFORE** generating overlapping windows `[45]`.
- **Class Balancing:** Inverse class frequency weighting `[31]` + empirical augmentation on **training windows only** (never validation/holdout; no unvalidated synthetic multi-axis data in val/test).

---

## 1. Operational Speed Bands & Regulatory Basis (Sec 2.1.7, 3.1.1)

| Speed Band | Speed Range | Regulatory Context |
|---|---|---|
| **Band 1** | `5 – 10 km/h` | Above 5 km/h standstill gate (filters idling/stops) |
| **Band 2** | `>10 – 15 km/h` | Congested urban / slow defect traversal |
| **Band 3** | `>15 – 20 km/h` | School zones & Naga City central commercial district (`20 km/h` cap `[39]`) |
| **Band 4** | `>20 – 25 km/h` | Standard urban transit |
| **Band 5** | `>25 – 30 km/h` | General municipal street limit (`30 km/h` under RA 4136 Sec 35 & JMC 2018-001 `[37], [38]`) |

*(Target Naga City corridors mentioned: Peñafrancia Ave, Magsaysay Ave, Roxas Ave, Panganiban Drive.)*

---

## 2. Two-Person Collection & Annotation Protocol (Sec 3.1.1 Part 1)
- **Mode:** Edge device runs in continuous raw telemetry streaming mode (**TinyML inference disabled**).
- **Roles:** Driver operates the test vehicle (2005 Mazda 3 sedan initially) within safe/lawful speeds; researcher passenger annotates encounters on the laptop GUI (`datagathering/`).
- **Recorded Metadata per Encounter:** Survey-run ID, physical condition or control-segment ID (`Defect ID`, e.g., `PH-001`), class label, encounter timestamp, and start/end times for sustained sections (`Normal Road`, `Bad Road Surface`).
- **Verification:** Synchronized `1080p / 60 FPS` dashcam video is used post-run to correct human reaction/button delays and resolve ambiguous encounters.
- **Single Source of Truth:** Both Model A (fixed-time) and Model B (distance-based) datasets are derived from the **exact same raw recordings**.

---

## 3. Target Dataset Quotas (Table 3.2)

| Surface Class | Target per Band | Total Target Windows |
|---|---|---|
| Pothole | 100 × 5 bands | 500 |
| Speed Bump | 100 × 5 bands | 500 |
| Bad Road Surface | 100 × 5 bands | 500 |
| Normal Road | 100 × 5 bands | 500 |
| **Total** | **400 / band** | **2,000** |

- **Note:** Report both **window counts** (which may differ between Model A and Model B) and **underlying independent physical encounter counts**.

---

## 4. Disjoint Grouped Splitting & Leakage Prevention (Sec 3.1.2 Part 4)
- **Rule:** Partition raw recordings into **~80% development** and **~20% holdout** (and up to **5 grouped CV folds** within development `[32]`) by **entire disjoint route or location groups** (with boundary buffers if needed) **BEFORE** sliding-window segmentation.
- **Why:** Overlapping windows from the same traversal or repeated passes over the same physical defect are correlated; random splitting inflates metrics via leakage (Dehghani et al. `[45]`).
- **Parity:** Model A and Model B share the **exact same raw-data group assignments and validation folds**.

---

## 5. Class Imbalance & Empirical Augmentation Policy (Sec 2.1.11, 3.1.1 Part 3)
- Real-world driving is heavily skewed toward Normal Road (e.g., Raslan et al. `[36]` observed 86% normal vs <1% potholes, causing 0%-recall collapse without balancing).
- **Allowed Balancing (Training Partition ONLY):**
  1. Inverse class frequency weighting in cross-entropy loss `[31]`, computed from each model's training partition.
  2. Empirical time-series augmentation (small validated shifts, amplitude perturbations, or class-specific overlap strides) that preserve the label and speed information.
- **Strictly Prohibited:**
  - Augmenting validation or holdout/test sets.
  - Using unvalidated synthetic/simulated multi-axis signals in validation or test sets.
  - Hiding sparse class-speed cells (report shortages explicitly and collect more safe field passes if possible).

---

## Connected Nodes
- ← Class taxonomy & precedence: [road-taxonomy.md](../01-theory/road-taxonomy.md)
- ← Dual windowing & tensor format: [signal-processing-windowing.md](../01-theory/signal-processing-windowing.md)
- → CNN training & CV: [cnn-architecture-training.md](cnn-architecture-training.md)
- → Independent 25-run evaluation: [testing-and-metrics.md](../05-evaluation-plan/testing-and-metrics.md)
- ↔ Repo dataset schema: [`datagathering/docs/dataset-plan.md`](../../datagathering/docs/dataset-plan.md)
