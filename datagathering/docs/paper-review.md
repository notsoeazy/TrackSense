# Paper review for acquisition

Reviewed source: [TrackSense — Chapters 1–3 (Classification-Focused Revision)](https://docs.google.com/document/d/11IdUI4NIHfu42naKRtU4GsaJlCva7lo0iDQ5S-xJdpk/edit?usp=drivesdk),
modified December 1, 2026. Read sections 3.1.1, 3.1.2, 3.2 and 3.5, together with
the sensor component specifications. This is an implementation-focused review;
equations embedded as native objects were not reliably represented by extracted
plain text, and the cited papers were not independently verified.

## Requirements implemented

- ESP32-S3-N16R8, two ICM-20649 IMUs, NEO-M8N position and Doppler speed.
- Continuous raw logging with inference disabled during collection.
- Hardware divider 2 for nominal 375 Hz IMU output, independent FIFO drains and read timestamps.
- ±30 g accelerometer range, ±2000 degrees/s gyro range; raw count retention.
- Passenger annotations with run/route and physical-condition identity, plus video.
- Four classes: Normal Road, Pothole, Speed Bump, Bad Road Surface.
- Same source recordings retained for both fixed-time and spatial representations.
- Explicit invalid/missing measurements and diagnostics instead of fabricated zeros.

## Conflicts and implementation decisions

| Paper issue | Decision for this implementation |
|---|---|
| Section 3.2.2 prose specifies one bus/two EndPoints; pin table, BOM and enclosure text imply two links/four EndPoints | User confirmed four EndPoints: two independent buses, GPIO8/9 and GPIO10/11 |
| Pin table GPS UART1 TX15/RX16 differs from user's working UART2 test | User's tested UART2 RX18/TX17 takes precedence |
| Most GNSS descriptions say 5 Hz, testing equipment paragraph says 10 Hz | Target 5 Hz, verify actual RMC rate, revise conflicting paper paragraph |
| 100 kHz I2C vs 375 paired polls/s | Use 400 kHz per bus and verify cable integrity; two sequential 12-byte bursts require about 270 clock pulses/pair before software overhead, about 2.7 ms at 100 kHz vs a 2.667 ms budget |
| “Synchronized” dual-IMU samples without shared conversion trigger | Timestamp sequential reads; state bounded skew and independent sensor clocks. True conversion synchronization needs additional hardware/timing work |
| Polling rate can be mistaken for internal sensor output rate | Divider 2 sets nominal 375 Hz output; retain per-side sample counts/rates and FIFO depths. Transport rows have variable frequency |
| Raw logging and preprocessing mixed in description | Preserve counts with documented hardware filters; apply calibration, axis transforms and common software preprocessing later |
| Receiver solution time can be confused with UART reception time | Store both GNSS UTC and MCU reception time; characterize latency, no claim of PPS-level synchronization |
| “100 windows/class/band” can be mistaken for 100 independent encounters | Keep physical-condition IDs and pass IDs; overlapping windows are correlated and must share a split |

The minimum bench proof is two sensors initialized, stable stationary baselines,
approximately 375 actual samples/s per IMU without drops/faults over a sustained test, valid
5 Hz GNSS outdoors, and markers aligned against video. The long cable installation
must pass the same check with the engine running. Do not infer any of these from
compilation alone.
