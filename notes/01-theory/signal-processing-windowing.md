---
id: signal-processing-windowing
title: Digital Signal Conditioning & Comparative Windowing (Model A vs. Model B)
domain: 01-theory
canonical_source: "TrackSense — Chapters 1–3 (Classification-Focused Revision)"
paper_sections: ["2.1.5", "2.1.6", "2.1.8", "2.1.9", "3.1.1 (Parts 4–5)"]
tags: [dsp, hpf, lpf, bandpass, doppler-speed, windowing, model-a, model-b, spatial-windowing, fixed-time, tensor-64x13, anti-aliasing]
depends_on: [suspension-and-imu-physics]
relates_to: [dataset-and-collection, cnn-architecture-training, quantization-and-edge, testing-and-metrics]
implemented_in: [datagathering/docs/dataset-plan.md]
---

# Digital Signal Conditioning & Comparative Windowing (Model A vs. Model B)

## TL;DR (Agent Summary)
- **Spectral Regimes:** `0–0.5 Hz` (gravity/grade/braking), **`0.5–15 Hz` (pavement anomalies & suspension resonance — passband)**, `>15 Hz` (engine/powertrain/chassis noise) `[11]`.
- **Causal Bandpass at 375 Hz:** 1st-order HPF ($f_c = 0.5\text{ Hz}$) cascaded with 1st-order LPF ($f_c = 15.0\text{ Hz}$). Must be identical in training and embedded inference; causal phase delay and cutoffs must be validated on recorded data.
- **Velocity Feature:** GNSS carrier Doppler ground speed (`±0.05 m/s` / `0.18 km/h` accuracy `[12]`), min-max scaled to `[0, 1]` using training-only parameters, with `5–30 km/h` operating gate.
- **Core Experiment — Two Matched `64 × 13` Pipelines (from identical raw logs):**
  - **Model A (Fixed-Time Baseline):** `0.64 s` window, `0.32 s` stride (50% overlap), anti-aliased & resampled to 64 pts (~100 Hz). Matches 3.2 m at 18 km/h (5 m/s).
  - **Model B (Distance-Based Spatial):** Integrate GNSS speed → `3.2 m` window, `1.6 m` stride (50% overlap), `0.05 m` step (64 pts, positions `0` to `3.15 m`), speed-dependent anti-aliasing below spatial Nyquist $v / (2 \times 0.05\text{ m})$.

---

## 1. Two-Stage Causal Digital Filter (Sec 2.1.5, 3.1.1 Part 4)
Applied per sample at raw polling rate $f_s = 375\text{ Hz}$ ($\Delta t \approx 2.667\text{ ms}$) `[11], [13], [29]`:

### Stage 1: First-Order High-Pass Filter ($f_c = 0.5\text{ Hz}$)
Removes static $1\,g$ gravity and slow slope tilt (centers resting acceleration at $0.0\,g$):
$$y_{\text{HPF}}[k] = \alpha \cdot \left(y_{\text{HPF}}[k-1] + x_{\text{raw}}[k] - x_{\text{raw}}[k-1]\right) \quad \text{(Eq. 3.1)}$$
$$\alpha = \frac{1}{1 + 2\pi f_c \Delta t} \quad \text{(Eq. 3.2)}$$

### Stage 2: First-Order Low-Pass Filter ($f_c = 15.0\text{ Hz}$)
Attenuates engine firing harmonics (`20–50 Hz`) and chassis noise:
$$y_{\text{LPF}}[k] = \beta \cdot y_{\text{HPF}}[k] + (1 - \beta) \cdot y_{\text{LPF}}[k-1] \quad \text{(Eq. 3.3)}$$
$$\beta = \frac{2\pi f_c \Delta t}{1 + 2\pi f_c \Delta t} \quad \text{(Eq. 3.4)}$$

---

## 2. Velocity Acquisition & Speed Normalization (Sec 2.1.6)
- **Source:** u-blox NEO-M8N Doppler frequency shift from `$GPRMC` (`0.05 m/s` accuracy), avoiding noisy positional differentiation `[12], [22]`.
- **Scaling:** Linear min-max normalization into `[0, 1]` fit **strictly on training data** so speed does not numerically dominate zero-centered IMU channels `[14]`.
- **Operating Gate:** `5–30 km/h` (`1.39–8.33 m/s`). Below `5 km/h` gates out stationary engine idling, door slams, and traffic stops; above `30 km/h` is outside scope.

---

## 3. Distance Integration & Spatial Grid Math (Sec 2.1.8)
Cumulative longitudinal travel distance $s(t)$:
$$s(t) = \int_0^t v(\tau)\, d\tau \quad \text{(Eq. 2.6)}$$
Discrete trapezoidal integration at $\Delta t = 1/375\text{ s} \approx 2.667\text{ ms}$:
$$s[k] = s[k-1] + \frac{v[k] + v[k-1]}{2} \cdot \Delta t \quad \text{(Eq. 2.7)}$$
Uniform discrete spatial grid:
$$s_n = s_0 + n \cdot \Delta s, \quad n = 0, 1, \dots, 63 \quad \text{(Eq. 2.8)}$$
- Window length $L = 3.2\text{ m}$, spatial step $\Delta s = 0.05\text{ m}$ ($5\text{ cm}$), sample count $N = L / \Delta s = 64$ (positions `0.00 m` to `3.15 m` within half-open `[0, 3.2)` m).
- **Oversampling Guarantee:** At $f_s = 375\text{ Hz}$, raw spacing $\Delta d = v / f_s$ is `0.37 cm` at `5 km/h` and `2.22 cm` at `30 km/h` — strictly smaller than $\Delta s = 5.0\text{ cm}$ across the entire speed envelope (no interpolation gaps).
- **Rolling Window:** 50% spatial overlap ($\Delta s_{\text{stride}} = 1.6\text{ m}$):
$$\mathbf{W}_m = \{\mathbf{x}(s) \mid s \in [m \cdot \Delta s_{\text{stride}},\; m \cdot \Delta s_{\text{stride}} + L]\} \quad \text{(Eq. 2.9)}$$

---

## 4. Matched Comparison: Model A vs. Model B (Sec 3.1.1 Part 5)

| Parameter | Model A (Fixed-Time Baseline) | Model B (Distance-Based Spatial) |
|---|---|---|
| **Domain** | Uniform time | Uniform travel distance (ISO 8608 spirit `[41]`) |
| **Window Size** | `0.64 s` (~240 raw samples @ 375 Hz) | `3.2 m` (`0.05 m` step, positions `0..3.15 m`) |
| **Stride (50% Overlap)** | `0.32 s` (`320 ms` fixed deadline) | `1.6 m` (`192 ms` deadline @ 30 km/h; `1.15 s` @ 5 km/h) |
| **Equivalence Point** | Matches `3.2 m` at `18 km/h` (`5 m/s`: `3.2 / 5 = 0.64 s`) | Same |
| **Anti-Alias Filtering** | Anti-alias filter before uniform resample to `64` pts (~100 Hz) | Speed-dependent anti-alias filter below spatial Nyquist $f_N = v / (2 \cdot 0.05\text{ m}) = 10v\text{ Hz}$ |
| **Output Tensor Shape** | `64 × 13` ($\mathbb{R}^{64 \times 13}$) | `64 × 13` ($\mathbb{R}^{64 \times 13}$) |
| **Partitioning Rule** | Disjoint route/location groups assigned **before** windowing | Identical raw-data split & eligibility rules |

> **Baseline Tuning Note:** `0.64 s` is the initial baseline duration; alternative temporal durations may be assessed on validation data under a predeclared tuning budget and locked before independent testing.

---

## 5. Unified `64 × 13` Input Tensor Schema
Every row $i \in \{1, \dots, 64\}$ has identical channel ordering for both models:
$$\mathbf{x}[i] = \big[\underbrace{a_{x,L},\; a_{y,L},\; a_{z,L},\; \omega_{x,L},\; \omega_{y,L},\; \omega_{z,L}}_{\text{Front-Left IMU (6)}},\; \underbrace{a_{x,R},\; a_{y,R},\; a_{z,R},\; \omega_{x,R},\; \omega_{y,R},\; \omega_{z,R}}_{\text{Front-Right IMU (6)}},\; \underbrace{\hat{v}}_{\text{Norm. Speed (1)}}\big]$$

---

## Connected Nodes
- ← IMU & suspension physics: [suspension-and-imu-physics.md](suspension-and-imu-physics.md)
- ↔ Dataset & grouped splitting: [dataset-and-collection.md](../03-ml-tinyml/dataset-and-collection.md)
- → 1D-CNN architecture: [cnn-architecture-training.md](../03-ml-tinyml/cnn-architecture-training.md)
- → Embedded deadlines & Core 1 execution: [quantization-and-edge.md](../03-ml-tinyml/quantization-and-edge.md)
- → Paired field evaluation: [testing-and-metrics.md](../05-evaluation-plan/testing-and-metrics.md)
