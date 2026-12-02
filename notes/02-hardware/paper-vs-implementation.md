---
id: paper-vs-implementation
title: Paper vs. Implementation Conflicts & Manuscript Errata
domain: 02-hardware
canonical_source: "Cross-check of Revised Paper (11IdUI4...) vs. TrackSense Repo (datagathering/)"
paper_sections: ["2.2.8", "3.1.1", "3.1.2", "3.2.2", "3.2.3"]
tags: [conflicts, errata, typos, firmware-truth, audit, hardware-deltas]
depends_on: [wiring-power-calibration, version-diff]
relates_to: [components-and-bom, dataset-and-collection, cnn-architecture-training]
implemented_in: [datagathering/docs/paper-review.md, README.md]
---

# Paper vs. Implementation Conflicts & Manuscript Errata

## TL;DR (Agent Summary)
- **Rule for Code/Firmware:** Whenever the paper and the tested `datagathering/` repo conflict, **follow the repo implementation** (confirmed by user bench testing) and flag the paper section for revision.
- **Rule for Thesis Editing:** Use the **Manuscript Errata** table below to fix internal contradictions and leftover typos in the Google Doc before final defense submission.

---

## 1. Confirmed Paper vs. Repo Implementation Deltas

*(Consolidated from [`datagathering/docs/paper-review.md`](../../datagathering/docs/paper-review.md) and direct audit of the revised manuscript.)*

| Issue / Conflict | What the Revised Paper Says | Confirmed Repo / Bench Decision |
|---|---|---|
| **I²C Bus Topology** | Sec 3.1.1 & 3.2.2 prose describe **one shared extended I²C bus** (2 EndPoints + front junction splitter); Table 3.4, BOM (4× PCA9615), and Table 3.6 list **4 EndPoints / 2 buses**. | **Two independent QwiicBus links (4 EndPoints total):** `I2C0 GPIO8/9` (Left) and `I2C1 GPIO10/11` (Right). No front splitter needed. |
| **GNSS UART Pins** | Table 3.4 lists `UART1 TX GPIO15 / RX GPIO16`. | **Use `UART2 RX GPIO18 / TX GPIO17`** (user's working hardware configuration). |
| **GNSS Update Rate** | Table 2.1, Table 3.4, Sec 2.2.4 say **`5 Hz`**; Sec 2.2.8 says `5–10 Hz`; Sec 3.1.1 & 3.2.5 say **`10 Hz`**. | **Target `5 Hz`** (`38400 baud, 8N1, RMC/GGA`), verify actual rate, and align paper prose to `5 Hz`. |
| **I²C Clock Speed** | Table 3.4 notes `100 kHz`. | **Use `400 kHz` per bus.** Two 12-byte bursts require ~270 clock pulses/pair (~2.7 ms at 100 kHz, exceeding the `2.667 ms` budget at `375 Hz`). |
| **Dual-IMU "Synchronization"** | Paper describes "synchronized" 375 Hz dual-IMU measurements without a shared hardware conversion trigger. | Firmware timestamps sequential reads separately; document bounded skew and independent sensor clocks (internal ODR: accel 1125 Hz, gyro 1100 Hz; polled at 375 Hz). |
| **GNSS Timestamping** | Paper refers to GNSS UTC time as if aligned to MCU samples. | Store **both** GNSS UTC solution time and MCU UART reception timestamp; do not claim PPS-level synchronization. |
| **Calibration Duration & Rate** | Sec 2.2.8 specifies 1,000 samples @ `100 Hz` (`10 s`) gyro nulling stored in NVS. | Recorder captures a **20 s stationary baseline** at `375 Hz`, saved in `run.json` while preserving raw unmodified ADC counts. |
| **Raw vs. Filtered Storage** | Sec 3.1.1 mixes raw logging and real-time filtering descriptions. | Data-gathering firmware preserves **raw counts** (with documented hardware DLPF); calibration, axis alignment, and 0.5–15 Hz software filtering are applied reproducibly offline (and identically in deployed TinyML firmware). |
| **Window Quota vs. Independent Encounters** | Table 3.2 lists `100 windows × 5 bands = 500 windows/class`. | Track **physical-condition IDs (`Defect ID`) and pass IDs**; overlapping windows are correlated and **must stay in the same split**. |

---

## 2. Internal Manuscript Errata (Fix Before Thesis Submission)

| Location in Revised Paper | Bug / Typo Found | Correction Needed |
|---|---|---|
| **Sec 3.1.2, Eq. 3.6 (Softmax)** | MathJax denominator sums `j=1` to **`5`** (`\sum_{j=1}^{5}`), leftover from an earlier 5-class draft. | Change upper bound to **`4`**. |
| **Sec 3.1.2, Eq. 3.7 (Cross-Entropy)** | Text below Eq. 3.7 states `M = 5 is the number of target surface classes`. | Change to **`M = 4`**. |
| **Sec 3.2.3, Table 3.6 Caption** | Caption reads *"Table 3.6. Ethernet Cable Conductor Assignment (straight-through Cat5e)"* (copy-pasted from Table 3.5), while the table contains the **Power Distribution and Current Budget**. | Rename caption to *"Power Distribution and Current Budget"* and fix table numbering. |
| **Table Numbering Duplicates** | Chapter 3 has duplicate numbers: two `Table 3.2`s (Dataset Composition & 1D-CNN Topology), and duplicate `Table 3.4`, `3.5`, `3.6` across Sec 3.2 and Sec 3.3. | Renumber Chapter 3 tables sequentially (`Table 3.1` through `Table 3.12`). |
| **Sec 3.1.1 Table 3.1 Caption** | Caption says *"Target Dataset Composition and Road Surface Condition Description"* (duplicate of Table 3.2) instead of *"Operational Speed Bands"*. | Rename caption to *"Operational Speed Bands"*. |
| **TOC Entry 3.1.5** | TOC still reads *"3.1.5 Road Surface Condition Mapping: Web GIS Application"* while body heading was updated to *"Survey Report"*. | Refresh TOC to match body heading. |

---

## Connected Nodes
- ← Wiring & calibration specs: [wiring-power-calibration.md](wiring-power-calibration.md)
- ← Version history: [version-diff.md](../00-overview/version-diff.md)
- ↔ Repo acquisition audit: [`datagathering/docs/paper-review.md`](../../datagathering/docs/paper-review.md)
- → ML training & dataset nodes: [dataset-and-collection.md](../03-ml-tinyml/dataset-and-collection.md), [cnn-architecture-training.md](../03-ml-tinyml/cnn-architecture-training.md)
