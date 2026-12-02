---
id: survey-report-ui
title: Map-Based Road Condition Survey Report (Frontend UI)
domain: 04-telemetry-gis
canonical_source: "TrackSense — Chapters 1–3 (Classification-Focused Revision)"
paper_sections: ["1.5 (#9)", "3.1.5", "3.3 (Table 3.6)"]
tags: [frontend, leaflet, osm, vercel, survey-report, mapping, scope-boundaries]
depends_on: [telemetry-and-backend, road-taxonomy]
relates_to: [version-diff, components-and-bom]
implemented_in: []
---

# Map-Based Road Condition Survey Report (Frontend UI)

## TL;DR (Agent Summary)
- **Role:** **Secondary demonstration** showing how embedded classification outputs could support municipal road condition surveys.
- **Tech Stack (PHP 0):** **Leaflet.js** (MIT) + **OpenStreetMap / CARTO** public basemap tiles + hosted on **Vercel** Hobby Tier, reading stored GNSS-referenced records from **Supabase PostGIS**.
- **Required Features:**
  - Interactive road map with distinct color/symbol markers for **Pothole**, **Speed Bump**, and **Bad Road Surface** + clear map legend.
  - Simple record table displaying coordinates, detected class, encounter speed, and timestamp, with optional filters by survey run or condition class.
  - Potholes & Speed Bumps shown as point observations; consecutive Bad Road Surface observations shown as points or grouped segments where supported.
- **Critical Interpretation Rule:** `Normal Road` produces no marker — **unsurveyed roads and roads without markers MUST NOT be interpreted as confirmed normal roads.**

---

## 1. Verification Criterion (Sec 3.1.5)
- Checked functionally: **do valid stored event records from Supabase PostGIS render at their exact stored coordinates with the correct predicted class?**

---

## 2. Explicitly Out of Scope (Do NOT Build Unless Requested)
Per Sec 1.5 (#9) and Sec 3.1.5 of the canonical revision, the following features from the superseded draft are **excluded**:
- Live/real-time vehicle position tracking (green moving vehicle marker)
- Geofenced driver proximity warning banners / driver assistance
- Defect severity scoring, peak vertical shock ($g$) inspection cards, or 64-sample waveform viewers
- Road grade / pitch slope estimation or DPWH steep-descent warnings
- Public crowdsourcing / citizen submissions
- Hazard status management workflows (e.g., open/repaired tickets)
- Official integration with LGU/DPWH maintenance systems

---

## Connected Nodes
- ← Backend & payload schema: [telemetry-and-backend.md](telemetry-and-backend.md)
- ← Removed Web GIS features: [version-diff.md](../00-overview/version-diff.md)
- ← Free-tier hosting costs: [components-and-bom.md](../02-hardware/components-and-bom.md)
