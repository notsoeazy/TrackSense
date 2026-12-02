---
id: cnn-architecture-training
title: 1D-CNN Architecture, Loss & Training Protocol
domain: 03-ml-tinyml
canonical_source: "TrackSense — Chapters 1–3 (Classification-Focused Revision)"
paper_sections: ["2.1.9", "3.1.2 (Parts 1–4, Table 3.2)"]
tags: [1d-cnn, keras, tensorflow, architecture, adam, cross-entropy, class-weights, callbacks, rtx-3050]
depends_on: [signal-processing-windowing, dataset-and-collection]
relates_to: [quantization-and-edge, testing-and-metrics, related-studies]
implemented_in: []
---

# 1D-CNN Architecture, Loss & Training Protocol

## TL;DR (Agent Summary)
- **Matched Experimental Design:** **Model A (fixed-time)** and **Model B (distance-based)** use the **exact same 1D-CNN layer topology, input shape (`64 × 13`), output classes (`4`), loss, optimizer, initialization seeds, and validation/tuning budget**, with separate learned weights.
- **Model Size:** **`73,348` trainable parameters** (`~293.4 KB` FP32 → `~73.3 KB` INT8).
- **Training Stack:** Python + TensorFlow/Keras on a laptop with **NVIDIA GeForce RTX 3050 Laptop GPU (6 GB VRAM)**.
- **Optimization:** Class-weighted Categorical Cross-Entropy, **Adam** ($\alpha = 0.001, \beta_1 = 0.9, \beta_2 = 0.999, \epsilon = 10^{-7}$), batch size `32`, max `50` epochs, EarlyStopping (`patience=8`, restore best) + ReduceLROnPlateau (`factor=0.5`, `patience=4`, `min_lr=1e-5`).

---

## 1. 1D-CNN Layer Topology & Parameter Table (Sec 3.1.2, Table 3.2)

| Layer | Type | Config | Output Shape | Activation | Trainable Params |
|---:|---|---|---|---|---:|
| 0 | `Input` | 64 steps × 13 channels | `(None, 64, 13)` | – | 0 |
| 1 | `Conv1D` | `32` filters, $k_w = 3$, stride `1`, `same` pad | `(None, 64, 32)` | ReLU | 1,280 |
| 2 | `MaxPooling1D` | `pool_size = 2` | `(None, 32, 32)` | – | 0 |
| 3 | `Conv1D` | `64` filters, $k_w = 3$, stride `1`, `same` pad | `(None, 32, 64)` | ReLU | 6,208 |
| 4 | `MaxPooling1D` | `pool_size = 2` | `(None, 16, 64)` | – | 0 |
| 5 | `Dropout` | `rate = 0.25` | `(None, 16, 64)` | – | 0 |
| 6 | `Flatten` | – | `(None, 1024)` | – | 0 |
| 7 | `Dense` | `64` units | `(None, 64)` | ReLU | 65,600 |
| 8 | `Dropout` | `rate = 0.25` | `(None, 64)` | – | 0 |
| 9 | `Dense` (Output) | `4` units | `(None, 4)` | Softmax | 260 |
| **Total** | | | | | **73,348** |

- **Memory Footprint:**
  - `float32`: `73,348 × 4 B ≈ 293.4 KB`
  - `int8`: `73,348 × 1 B ≈ 73.3 KB` (fits comfortably inside ESP32-S3 NOR Flash & 512 KB SRAM budget).
- **Note on Translation Invariance (Sec 2.1.8):** Because layer 6 uses `Flatten → Dense(64)` rather than Global Average Pooling, the classifier is **not strictly translation-invariant**; training must include varied defect positions within windows, and evaluation uses independent encounters.

---

## 2. Loss Function, Class Weighting & Optimizer (Sec 3.1.2 Part 3)

- **Loss:** Categorical Cross-Entropy across $M = 4$ classes (one-hot $y \in \{0,1\}^4$) with mini-batch $B = 32$. *(Note: Paper Eq. 3.6/3.7 text has a leftover `M=5` typo — canonical taxonomy is 4 classes; see [paper-vs-implementation.md](../02-hardware/paper-vs-implementation.md).)*
- **Inverse Class Frequency Weighting `[31]`:**
  $$w_m = \frac{N_{\text{total}}}{M \cdot N_m}$$
  Computed strictly from each model's training partition using the same rule.
- **Optimizer:** Adam `[30]` with $\alpha = 0.001$, $\beta_1 = 0.9$, $\beta_2 = 0.999$, $\epsilon = 10^{-7}$.
- **Training Schedule & Callbacks:**
  - Max epochs: `50`
  - `EarlyStopping`: monitors `val_loss`, `patience = 8`, restores best weights.
  - `ReduceLROnPlateau`: monitors `val_loss`, `factor = 0.5`, `patience = 4`, `min_lr = 1e-5`.

---

## 3. Offline Validation & Selection Rules (Sec 3.1.2 Part 4)
- **Metrics:** Multi-class confusion matrix, per-class Precision, Recall, F1-score, and **Macro-averaged F1-score** `[33]`.
- **Provisional Development Targets (not guaranteed outcomes):**
  - Overall Macro F1-score `≥ 0.90`
  - Per-class F1-score `≥ 0.88`
- **Model Locking Rule:** All hyperparameters, confidence thresholds, and the selection of which model (Model A vs. Model B) is used for live survey reporting must be finalized using **development/validation data only** and **locked before independent field testing**.

---

## Connected Nodes
- ← Input tensor & windowing: [signal-processing-windowing.md](../01-theory/signal-processing-windowing.md)
- ← Grouped splits & augmentation: [dataset-and-collection.md](dataset-and-collection.md)
- → INT8 quantization & ESP32-S3 runtime: [quantization-and-edge.md](quantization-and-edge.md)
- → Field testing & paired comparison: [testing-and-metrics.md](../05-evaluation-plan/testing-and-metrics.md)
