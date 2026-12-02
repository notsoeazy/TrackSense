# Board connections

## Full vehicle assembly: two IMUs through four QwiicBus EndPoints

These connections match `TrackSenseCapture.ino` as currently configured.
The full assembly uses four SparkFun QwiicBus EndPoints and two independent
Cat5e/Cat6 straight-through RJ45 cables, one link per IMU. No MidPoint is needed.
Disconnect USB power before changing wiring. Use printed GPIO numbers, not physical
header positions. The IMU power instructions assume the Adafruit ICM-20649 breakout;
a bare chip or another breakout may have different requirements.

| ESP32-S3 pin | Connection |
|---|---|
| GPIO8 | Left cabin EndPoint SDA |
| GPIO9 | Left cabin EndPoint SCL |
| GPIO10 | Right cabin EndPoint SDA |
| GPIO11 | Right cabin EndPoint SCL |
| 3V3 | Both cabin EndPoints' 3.3 V pins |
| GND | Both cabin EndPoints' GND and GNSS GND |
| GPIO18 (UART2 RX) | NEO-M8N TX |
| GPIO17 (UART2 TX) | NEO-M8N RX |

```text
ESP32 GPIO8/9  ─ cabin EndPoint ─ Cat5e ─ sensor EndPoint ─ left IMU
ESP32 GPIO10/11 ─ cabin EndPoint ─ Cat5e ─ sensor EndPoint ─ right IMU
ESP32 GPIO18 RX <─────────────────────────────────────── GNSS TX
ESP32 GPIO17 TX ───────────────────────────────────────> GNSS RX
```

Use two separate straight-through cables and four EndPoints total. For the default
3.3 V bench power configuration, the EndPoint 0–1, VDDA and GND jumpers remain
closed. This carries 3.3 V power over the link. Check the exact revision and measure
remote Qwiic voltage before connecting sensors; long cables introduce voltage drop.
Never connect these links to Ethernet switches, routers or PoE.
The EndPoints translate I2C electrically; they need no address, IP configuration
or extra Arduino library. Each cabin EndPoint connects only to its assigned bus.
Do not join the left and right SDA/SCL lines.

At each remote EndPoint, connect Qwiic/STEMMA QT directly to the IMU. For header
wiring, connect 3.3 V → VIN, GND → GND, SDA → SDA and SCL → SCL, with CS high.
The full sketch expects left `0x68` and right `0x69`; AD0 high selects `0x69`.
If AD0 is tied high by a closed address jumper, do not also connect it to ground.
Disconnect power before changing the jumper. Leave the breakout's 3Vo regulator
output unconnected; VIN is its power input. INT1, INT2 and FSYNC are not used.
Because these are independent buses, the right sensor may instead stay at `0x68`
if `RIGHT_ADDRESS` in the full firmware is changed accordingly before upload.

Power the ESP32 from laptop USB for initial work. GPS VCC may use 5 V/VBUS **only
if the exact GNSS breakout is rated for 5 V input**. A bare receiver is different.
Check that rating before connecting its power. UART logic must be 3.3 V compatible.
Do not combine external 5 V and laptop USB without confirming the board's power
isolation. The firmware receives the team's saved GPS configuration at 38400 baud,
8N1, with expected 5 Hz RMC/GGA. GPIO17 remains assigned TX but no GPS commands
are sent; GPS TX → GPIO18 and common ground carry the required receive path.
See [GPS configuration](gps-configuration.md). GPS power/fix acquisition still
requires the correct supply and an antenna with a clear sky view.

## Electrical limits for the two links

The firmware uses 400 kHz, the ICM-20649's maximum I2C rate. The PCA9615 supports
this rate, but its longer-cable performance depends on the installation. NXP's
datasheet specifies 3 m at up to 1 MHz, with longer runs at lower rates; SparkFun's
long-distance demonstrations do not certify 375 Hz acquisition in this vehicle.
Test both actual cable lengths together before collecting research data.

With the default linked power rails, measure voltage at each remote EndPoint
while both sensors are running: the PCA9615 differential supply requires at least
3.0 V. A nominal 3.3 V source leaves limited cable-drop margin. Check the ESP32
board regulator's capacity for all four EndPoints, both IMUs and any GNSS load;
N16R8 identifies memory capacity, not the regulator or board power budget.
Keep local I2C wires short and inspect their combined pull-ups; the EndPoint and
sensor each have pull-ups, so do not add resistors blindly.

Do not simply put 5 V on the default power rail: the remote Qwiic rail and ESP32
I2C logic could be exposed to it. A different supply scheme needs the exact
SparkFun jumper/power procedure and verified local logic voltages. Change all
QwiicBus wiring and jumpers with power disconnected, even though the PCA9615
chip itself advertises hot-swap features.

## Hardware references

- [Adafruit ICM-20649 pinouts and address selection](https://learn.adafruit.com/adafruit-icm20649-wide-range-6-dof-imu-accelerometer-and-gyro/pinouts)
- [SparkFun QwiicBus wiring, power and jumper guide](https://learn.sparkfun.com/tutorials/sparkfun-qwiicbus-hookup-guide)
- [SparkFun guide PDF mirror](https://mm.digikey.com/Volume0/opasdata/d220001/medias/docus/5334/QwiicBus_Hookup_Guide_Web.pdf)
- [NXP PCA9615 datasheet, revision 2](https://www.nxp.com/docs/en/data-sheet/PCA9615.pdf)
- [TDK ICM-20649 datasheet, revision 1.1](https://product.tdk.com/system/files/dam/doc/product/sensor/mortion-inertial/imu/data_sheet/ds-000192-icm-20649-v1.1.pdf)

Specifications checked December 1, 2026. The two-link design is compatible on
paper; no two-IMU/QwiicBus hardware was connected for this review.

Pin assignments were checked against the local firmware. Actual supply voltages,
board revisions, cable integrity and hardware outputs still require bench checks.
