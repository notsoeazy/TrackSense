# TrackSense Research Knowledge Graph (`notes/`)

> **Purpose:** Structured, traversable knowledge graph distilled from the TrackSense thesis manuscripts (Chapters 1–3). Designed so AI agents and researchers can navigate specifications, equations, literature, hardware designs, ML protocols, and implementation deltas **without re-reading the full Google Docs**.

## Canonical Source Hierarchy

1. **Active Canonical Paper:** *TrackSense — Chapters 1–3 (Classification-Focused Revision)* (`11IdUI4NIHfu42naKRtU4GsaJlCva7lo0iDQ5S-xJdpk`, Nov 2026) — **Default truth for all research claims, experiments, and scope.**
2. **Superseded Draft:** *TrackSense: An ESP32-Based Road Hazard Detection and Mapping System Using Inertial Sensors and Convolutional Neural Networks* (`1PDNrsRBD3s3cxZhsJ77T3exGTO6e-um1kgQIEPL7oFI`) — Archived for diff history only; see [version-diff.md](00-overview/version-diff.md).
3. **Repo Implementation Truth:** For hardware wiring, firmware, and data-gathering software, check [paper-vs-implementation.md](02-hardware/paper-vs-implementation.md) and [`datagathering/docs/`](../datagathering/docs/) — several confirmed bench/hardware decisions supersede typos or legacy prose in Chapter 3.

---

## AI Agent Traversal Protocol

1. **Orient first:** Read this `README.md` (or parse [`graph.json`](graph.json) for programmatic node/edge lookup).
2. **Jump by task:** Use the **Task → Node Router** below to open only the 1–3 nodes relevant to your task.
3. **Follow graph edges:** Every node ends with a `## Connected Nodes` section and starts with YAML frontmatter (`depends_on`, `relates_to`, `implemented_in`). Follow links only when you need upstream equations or downstream constraints.
4. **Check conflicts before coding:** Before writing firmware, preprocessing, or ML code, always check [paper-vs-implementation.md](02-hardware/paper-vs-implementation.md) so you don't implement superseded pinouts, rates, or removed features.
5. **Check version boundaries before writing prose:** Before drafting thesis text or UI features, check [version-diff.md](00-overview/version-diff.md) so removed scope (slope/pitch estimation, driver proximity alerts, synthetic Quarter-Car test data) does not creep back in.

---

## Knowledge Graph Map

```mermaid
flowchart LR
    HUB["TrackSense Knowledge Graph"]

    HUB --> OV["00 Overview"]
    OV --> PC["project-charter.md"]
    OV --> VD["version-diff.md"]

    HUB --> TH["01 Theory & RRL"]
    TH --> RT["road-taxonomy.md"]
    TH --> SP["suspension-and-imu-physics.md"]
    TH --> SW["signal-processing-windowing.md"]
    TH --> RS["related-studies.md"]

    HUB --> HW["02 Hardware & Setup"]
    HW --> CB["components-and-bom.md"]
    HW --> WP["wiring-power-calibration.md"]
    HW --> PI["paper-vs-implementation.md"]

    HUB --> ML["03 ML & TinyML"]
    ML --> DC["dataset-and-collection.md"]
    ML --> CN["cnn-architecture-training.md"]
    ML --> QE["quantization-and-edge.md"]

    HUB --> TG["04 Telemetry & GIS"]
    TG --> TB["telemetry-and-backend.md"]
    TG --> SR["survey-report-ui.md"]

    HUB --> EV["05 Evaluation & Plan"]
    EV --> TM["testing-and-metrics.md"]
    EV --> SM["schedule-milestones.md"]

    SP --> SW
    RT --> DC
    SW --> CN
    DC --> CN
    CN --> QE
    QE --> TB
    TB --> SR
    QE --> TM
    DC --> TM
    WP --> PI
```

---

## Task → Node Router

| If you are working on... | Start with these nodes | Also check |
|---|---|---|
| **Thesis scope, RQs, objectives, abstract** | [project-charter.md](00-overview/project-charter.md) | [version-diff.md](00-overview/version-diff.md) |
| **Checking what changed between the two Google Docs** | [version-diff.md](00-overview/version-diff.md) | [paper-vs-implementation.md](02-hardware/paper-vs-implementation.md) |
| **Class labels, annotation precedence, defect definitions** | [road-taxonomy.md](01-theory/road-taxonomy.md) | [dataset-and-collection.md](03-ml-tinyml/dataset-and-collection.md) |
| **IMU physics, unsprung mass, coordinate axes (SAE J670)** | [suspension-and-imu-physics.md](01-theory/suspension-and-imu-physics.md) | [wiring-power-calibration.md](02-hardware/wiring-power-calibration.md) |
| **DSP filtering (0.5–15 Hz), Model A vs Model B windowing, 64×13 tensor** | [signal-processing-windowing.md](01-theory/signal-processing-windowing.md) | [cnn-architecture-training.md](03-ml-tinyml/cnn-architecture-training.md) |
| **Literature benchmarks, citations `[1]`–`[45]`** | [related-studies.md](01-theory/related-studies.md) | [testing-and-metrics.md](05-evaluation-plan/testing-and-metrics.md) |
| **Hardware parts, BOM, costs (PHP), software free tiers** | [components-and-bom.md](02-hardware/components-and-bom.md) | [wiring-power-calibration.md](02-hardware/wiring-power-calibration.md) |
| **ESP32-S3 wiring, Cat5e QwiicBus, power budget, calibration** | [wiring-power-calibration.md](02-hardware/wiring-power-calibration.md) | [paper-vs-implementation.md](02-hardware/paper-vs-implementation.md) |
| **Resolving paper vs firmware/code conflicts or thesis typos** | [paper-vs-implementation.md](02-hardware/paper-vs-implementation.md) | [`datagathering/docs/paper-review.md`](../datagathering/docs/paper-review.md) |
| **Field data gathering, speed bands, grouped splits, augmentation** | [dataset-and-collection.md](03-ml-tinyml/dataset-and-collection.md) | [road-taxonomy.md](01-theory/road-taxonomy.md) |
| **1D-CNN architecture, loss, Adam, class weights, CV** | [cnn-architecture-training.md](03-ml-tinyml/cnn-architecture-training.md) | [signal-processing-windowing.md](01-theory/signal-processing-windowing.md) |
| **TFLite INT8 quantization, Tensor Arena, ESP32-S3 dual-core** | [quantization-and-edge.md](03-ml-tinyml/quantization-and-edge.md) | [testing-and-metrics.md](05-evaluation-plan/testing-and-metrics.md) |
| **MQTT payload, trigger thresholds, Supabase PostGIS, DBSCAN** | [telemetry-and-backend.md](04-telemetry-gis/telemetry-and-backend.md) | [survey-report-ui.md](04-telemetry-gis/survey-report-ui.md) |
| **Map-based survey report UI (Leaflet/OSM/Vercel)** | [survey-report-ui.md](04-telemetry-gis/survey-report-ui.md) | [version-diff.md](00-overview/version-diff.md) |
| **25-run field evaluation, confusion matrices, paired F1 CI, latency** | [testing-and-metrics.md](05-evaluation-plan/testing-and-metrics.md) | [dataset-and-collection.md](03-ml-tinyml/dataset-and-collection.md) |
| **Project timeline, WBS phases, defense milestones** | [schedule-milestones.md](05-evaluation-plan/schedule-milestones.md) | [components-and-bom.md](02-hardware/components-and-bom.md) |

---

## Quick Reference Card (Canonical Parameters)

| Parameter | Canonical Value | Source Node |
|---|---|---|
| **Core Experiment** | Paired comparison: **Model A (Fixed-Time)** vs **Model B (Distance-Based)** matched INT8 1D-CNNs | [project-charter.md](00-overview/project-charter.md) |
| **Classes (4)** | `Normal Road`, `Pothole`, `Speed Bump`, `Bad Road Surface` | [road-taxonomy.md](01-theory/road-taxonomy.md) |
| **Label Precedence** | `Pothole > Speed Bump > Bad Road Surface > Normal Road` (labeling only, not severity) | [road-taxonomy.md](01-theory/road-taxonomy.md) |
| **Speed Envelope** | `5–30 km/h` across 5 bands (`5–10`, `>10–15`, `>15–20`, `>20–25`, `>25–30 km/h`) | [dataset-and-collection.md](03-ml-tinyml/dataset-and-collection.md) |
| **MCU / Sensors** | `ESP32-S3-N16R8` + 2× `ICM-20649` (±30 g, ±2000 °/s, 375 Hz poll) + `u-blox NEO-M8N` (5 Hz impl / 5–10 Hz paper) | [components-and-bom.md](02-hardware/components-and-bom.md) |
| **Filter Passband** | Causal 1st-order HPF `0.5 Hz` + LPF `15.0 Hz` at `375 Hz` | [signal-processing-windowing.md](01-theory/signal-processing-windowing.md) |
| **Input Tensor** | `64 × 13` (6 Left IMU + 6 Right IMU + 1 normalized GNSS speed) | [signal-processing-windowing.md](01-theory/signal-processing-windowing.md) |
| **Model A (Fixed-Time)** | `0.64 s` window, `0.32 s` stride (50% overlap), resampled to 64 pts (~100 Hz); `320 ms` deadline | [signal-processing-windowing.md](01-theory/signal-processing-windowing.md) |
| **Model B (Spatial)** | `3.2 m` window, `1.6 m` stride (50% overlap), `0.05 m` step (64 pts); `192 ms` deadline @ 30 km/h | [signal-processing-windowing.md](01-theory/signal-processing-windowing.md) |
| **1D-CNN Size** | `73,348` params (`~293.4 KB` FP32 → `~73.3 KB` INT8 in NOR Flash) | [cnn-architecture-training.md](03-ml-tinyml/cnn-architecture-training.md) |
| **Telemetry Trigger** | Non-normal class, provisional Softmax `P ≥ 0.75`, GNSS speed `5–30 km/h` | [telemetry-and-backend.md](04-telemetry-gis/telemetry-and-backend.md) |
| **Cloud Stack** | HiveMQ Cloud (MQTT QoS 1) → Supabase PostgreSQL/PostGIS → Vercel + Leaflet.js + OSM/CARTO (`PHP 0`) | [telemetry-and-backend.md](04-telemetry-gis/telemetry-and-backend.md) |
| **Field Test** | `25` passes (5 passes × 5 speed bands) on pre-mapped Naga City circuit; paired encounter-level macro-F1 | [testing-and-metrics.md](05-evaluation-plan/testing-and-metrics.md) |
| **Hardware + Field Cost** | `PHP 11,403` hardware + `~PHP 2,550` fuel = `~PHP 13,953` | [components-and-bom.md](02-hardware/components-and-bom.md) |
