---
id: project-charter
title: Project Charter, Objectives & Scope
domain: 00-overview
canonical_source: "TrackSense — Chapters 1–3 (Classification-Focused Revision)"
paper_sections: ["Abstract", "1.1", "1.2", "1.3", "1.4", "1.5"]
tags: [overview, abstract, research-questions, objectives, scope, delimitations, naga-city]
depends_on: []
relates_to: [version-diff, road-taxonomy, dataset-and-collection, testing-and-metrics]
implemented_in: [README.md]
---

# Project Charter, Objectives & Scope

## TL;DR (Agent Summary)
- **Title:** *TrackSense: An ESP32-Based Road Surface Condition Detection and Mapping System Using Inertial Sensors and TinyML*
- **Authors:** John Ezekiel L. Gonzales, Matt Rayner P. Santiago, Manuel Gian A. Tipay — BS Computer Engineering, Ateneo de Naga University (November 2026).
- **Principal Contribution:** Controlled comparative evaluation of **fixed-time windowing (Model A)** vs. **distance-based spatial windowing (Model B)** using two matched INT8-quantized 1D-CNN models on an ESP32-S3 across **5–30 km/h** (5 speed bands) on the same raw dual-IMU + GNSS field recordings.
- **Secondary Demonstration:** Event-driven transmission of detected non-normal road conditions (with GNSS coordinates and speed) to Supabase PostGIS and visualization in a prototype map-based road condition survey report.

---

## 1. Background & Problem Statement (Sec 1.1–1.2)
- Road surface anomalies (potholes, cracks/joints, uneven pavement) accelerate vehicle wear and contribute to traffic crashes (WHO cites ~1.19M annual fatalities globally `[2]`).
- Conventional road surveys (e.g., DPWH ROCOND `[1]`, RBIA `[44]`) rely on manual visual inspection; automated vibration-based sensing can **supplement** (not replace) standardized pavement assessments.
- **Vibration vs. Vision:** Camera/vision methods `[3]` require heavy compute, degrade at night/bad weather, and raise privacy issues. IMU vibration sensing `[4]` is low-cost, energy-efficient, privacy-preserving, and lighting-independent.
- **Core Technical Gap:** Vehicle speed alters both amplitude and duration of vibration responses to the same road feature `[13], [40]`, breaking fixed thresholds. While multi-IMU deep learning `[28]`, 1D-CNNs `[36]`, and embedded monitoring `[25]` are proven feasible, **whether distance-based spatial windowing actually outperforms fixed-time segmentation under matched low-cost ESP32-S3 conditions remains an empirical question.**
- Accuracy alone hides minority-class errors; performance must be examined per class and per speed band.

---

## 2. Specific Research Questions (Sec 1.2)
1. **Hardware/Sensing:** How can a vehicle-mounted embedded sensing unit using two IMUs and a GNSS receiver be developed to collect inertial data, geographic coordinates, and vehicle speed?
2. **Windowing & TinyML:** How can fixed-time and distance-based windowing be implemented using the same labeled sensor recordings to train and deploy two matched quantized 1D-CNN models for four-class road surface classification on the ESP32-S3?
3. **Telemetry & Reporting:** How can the embedded device transmit the predicted non-normal road condition, encounter location, and vehicle speed to a database for presentation in a map-based road condition report?
4. **Comparative Evaluation:** How do the fixed-time baseline and distance-based models compare across the five operational speed bands in terms of confusion matrices, per-class precision, recall and F1-score, macro F1-score, overall accuracy, and embedded processing latency, and what is the localization error of the reporting prototype?

---

## 3. Specific Objectives (Sec 1.4)
1. Develop a vehicle-mounted embedded sensing unit collecting synchronized dual-IMU inertial data + GNSS position & velocity.
2. Implement fixed-time and distance-based windowing on the same raw dataset; train, quantize (INT8), and evaluate two matched 1D-CNN models on ESP32-S3 for 4 classes within 5–30 km/h.
3. Implement event-driven telemetry transmitting predicted non-normal conditions + GNSS location & speed to a cloud database.
4. Develop a prototype map-based road condition survey report visualizing recorded locations and predicted classes.
5. Compare both models on the same independent field encounters across 5 speed bands in Naga City (confusion matrices, per-class P/R/F1, macro-F1, accuracy) plus secondary latency and localization error.

---

## 4. Significance / Stakeholders (Sec 1.3)
- **Vehicle Owners:** Indirect future benefit from documented road conditions.
- **PUV Drivers:** Indirect future benefit from route surveys (**not** real-time driver assistance).
- **Local Authorities (LGUs):** Reference for low-cost automated road condition surveys; does **not** replace official assessments or compute maintenance-priority scores.
- **Future Researchers:** Foundation for IMU-based road monitoring, embedded DSP, and TinyML.

---

## 5. Scope & Delimitations (Sec 1.5)
1. **4 Classes Only:** Normal Road, Pothole, Speed Bump, Bad Road Surface.
2. **Location:** Primarily selected roads in Camarines Sur / Naga City.
3. **Test Vehicle:** Primarily a sedan — initial evaluations on a **2005 Mazda 3** (expandable if other vehicles become available).
4. **Speed Range:** **5–30 km/h**, subject to posted speed limits, traffic, and safe traversal.
5. **Sensor Placement:** Two IMUs on the **unsprung mass near the front wheel assemblies**; no other counts/placements tested; defects outside wheel paths may be missed.
6. **GNSS Dependency:** Position and velocity depend on NEO-M8N signal quality and time synchronization.
7. **Weather:** **Dry, clear weather only** (no weatherproofing; wet/flooded roads excluded).
8. **Categorical Only:** No defect dimensions/depth, structural condition, pavement severity, road grade/slope, or maintenance priority.
9. **Report Boundaries:** Demonstration survey report only — **excluded:** crowdsourcing, live vehicle tracking, driver warnings, hazard status management, and official LGU integration.

---

## Connected Nodes
- ↔ Diff from earlier draft: [version-diff.md](version-diff.md)
- → Class definitions: [road-taxonomy.md](../01-theory/road-taxonomy.md)
- → Experimental protocol: [testing-and-metrics.md](../05-evaluation-plan/testing-and-metrics.md)
- → Timeline & deliverables: [schedule-milestones.md](../05-evaluation-plan/schedule-milestones.md)
