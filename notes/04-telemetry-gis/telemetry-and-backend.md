---
id: telemetry-and-backend
title: Event-Driven Telemetry, MQTT, PostGIS & Spatial Consolidation
domain: 04-telemetry-gis
canonical_source: "TrackSense — Chapters 1–3 (Classification-Focused Revision)"
paper_sections: ["2.1.12", "3.1.4 (Parts 1–5)"]
tags: [telemetry, mqtt, qos1, hivemq, supabase, postgis, json-payload, dbscan, haversine, idempotency]
depends_on: [quantization-and-edge, road-taxonomy]
relates_to: [survey-report-ui, version-diff, testing-and-metrics]
implemented_in: []
---

# Event-Driven Telemetry, MQTT, PostGIS & Spatial Consolidation

## TL;DR (Agent Summary)
- **Trigger Logic (both must hold):**
  1. Predicted class $\in \{\text{Pothole}, \text{Speed Bump}, \text{Bad Road Surface}\}$ (`Normal Road` is **not** transmitted) AND max Softmax confidence $\ge 0.75$ (provisional threshold; locked on validation data).
  2. Associated GNSS speed $\in [5, 30]\text{ km/h}$.
  - *Evaluation safeguard:* All 4 classes and low-confidence predictions are still logged locally during evaluation so telemetry gating never hides errors.
- **Transport:** ESP32-S3 Wi-Fi → 4G LTE USB Wi-Fi modem → **HiveMQ Cloud MQTT Broker** using **QoS 1** `[34]` with local retry buffering and **`event_id`** for idempotent DB insertion.
- **Storage:** Cloud subscriber → **Supabase PostgreSQL / PostGIS** spatial points + spatial index. Raw IMU recordings are stored separately (never streamed in routine telemetry).
- **Consolidation:** Individual event records are preserved; optional class-aware **DBSCAN** (`ε = 5 m`, `MinPts = 1`, Haversine distance) is a visualization aid only — not a classifier or confirmation of physical defect identity.

---

## 1. JSON Telemetry Payload Schema (Sec 3.1.4 Part 2, Fig 3.3)

```json
{
  "event_id": "survey01-0001",
  "device_id": "EDGE-ESP32-01",
  "timestamp": "2026-11-01T08:00:00Z",
  "latitude": 13.62,
  "longitude": 123.18,
  "speed_kmh": 18.5,
  "condition_class": "Pothole",
  "confidence": 0.91
}
```

| Field | Type | Specification |
|---|---|---|
| `event_id` | string | Unique encounter record ID for **idempotent insertion** under MQTT QoS 1 duplicate retries. |
| `device_id` | string | Alphanumeric edge hardware ID (e.g., `EDGE-ESP32-01`). |
| `timestamp` | ISO 8601 UTC | Encounter time derived from onboard GNSS + synchronized device sampling clock (not server arrival time). |
| `latitude`, `longitude` | float | Onboard NEO-M8N coordinates associated with (or interpolated for) the classified window. Invalid fixes are flagged, never shown as valid map points. |
| `speed_kmh` | float | GNSS Doppler ground speed (km/h) associated with the encounter. |
| `condition_class` | string | `Pothole`, `Speed Bump`, or `Bad Road Surface`. |
| `confidence` | float | Model Softmax probability for diagnostics/evaluation (**not** a severity score). |

> **Version Guardrail:** `peak_acceleration_g`, `pitch_angle`, and `waveform_z` were **removed** in the canonical revision. See [version-diff.md](../00-overview/version-diff.md).

---

## 2. Geodesic Distance & Optional Spatial Consolidation (Sec 2.1.12, 3.1.4 Part 5)
- **Haversine Formula (Eq. 2.14)** `[35]` (used for both spatial neighborhood queries and localization error evaluation):
$$d = 2R \arcsin\!\left(\sqrt{\sin^2\!\left(\frac{\Delta\varphi}{2}\right) + \cos(\varphi_1)\cos(\varphi_2)\sin^2\!\left(\frac{\Delta\lambda}{2}\right)}\right)$$
where $R = 6371\text{ km}$, $\Delta\varphi = \varphi_2 - \varphi_1$, $\Delta\lambda = \lambda_2 - \lambda_1$ (radians).
- **DBSCAN Consolidation `[18], [27]`:**
  - Neighborhood radius $\varepsilon = 5\text{ m}$ (initial setting), $MinPts = 1$ (maps hazards on first pass, refines centroid on subsequent passes).
  - **Pass-aware & class-aware:** Sequential detections on the same pass remain distinct; cross-pass detections within 5 m of the same class may be grouped for cleaner map visualization.
  - Original raw event coordinates and speeds are **always preserved** in PostGIS.

---

## Connected Nodes
- ← Edge inference & Core 0 uplink: [quantization-and-edge.md](../03-ml-tinyml/quantization-and-edge.md)
- → Frontend map report: [survey-report-ui.md](survey-report-ui.md)
- ↔ Removed payload fields: [version-diff.md](../00-overview/version-diff.md)
- → Localization error evaluation: [testing-and-metrics.md](../05-evaluation-plan/testing-and-metrics.md)
