---
id: components-and-bom
title: Hardware Components, Specifications & Bill of Materials
domain: 02-hardware
canonical_source: "TrackSense — Chapters 1–3 (Classification-Focused Revision)"
paper_sections: ["2.2 (Table 2.1, 2.2.1–2.2.7)", "3.2.4", "3.3 (Tables 3.4–3.6)"]
tags: [hardware, bom, esp32-s3, icm-20649, pca9615, qwiicbus, neo-m8n, 4g-modem, enclosure, cost, php]
depends_on: [suspension-and-imu-physics]
relates_to: [wiring-power-calibration, paper-vs-implementation, quantization-and-edge, telemetry-and-backend]
implemented_in: [README.md, datagathering/docs/board-connections.md]
---

# Hardware Components, Specifications & Bill of Materials

## TL;DR (Agent Summary)
- **MCU:** `ESP32-S3-N16R8` (dual-core Xtensa LX7 @ 240 MHz, 512 KB SRAM, 16 MB Flash, 8 MB Octal PSRAM, 2.4 GHz Wi-Fi/BLE) `[23]`.
- **IMUs (2× per node):** `TDK InvenSense ICM-20649` (6-axis, 10,000 g shock tolerance, configured at **±30 g** accel and **±2000 °/s** gyro, ±4000 °/s available if saturation occurs) `[21]`.
- **I²C Extension:** `SparkFun QwiicBus EndPoint (PCA9615)` differential I²C buffers over Cat5e/Cat6 RJ45 cable (`2.3–5.5 V`, Fast-mode Plus capable) `[20]`.
- **GNSS:** `u-blox NEO-M8N` (72-channel GPS/GLONASS/BeiDou/Galileo, `2.5 m` CEP, `0.05 m/s` Doppler speed, `$GPRMC` & `$GPGGA` over UART) `[22]`.
- **Connectivity & Power:** 4G LTE USB Wi-Fi modem stick + 12 V automotive dual-port 5.0 V USB car charger + custom 3D-printed PETG/PLA enclosures.
- **Total Budget:** **PHP 11,403** hardware (2 mobile nodes + 1 extra ESP32 for ML work) + **~PHP 2,550** fuel + **PHP 0** cloud/software = **~PHP 13,953**.

---

## 1. Core Hardware Specifications (Sec 2.2)

| Category | Component | Key Technical Specs | Role in TrackSense |
|---|---|---|---|
| **MCU** | **ESP32-S3-N16R8** `[23]` | Dual-core Xtensa LX7 (240 MHz), 512 KB SRAM, 16 MB Flash, 8 MB OPI PSRAM, 2.4 GHz Wi-Fi | Core 1: 375 Hz IMU polling, DSP, TFLite Micro INT8 inference. Core 0: GNSS parsing & MQTT/Wi-Fi telemetry. |
| **IMU (×2)** | **Adafruit 4464 / TDK ICM-20649** `[21]` | Supply `1.71–3.6 V`; Accel `±4/±8/±16/±30 g` (locked **±30 g**); Gyro `±500/±1000/±2000/±4000 °/s` (locked **±2000 °/s**); `10,000 g` shock rating | Front-left (`0x68`) & front-right (`0x69`) unsprung-mass 6-DOF sensing. |
| **Diff. I²C** | **SparkFun COM-16988 QwiicBus EndPoint (PCA9615)** `[20]` | Supply `2.3–5.5 V`; converts single-ended SDA/SCL ↔ differential pairs over RJ45 twisted-pair; onboard local pull-ups | Noise-immune I²C transport from cabin MCU to front wheel assemblies. *(4 EndPoints confirmed for 2 independent links — see [paper-vs-implementation.md](paper-vs-implementation.md)).* |
| **GNSS** | **u-blox NEO-M8N** `[22]` | 72-ch concurrent multi-constellation; `2.5 m` CEP horizontal; `0.05 m/s` Doppler velocity; NMEA-0183 (`$GPRMC`, `$GPGGA`) `[24]` | Geodetic coordinates, UTC time, and Doppler vehicle speed. |
| **Uplink** | **4G LTE USB Wi-Fi Modem** | 5.0 V USB powered; active SIM card; 2.4 GHz hotspot | Provides cellular internet uplink for ESP32-S3 MQTT telemetry. |
| **Power** | **Automotive Dual-Port Car Charger** | 12–14.4 V DC vehicle auxiliary socket → 2× independent regulated 5.0 V USB ports | Port 1 → ESP32-S3 + NEO-M8N; Port 2 → 4G LTE modem. |
| **Enclosures** | **Custom 3D-Printed (PETG / PLA)** | 4 physical housings (Sec 3.2.4): 2× IMU wheel enclosures (rigidly clamp ICM-20649 + remote PCA9615), 1× front junction enclosure (if single-bus splitter), 1× ventilated in-cabin main unit enclosure | Mechanical shock protection & rigid axis alignment; main enclosure avoids metal dashboard GNSS occlusion. |

---

## 2. Bill of Materials & Costs (Sec 3.3, in PHP)

### Hardware Cost (Table 3.4)
| Component | Qty | Unit Price (PHP) | Total (PHP) |
|---|---:|---:|---:|
| ESP32-S3-N16R8 | 3 | 349 | 1,047 |
| Adafruit 4464 ICM-20649 | 4 | 917 | 3,668 |
| u-blox NEO-M8N GNSS Module | 2 | 660 | 1,320 |
| SparkFun COM-16988 PCA9615 | 4 | 917 | 3,668 |
| 4G LTE USB Modem w/ Hotspot | 2 | 550 | 1,100 |
| Car Charger | 2 | 200 | 400 |
| Wiring, connectors, mounting hardware | – | 200 | 200 |
| **Hardware Subtotal** | – | – | **11,403** |

*(Note: Builds 2 mobile sensing nodes + 1 extra ESP32-S3 for ML development/testing.)*

### Field Data Gathering Cost (Table 3.5)
| Activity | Distance | Est. Fuel Cost (PHP) |
|---|---|---:|
| Data Gathering | 100+ km | ~1,800 |
| Evaluation | 40+ km | ~750 |
| **Field Subtotal** | – | **~2,550** |

### Software & Cloud Infrastructure Cost (Table 3.6)
| Service | Provider | Plan / Tier | Cost (PHP) |
|---|---|---|---:|
| Database Storage | Supabase | Free Tier (500 MB DB, 2 GB storage) | 0 |
| Telemetry Broker | HiveMQ Cloud | Free Tier (10 devices, 10 GB/mo) | 0 |
| Web Hosting | Vercel | Hobby Tier (custom domain, 100 GB bandwidth) | 0 |
| Basemap Tiles | OpenStreetMap (OSM) / CARTO | Public Tile Server | 0 |
| Web Mapping Engine | Leaflet.js | Open-Source (MIT License) | 0 |
| **Software Subtotal** | – | – | **0** |

---

## Connected Nodes
- ← Mounting rationale: [suspension-and-imu-physics.md](../01-theory/suspension-and-imu-physics.md)
- → Wiring, pinout & power budget: [wiring-power-calibration.md](wiring-power-calibration.md)
- ⚠ Paper vs. repo hardware deltas: [paper-vs-implementation.md](paper-vs-implementation.md)
- → Cloud architecture: [telemetry-and-backend.md](../04-telemetry-gis/telemetry-and-backend.md)
