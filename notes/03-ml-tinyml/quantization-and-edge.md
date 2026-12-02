---
id: quantization-and-edge
title: INT8 Post-Training Quantization & ESP32-S3 Edge Deployment
domain: 03-ml-tinyml
canonical_source: "TrackSense — Chapters 1–3 (Classification-Focused Revision)"
paper_sections: ["2.1.10", "3.1.3", "3.5.2"]
tags: [tinyml, tflite-micro, int8, quantization, tensor-arena, esp32-s3, dual-core, latency]
depends_on: [cnn-architecture-training, components-and-bom]
relates_to: [signal-processing-windowing, telemetry-and-backend, testing-and-metrics]
implemented_in: []
---

# INT8 Post-Training Quantization & ESP32-S3 Edge Deployment

## TL;DR (Agent Summary)
- **Quantization Method:** Full-integer **INT8 Post-Training Quantization (PTQ)** via TensorFlow Lite Converter using **200 unlabeled representative calibration windows** from each model's respective training partition `[15], [17]`.
- **Compression:** `~293.4 KB` FP32 → **`~73.3 KB` INT8** (~75% reduction), compiled as a `const` C byte array header stored in ESP32-S3 **NOR Flash** (16 MB), keeping internal **512 KB SRAM** free for sensor buffers and a statically pre-allocated **Tensor Arena**.
- **Dual-Core Partitioning (ESP32-S3):**
  - **Core 1 (Real-Time):** `375 Hz` dual-IMU polling, causal `0.5–15 Hz` DSP filtering, windowing, and TFLite Micro INT8 1D-CNN inference.
  - **Core 0 (Background):** NEO-M8N GNSS NMEA parsing, Wi-Fi/MQTT QoS 1 telemetry publishing, retry buffering.
- **Controlled Embedded Parity:** Both Model A and Model B are quantized identically and tested on the **same ESP32-S3** by replaying matched raw field logs; provisional parity target is `≤ 1.5 percentage points` Macro-F1 drop vs. FP32.

---

## 1. Uniform Affine INT8 Quantization (Sec 2.1.10, 3.1.3)
Maps continuous 32-bit float values $r$ (weights, biases, activations) to signed 8-bit integers $q \in [-128, 127]$ `[15]`:
$$q = \text{round}\!\left(\frac{r}{S}\right) + Z$$
- $S > 0$: real scaling factor calibrated from 200 representative unlabeled training windows.
- $Z$: integer zero-point offset.
- Enables integer-arithmetic-only execution on the Xtensa LX7 MCU without FP32 overhead `[15], [17]`.

---

## 2. Firmware Integration & Memory Architecture (Sec 3.1.3)
- **Model Storage:** Converted `.tflite` flatbuffer → C header (`const unsigned char model_data[]`) → placed in **NOR Flash**, never copied into RAM.
- **Runtime:** **TensorFlow Lite for Microcontrollers (TFLite Micro)** `[16], [17]`.
- **Tensor Arena:** Statically allocated byte buffer in internal SRAM at compile time (zero `malloc`/heap fragmentation). Record exact measured Tensor Arena size for both Model A and Model B.

---

## 3. Dual-Core Task Split & Real-Time Stride Deadlines (Sec 3.1.3, 3.5.2)

| Core | Assigned Tasks | Real-Time Constraint |
|---|---|---|
| **Core 1** | `375 Hz` dual-IMU polling (`2.667 ms` period), HPF/LPF filtering, resampling/windowing, TFLite Micro INT8 inference | **Model A stride deadline:** `320 ms` (`0.32 s`)<br>**Model B stride deadline:** `192 ms` (`1.6 m / 8.33 m/s` at `30 km/h`) |
| **Core 0** | NEO-M8N UART NMEA parsing (`$GPRMC`/`$GPGGA`), Wi-Fi management, MQTT QoS 1 event publishing & local retry queue | Non-blocking; must not stall Core 1 acquisition |

---

## 4. Hardware Verification Protocol (Sec 3.1.3, 3.5.2)
1. **Numerical Parity:** Evaluate identical test tensors on workstation FP32 vs. ESP32-S3 INT8; provisional target is `≤ 1.5 pp` Macro-F1 degradation relative to each model's own FP32 baseline.
2. **Latency Profiling:** Measure **separately** with ESP32-S3 microsecond hardware timer:
   - End-to-end preprocessing + windowing time
   - TFLite Micro inference time (invocation → Softmax output)
   - Peak SRAM / Tensor Arena usage
   - Sustained processing rate & any acquisition/window backlog on identical replayed raw streams.
3. **Live Run:** After controlled replay comparison, the validation-selected model is also tested in live on-road operation for the survey report.

---

## Connected Nodes
- ← 1D-CNN model & weights: [cnn-architecture-training.md](cnn-architecture-training.md)
- ← ESP32-S3 specs: [components-and-bom.md](../02-hardware/components-and-bom.md)
- → Event-driven telemetry trigger: [telemetry-and-backend.md](../04-telemetry-gis/telemetry-and-backend.md)
- → Field evaluation & latency metrics: [testing-and-metrics.md](../05-evaluation-plan/testing-and-metrics.md)
