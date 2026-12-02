---
id: wiring-power-calibration
title: Electrical Wiring, Power Budget, Calibration & In-Cabin Logging
domain: 02-hardware
canonical_source: "TrackSense — Chapters 1–3 (Classification-Focused Revision)"
paper_sections: ["2.2.8", "3.2.1", "3.2.2", "3.2.3", "3.2.5"]
tags: [wiring, pinout, i2c, cat5e, power-budget, calibration, dashcam, logger, esp32-s3]
depends_on: [components-and-bom]
relates_to: [paper-vs-implementation, suspension-and-imu-physics, dataset-and-collection]
implemented_in: [README.md, datagathering/docs/board-connections.md, datagathering/docs/calibration.md, datagathering/docs/gps-configuration.md]
---

# Electrical Wiring, Power Budget, Calibration & In-Cabin Logging

## TL;DR (Agent Summary)
- **Reserved ESP32-S3-N16R8 Pins (DO NOT USE):** `GPIO26–37` (Octal PSRAM/Flash), `GPIO0/3/45/46` (strapping), `GPIO19/20` (native USB), `GPIO43/44` (UART0 console/flash).
- **Dual I²C Buses:** `I2C0` on `GPIO8` (SDA) / `GPIO9` (SCL) → Left IMU (`0x68`, AD0 low); `I2C1` on `GPIO10` (SDA) / `GPIO11` (SCL) → Right IMU (`0x69`, AD0 high).
- **GNSS UART Warning:** Paper Table 3.4 lists `UART1 TX GPIO15 / RX GPIO16`, **but confirmed working firmware uses `UART2 RX GPIO18 / TX GPIO17`** — see [paper-vs-implementation.md](paper-vs-implementation.md).
- **Power Split:** 12 V car charger → USB Port 1 (`5 V`) feeds ESP32-S3 + NEO-M8N; USB Port 2 (`5 V`) feeds 4G LTE modem (`~500 mA` typ / `~1.0 A` peak). All grounds tied at main unit.
- **Calibration:** Stationary level check (`X=0 g, Y=0 g, Z=+1.00 g`), gyro bias nulling, and open-sky GNSS cold-start readiness (`TTFF ≤ 35 s`, `N_sat ≥ 6`, stationary speed `0.00 m/s`).

---

## 1. ESP32-S3 Pin Assignment (Sec 3.2.2, Table 3.4 + Repo Reconciliation)

| Function | Paper Table 3.4 Pin | Repo Confirmed Pin | Connected To | Notes |
|---|---|---|---|---|
| `I2C0 SDA` | `GPIO8` | `GPIO8` | Left Cabin EndPoint SDA | Left IMU `0x68` (AD0 low); **400 kHz** in firmware (paper says 100 kHz) |
| `I2C0 SCL` | `GPIO9` | `GPIO9` | Left Cabin EndPoint SCL | Same |
| `I2C1 SDA` | `GPIO10` | `GPIO10` | Right Cabin EndPoint SDA | Right IMU `0x69` (AD0 high); **400 kHz** in firmware |
| `I2C1 SCL` | `GPIO11` | `GPIO11` | Right Cabin EndPoint SCL | Same |
| `GNSS TX→RX` | `GPIO15` (UART1 TX) | **`GPIO17` (UART2 TX)** | NEO-M8N RX | **Use repo pin (`GPIO17`) in firmware** |
| `GNSS RX←TX` | `GPIO16` (UART1 RX) | **`GPIO18` (UART2 RX)** | NEO-M8N TX | **Use repo pin (`GPIO18`) in firmware** |
| `3V3` | `3V3` | `3V3` | Cabin EndPoint(s) + Cat5e power pair | Sensor 3.3 V rail (verify regulator budget under load) |
| `5V` | `5V` | `5V` | USB Port 1 (also feeds NEO-M8N VCC) | Main unit supply |
| `GND` | `GND` | `GND` | Common Ground | Shared across all modules |

---

## 2. Straight-Through Shielded Cat5e Conductor Assignment (Table 3.5)

> **Safety Rule:** RJ45 links carry **differential I²C**, NOT Ethernet. **Never** plug into a network switch or PoE port.

| Twisted Pair | Signal | Function |
|---|---|---|
| **Pair 1** | `SDA+ / SDA−` | Differential I²C data |
| **Pair 2** | `SCL+ / SCL−` | Differential I²C clock |
| **Pair 3** (paralleled) | `+3.3 V` | Power to far-end EndPoint & IMU |
| **Pair 4** (paralleled) | `GND` | Power return |
| **Shield** | `Shield` | Connected to GND **at cabin end only** (floated at far end to prevent chassis ground loop) |

---

## 3. Power Distribution & Current Budget (Sec 3.2.3)

| Load | Supply Rail | Typical Current | Peak Current |
|---|---|---:|---:|
| ESP32-S3 module (Wi-Fi active) | `5 V` → onboard `3.3 V` reg | ~100 mA | ~350 mA |
| u-blox NEO-M8N GNSS | `5 V` (USB Port 1 → breakout `3.3 V` reg) | ~30 mA | ~70 mA |
| QwiicBus EndPoint (PCA9615) ×4 | `3.3 V` (ESP32-S3 `3V3` pin) | ~20 mA | ~40 mA |
| ICM-20649 breakout ×2 | `3.3 V` (ESP32-S3 `3V3` pin) | ~4 mA | ~10 mA |
| 4G LTE USB modem | `5 V` (USB Port 2, isolated from MCU) | ~500 mA | ~1.0 A |

- All logic is `3.3 V` (ESP32-S3, NEO-M8N, ICM-20649 `1.71–3.6 V`, PCA9615 `2.3–5.5 V`) → **no level shifters required**.

---

## 4. Static Calibration & Readiness Protocol (Sec 2.2.8)
1. **Accelerometer Leveling:** Mount rigidly on leveled surface, vehicle stationary, engine off. Verify `X ≈ 0.00 g`, `Y ≈ 0.00 g`, `Z ≈ +1.00 g` (`9.81 m/s²`). Mechanical tilt outside tolerance must be fixed at the bracket.
2. **Gyroscope Bias Nulling:** Stationary capture to compute mean 3-axis offset `(x, y, z)`, stored in ESP32-S3 NVS (`Preferences` library) or `run.json` (in data-gathering laptop flow, 20 s stationary baseline is saved in `run.json` while raw counts remain untouched). *(Note: Paper Sec 2.2.8 mentions 1,000 samples @ 100 Hz = 10 s; repo recorder uses 20 s at 375 Hz.)*
3. **GNSS Open-Sky Check:** Cold-start `TTFF ≤ 35 s`, `N_sat ≥ 6` (GPS + GLONASS), valid `$GPRMC` fix flag at configured rate (`5 Hz` in repo), stationary Doppler speed `= 0.00 m/s`.

---

## 5. In-Cabin Logging & Dashcam Verification Setup (Sec 3.2.5)
- **In-Cabin Logger:** Laptop connected to ESP32-S3 via USB (`datagathering/` Tkinter GUI) records continuous raw dual-IMU + GNSS + passenger defect annotations.
- **Front Dashcam:** `1080p / 60 FPS` rigidly mounted behind rear-view mirror with visible GPS timestamps.
  - **Cross-Verification:** Corrects human passenger tagging latency and resolves ambiguous events.
  - **Unattended Backup:** Enables post-run video annotation if a second researcher is absent.

---

## Connected Nodes
- ← Hardware specs & BOM: [components-and-bom.md](components-and-bom.md)
- ⚠ Conflicts & firmware precedence: [paper-vs-implementation.md](paper-vs-implementation.md)
- → Data collection protocol: [dataset-and-collection.md](../03-ml-tinyml/dataset-and-collection.md)
- ↔ Repo wiring guide: [`datagathering/docs/board-connections.md`](../../datagathering/docs/board-connections.md)
