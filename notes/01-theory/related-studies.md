---
id: related-studies
title: Related Literature Benchmarks & Key References
domain: 01-theory
canonical_source: "TrackSense — Chapters 1–3 (Classification-Focused Revision)"
paper_sections: ["2.3", "Table 2.2", "References [1]–[45]"]
tags: [rrl, benchmarks, daud, carlos, arce-saenz, raslan, melo, citations]
depends_on: [project-charter]
relates_to: [road-taxonomy, suspension-and-imu-physics, cnn-architecture-training, quantization-and-edge, testing-and-metrics]
implemented_in: []
---

# Related Literature Benchmarks & Key References

## TL;DR (Agent Summary)
- TrackSense synthesizes 5 core benchmark studies (Sec 2.3.1–2.3.5, Table 2.2):
  1. **Daud et al. (2023) `[25]`** — ESP32 + rear-axle unsprung IMU (`365 Hz`) + XGBoost IRI regression.
  2. **Carlos et al. (2018) `[13]`** — Pothole Lab benchmark proving fixed thresholds fail under variable speeds; SVM/RF F1 `0.85–0.92`.
  3. **Arce-Sáenz et al. (2025/2026) `[26], [28]`** — Multi-IMU (`86 Hz`, front shock joints + chassis), 1D-CNN+LSTM on dSPACE MicroAutoBox III (`4.05 ms`, weighted F1 `0.8751`, 5 classes).
  4. **Raslan et al. (2024) `[36]`** — 4-class taxonomy (`Normal, Pothole, Speed Bump, Bad Road`), RPi 4 (`1000 Hz`), proved **1D-CNN (`1.78M` FLOPs, `34.7k` params, `90.7–93.4%` acc)** beats 2D-CNN (`17.88M` FLOPs) and LSTM (`72.7k` params) in efficiency; class-specific rolling oversampling fixed 0%-recall collapse.
  5. **Melo et al. (2025) `[19]`** — 4 wheel-hub unsprung IMUs + XGBoost on FPGA (`88.1%` acc, `0.75 ms` latency) for lateral impact isolation.

---

## 1. Comparative Benchmark Matrix (Table 2.2)

| Study | Platform | Sensor Placement & Mass | ML / AI Architecture | Scope / Output | Key Takeaway for TrackSense |
|---|---|---|---|---|---|
| **Daud et al. (2023) `[25]`** | ESP32 (LilyGO T-SIM7000G) | Unsprung (Rear Axle, MPU-6050, 365 Hz) | XGBoost, LightGBM, RF | Continuous IRI regression (`0.1 mi` spatial) | Proves ESP32 deterministic high-rate axle polling; `96.76%` highway vs `63.15%` urban arterial. |
| **Carlos et al. (2018) `[13]`** | Offline (MATLAB / Python) | Sprung (Cabin / Floorboard) | Heuristics (G-ZERO, Z-THRESH, Z-DIFF, STDEV-Z) vs SVM/RF | Multi-class anomalies (Potholes, Speed Bumps) | Speed compresses/expands shock waveforms; fixed thresholds fail across speeds; ML F1 `0.85–0.92`. |
| **Arce-Sáenz et al. (2025/2026) `[26], [28]`** | Industrial PC (dSPACE MicroAutoBox III, ROS 2, ONNX) | Unsprung (L/R front shock joints) + Sprung (chassis), 3× IMU @ 86 Hz | Multi-head 1D-CNN + LSTM | 5 classes (Even, Uneven, Patch, Pothole, Bump), `5–25 km/h` | Validates dual front shock-joint IMUs; `13,285` instances; `4.05 ms` latency; weighted F1 `0.8751`. |
| **Raslan et al. (2024) `[36]`** | Raspberry Pi 4 | Sprung (Dashboard, MPU-9250, 1000 Hz) | 1D-CNN vs 2D-CNN vs LSTM (Raw, FFT, DWT, CWT) | **4 classes (Normal, Pothole, Speed Bump, Bad Road)** | 1D-CNN: `10×` fewer FLOPs than 2D-CNN, `<0.5×` LSTM params, `90.7–93.4%` (`94.78%` PVS); rolling oversampling solves 86% vs 0.7% imbalance. |
| **Melo et al. (2025) `[19]`** | FPGA (Conifer HLS) | Unsprung (Near 4 wheel hubs) | XGBoost (TinyML on FPGA) | 3 irregularities (Pothole, Bump, Manhole) | Unsprung wheel placement isolates L/R unilateral impacts; `88.1%` acc, `0.75 ms` latency. |
| **TrackSense (Proposed)** | **ESP32-S3 (TFLite Micro INT8)** | **Unsprung (Front L/R wheel assemblies)** | **Matched INT8 1D-CNNs (Model A fixed-time vs Model B spatial)** | **4 classes (Normal, Pothole, Speed Bump, Bad Road Surface), `5–30 km/h`** | **Tests whether spatial windowing beats fixed-time under matched low-cost TinyML.** |

---

## 2. Reference Index by Topic (`[1]`–`[45]`)

| Topic | Citation Numbers & Sources |
|---|---|
| **Pavement Standards & Safety** | `[1]` DPWH ROCOND 2009; `[2]` WHO Road Safety 2023; `[5]` ASTM D6433-20; `[42]` DPWH DGCS Vol. 4 2015; `[43]` DPWH Safety Design Standards 2012; `[44]` DPWH DO 120 s.2019 (RBIA) |
| **Vision vs. Vibration ITS** | `[3]` Arya et al. 2021 (vision); `[4]` Loprencipe & Zoccali 2017 (accelerometers) |
| **Vehicle Dynamics & Signal DSP** | `[6]` Gillespie 1992 (Quarter-Car); `[7]` Li et al. 2018 (unsprung roughness); `[8]` SAE J670 2022; `[9]` Mahony et al. 2008; `[10]` AASHTO 2018; `[11]` Harikrishnan & Gopi 2017; `[40]` Alessandroni et al. 2017 (SmartRoadSense speed effect); `[41]` ISO 8608:2016 |
| **GNSS & Geodesy** | `[12]` Hofmann-Wellenhof et al. 2001 (Doppler speed); `[24]` NMEA 0183 v4.11; `[35]` Sinnott 1984 (Haversine) |
| **Deep Learning, TinyML & Eval** | `[14]` Kiranyaz et al. 2021 (1D-CNN survey); `[15]` Jacob et al. 2018 (INT8 quantization); `[16]` Zaidi et al. 2022 (TinyML); `[17]` Warden & Situnayake 2019 (TinyML); `[29]` Aguilar-González 2025; `[30]` Kingma & Ba 2015 (Adam); `[31]` King & Zeng 2001 (rare events weighting); `[32]` Kohavi 1995 (CV); `[33]` Sokolova & Lapalme 2009 (metrics); `[45]` Dehghani et al. 2019 (overlapping window leakage) |
| **Spatial Clustering & IoT** | `[18]` Ester et al. 1996 (DBSCAN); `[27]` Eriksson et al. 2008 (Pothole Patrol); `[34]` ISO/IEC 20922:2016 (MQTT v3.1.1) |
| **Hardware Datasheets** | `[20]` NXP PCA9615 Rev.2; `[21]` TDK InvenSense ICM-20649 DS-000192; `[22]` u-blox NEO-M8N UBX-15031086; `[23]` Espressif ESP32-S3-WROOM-1 v1.7 |
| **Philippine Speed Regulations** | `[37]` RA 4136 (Land Transportation & Traffic Code); `[38]` DOTr-DPWH-DILG JMC 2018-001; `[39]` Naga City Ordinance No. 2019-099 |

---

## Connected Nodes
- ← Project positioning: [project-charter.md](../00-overview/project-charter.md)
- ↔ 1D-CNN design justification: [cnn-architecture-training.md](../03-ml-tinyml/cnn-architecture-training.md)
- ↔ Quantization & TinyML: [quantization-and-edge.md](../03-ml-tinyml/quantization-and-edge.md)
- ↔ Evaluation comparison context: [testing-and-metrics.md](../05-evaluation-plan/testing-and-metrics.md)
