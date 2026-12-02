---
id: schedule-milestones
title: Development Schedule, WBS & Milestones (23-Week Plan)
domain: 05-evaluation-plan
canonical_source: "TrackSense — Chapters 1–3 (Classification-Focused Revision)"
paper_sections: ["3.4 (Table 3.7, Figure 3.5)"]
tags: [schedule, wbs, gantt, milestones, timeline, defense]
depends_on: [project-charter]
relates_to: [components-and-bom, dataset-and-collection, testing-and-metrics]
implemented_in: []
---

# Development Schedule, WBS & Milestones (23-Week Plan)

## TL;DR (Agent Summary)
- **Total Duration:** **23 Weeks** — **November 2, 2026 → April 11, 2027** across **6 Phases** (`T1.1` through `T6.2`).
- **Key Deadlines:**
  - Technical Completion: **End of March 2027** (`W21`)
  - Oral Thesis Defense: **Mid-April 2027** (`W22–W23`)

---

## Work Breakdown Structure (Table 3.7)

| Code | Phase / Task | Duration | Window | Deliverable |
|---|---|---:|---|---|
| **Phase 1** | **Hardware Setup & Calibration** | **3 wks** | **W1–W3 (Nov 2 – Nov 22)** | **Calibrated Edge Sensing Unit** |
| `T1.1` | Hardware Fabrication & Assembly | 2 wks | W1–W2 | Assembled and encased sensing unit |
| `T1.2` | Sensor Calibration & Testing | 1 wk | W3 | Verified zero-reference calibration profile |
| **Phase 2** | **Road Data Collection & Preprocessing** | **7 wks** | **W4–W10 (Nov 23 – Jan 10)** | **Labeled Tensor Dataset** |
| `T2.1` | Road Data Collection & Annotation | 6 wks | W4–W9 | Annotated raw sensor event logs |
| `T2.2` | Signal Filtering & Tensor Generation | 4 wks | W7–W10 | Matched fixed-time & distance-based training tensors |
| **Phase 3** | **Machine Learning Model Development** | **6 wks** | **W9–W14 (Dec 28 – Feb 7)** | **Embedded Edge AI Firmware** |
| `T3.1` | Matched 1D-CNN Model Training & Validation | 4 wks | W9–W12 | Two trained models & comparative validation results |
| `T3.2` | Model Quantization & Edge Deployment | 3 wks | W12–W14 | Both quantized models tested on the same ESP32-S3 |
| **Phase 4** | **Cloud Telemetry & Road Condition Reporting** | **8 wks** | **W7–W14 (Dec 14 – Feb 7)** | **Prototype Road Condition Survey Report** |
| `T4.1` | Cloud Database & Spatial Backend Setup | 5 wks | W7–W11 | Deployed database & spatial clustering engine |
| `T4.2` | Map-Based Survey Report Development | 5 wks | W10–W14 | Map of detected condition classes & locations |
| **Phase 5** | **System Integration, Testing & Evaluation** | **8 wks** | **W13–W20 (Jan 25 – Mar 21)** | **Comparative Classification Results & Prototype Report** |
| `T5.1` | System Integration & Debugging | 3 wks | W13–W15 | Fully integrated and hardened prototype |
| `T5.2` | Field Testing & Performance Evaluation | 4 wks | W16–W19 | Paired multi-speed baseline comparison & benchmark metrics |
| `T5.3` | Municipal Road Survey for Web GIS | 3 wks | W18–W20 | Populated municipal defect map & heatmaps |
| **Phase 6** | **Reporting & Thesis Defense** | **6 wks** | **W18–W23 (Mar 1 – Apr 11)** | **Final Manuscript & Oral Defense** |
| `T6.1` | Thesis Manuscript Writing & Review | 4 wks | W18–W21 | Technical Completion (End of March) |
| `T6.2` | Oral Thesis Defense (Mid-April) | 2 wks | W22–W23 | Final Defense Milestone |

---

## Connected Nodes
- ← Project objectives: [project-charter.md](../00-overview/project-charter.md)
- ↔ Hardware BOM: [components-and-bom.md](../02-hardware/components-and-bom.md)
- ↔ Field testing protocol: [testing-and-metrics.md](testing-and-metrics.md)
