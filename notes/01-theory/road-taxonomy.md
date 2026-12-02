---
id: road-taxonomy
title: Road Surface Taxonomy & Labeling Precedence
domain: 01-theory
canonical_source: "TrackSense — Chapters 1–3 (Classification-Focused Revision)"
paper_sections: ["2.1.1", "3.1.1 (Table 3.2)", "3.1.2"]
tags: [taxonomy, classes, pothole, speed-bump, bad-road, normal-road, astm-d6433, dpwh-rocond, precedence]
depends_on: [project-charter]
relates_to: [suspension-and-imu-physics, dataset-and-collection, cnn-architecture-training, survey-report-ui]
implemented_in: [datagathering/docs/dataset-plan.md]
---

# Road Surface Taxonomy & Labeling Precedence

## TL;DR (Agent Summary)
- **4 Operational Classes:** `Normal Road`, `Pothole`, `Speed Bump`, `Bad Road Surface`.
- **Standards Grounding:** ASTM D6433-20 (PCI Surveys) `[5]` and DPWH ROCOND `[1]` / RBIA `[44]`, adapted to **dynamic kinematic vibration signatures** rather than static visual dimensions.
- **Conflict Resolution Precedence:** `Pothole > Speed Bump > Bad Road Surface > Normal Road` (used strictly for single-label assignment when conditions overlap — **not** a severity ranking).

---

## 1. The Four Operational Surface Classes

| Class | Physical Morphology | Kinematic Vibration Signature | Telemetry / Map Output |
|---|---|---|---|
| **Normal Road** | Undamaged, planar asphalt or Portland cement concrete within acceptable IRI roughness `[1], [5]`. | Minimal dynamic excitation around static `1 g` gravity baseline (`0 g` after HPF). | Evaluated in classification; **not** transmitted as an event marker. |
| **Pothole** | Localized, bowl-shaped structural depression/cavity from moisture infiltration, binder fatigue, subgrade displacement `[1], [5]`. | **Sharp negative vertical acceleration impulse** (wheel drop) immediately followed by a **positive rebound impact shock** (trailing lip strike) `[13], [36]`. Often **unilateral** (left vs. right IMU asymmetry). | Transmitted & mapped as point observation. |
| **Speed Bump** | Engineered convex transverse asphalt/concrete/rubber mound for traffic calming. | **Gradual, smooth, symmetrical positive vertical displacement** + pronounced **forward chassis pitch rotation** `[13], [36]`. Typically **bilateral** (synchronized across both front wheels). | Transmitted & mapped as point observation. |
| **Bad Road Surface** | Consolidated continuous degradation: transverse/longitudinal cracks, concrete slab joints, asphalt rutting, alligator fatigue cracking, corrugated washboarding `[1], [5]`. | **Sustained, erratic, elevated vertical acceleration variance and RMS vibration energy** across consecutive evaluation windows `[26], [36]`. | Transmitted & mapped as points or grouped segments. |

### Why 4 Classes (Consolidation Rationale)
- Fine-grained distresses (hairline cracks, joints, patches, rutting, washboarding) are difficult to separate reliably using wheel-mounted vibration alone.
- Grounded in Raslan et al. `[36]` (same 4 classes) and Arce-Sáenz et al. `[28]` (5 classes with multi-IMU).

---

## 2. Label Precedence Rule (Sec 3.1.1)
When multiple surface conditions co-occur in the same evaluation window (e.g., a pothole inside a degraded pavement section):
$$\text{Precedence: } \text{Pothole} > \text{Speed Bump} > \text{Bad Road Surface} > \text{Normal Road}$$

- **Important Caveat:** This rule assigns a single categorical training label (`one-hot` vector $y \in \{0,1\}^4$) to overlapping conditions. It does **not** rank or quantify physical defect severity. Ambiguous encounters must be cross-checked against synchronized dashcam video.

---

## Connected Nodes
- ← Scope & objectives: [project-charter.md](../00-overview/project-charter.md)
- ↔ Vibration physics: [suspension-and-imu-physics.md](suspension-and-imu-physics.md)
- → Annotation & dataset quotas: [dataset-and-collection.md](../03-ml-tinyml/dataset-and-collection.md)
- → Softmax 4-class output: [cnn-architecture-training.md](../03-ml-tinyml/cnn-architecture-training.md)
- → Map visualization rules: [survey-report-ui.md](../04-telemetry-gis/survey-report-ui.md)
