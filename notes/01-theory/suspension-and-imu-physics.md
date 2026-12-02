---
id: suspension-and-imu-physics
title: Vehicle Suspension Dynamics & 6-DOF IMU Physics
domain: 01-theory
canonical_source: "TrackSense — Chapters 1–3 (Classification-Focused Revision)"
paper_sections: ["2.1.2", "2.1.3", "2.1.4", "3.2.1"]
tags: [quarter-car, unsprung-mass, sprung-mass, 6-dof, sae-j670, gravity, orientation, bilateral-sensing]
depends_on: [road-taxonomy]
relates_to: [signal-processing-windowing, wiring-power-calibration, related-studies]
implemented_in: [datagathering/docs/calibration.md]
---

# Vehicle Suspension Dynamics & 6-DOF IMU Physics

## TL;DR (Agent Summary)
- **Why Unsprung Mass:** The vehicle suspension acts as a mechanical 2nd-order low-pass filter that damps, phase-delays, and attenuates high-frequency pavement shocks before they reach the cabin (`sprung mass`) `[6], [7]`. Mounting IMUs on the **unsprung mass** (front-left and front-right wheel assemblies / shock joints) captures unattenuated impact transients.
- **Why Dual Front IMUs:** Enables **bilateral differential observability** — distinguishing unilateral single-wheel strikes (potholes, edge cracks) from bilateral full-axle excitations (speed bumps, transverse joints).
- **Coordinate System:** SAE J670 body-frame convention (`X` forward, `Y` left, `Z` upward) `[8]`. Each IMU provides 6-DOF: $\mathbf{a}(t) = [a_x, a_y, a_z]$ and $\boldsymbol{\omega}(t) = [\omega_x, \omega_y, \omega_z]$.
- **Gravity & Orientation:** Stationary leveled $Z \approx +1\,g$. Quasi-static gravity/tilt is attenuated by the 0.5 Hz HPF; TrackSense does **not** estimate road grade or output pitch angles.

---

## 1. 2-DOF Quarter-Car Suspension Model (Sec 2.1.2)
- Partitions the vehicle into:
  - **Sprung Mass:** Chassis, body, passenger cabin. Governs the low-frequency **chassis body-bounce mode**.
  - **Unsprung Mass:** Wheel, tire, axle, brake assembly. Governs the higher-frequency **wheel-hop mode**.
- Coupled via suspension spring compliance and shock absorber viscous damping, with the pneumatic tire acting as an elastic contact interface `[6], [8]`.
- **Signal Processing Consequence:** Dashboard/cabin sensors (sprung mass) receive heavily attenuated, phase-delayed signals. Direct unsprung-mass mounting follows Daud et al. `[25]` (rear axle), Li et al. `[7]`, Melo et al. `[19]` (wheel hubs), and Arce-Sáenz et al. `[26], [28]` (front shock joints).

---

## 2. Six Degrees of Freedom — SAE J670 Convention (Sec 2.1.3)
Each rigidly mounted ICM-20649 is aligned to the vehicle body frame `[8]`:

| Axis | Direction | Translational Accel | Rotational Rate (Gyro) | Physical Meaning |
|---|---|---|---|---|
| **$X$ (Longitudinal)** | Forward along travel | $a_x$ (g) | $\omega_x$ (Roll, °/s) | Braking/acceleration; lateral sway / unilateral wheel drop |
| **$Y$ (Lateral)** | Left of centerline | $a_y$ (g) | $\omega_y$ (Pitch, °/s) | Cornering/swerving; forward/back pitch over speed bumps & braking |
| **$Z$ (Vertical)** | Orthogonal upward | $a_z$ (g) | $\omega_z$ (Yaw, °/s) | Normal reaction & suspension shocks; heading changes / turns |

- Combining 3-axis acceleration + 3-axis angular velocity across **both** front wheels supplies complementary motion cues to separate road excitations from vehicle maneuvers `[28]`. Measurements represent local sensor motion, not full vehicle pose or road geometry.

---

## 3. Sensor Orientation & Gravitational Effects (Sec 2.1.4)
- Sensor tilt, road inclination, braking, cornering, and suspension travel project Earth's gravity vector onto accelerometer axes even on normal roads.
- **Mitigation:**
  1. Rigid mechanical mounting aligned with vehicle body axes (`X`/`Y`/`Z`) + stationary bench/in-vehicle calibration before runs.
  2. Causal `0.5 Hz` high-pass filter attenuates quasi-static gravity and slow grade drift while preserving dynamic vibration (`0.5–15 Hz`).
- **Scope Note:** Unlike the superseded draft, the canonical revision **does not** run a complementary filter for pitch/slope estimation or report road grade.

---

## Connected Nodes
- ← Road defect signatures: [road-taxonomy.md](road-taxonomy.md)
- → Filtering & windowing math: [signal-processing-windowing.md](signal-processing-windowing.md)
- → Physical mounting & calibration: [wiring-power-calibration.md](../02-hardware/wiring-power-calibration.md)
- ↔ Literature motivation: [related-studies.md](related-studies.md)
