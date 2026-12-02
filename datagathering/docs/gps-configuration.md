# Preconfigured NEO-M8N GPS

The team owns GPS setup and persistent storage in u-center. Capture firmware sends
**no GPS commands** at startup or during recording. It listens on ESP32 UART2,
GPIO18 RX ← GPS TX, at **38400 baud, 8N1**. GPIO17 is assigned TX but unused.
The laptop/ESP32 link is separately 921600 baud.

Expected saved receiver settings:

- GPS UART1: 38400 baud, 8N1; NMEA output enabled.
- Measurement period 200 ms, navigation rate 1: nominal 5 Hz.
- RMC and GGA every navigation cycle; unnecessary periodic messages disabled.
- Automotive dynamic model, continuous/full power; team-selected constellations.
- Save to supported persistent storage, power-cycle, reconnect at 38400 and verify.

Enabling UBX as an allowed protocol is fine. Disable periodic binary UBX output on
the capture UART: this recorder forwards newline-delimited NMEA, not binary frames.
Firmware does not change constellations, dynamic model, message rates or storage.

INFO reports `gnss_mode: preconfigured-receive-only` and `gnss_target_hz: 5`.
The target is an expectation, **not receiver readback or a fix assertion**. The
laptop checks NMEA checksums, RMC fix validity and freshness. Inspect saved GGA for
fix quality and `observed_gps_hz` for sustained reception rate. Five distinct valid
stationary fixes are required to confirm calibration; 1 Hz output fails that check.

If GPS is silent, use u-center to check the saved baud and message output, verify
wiring/power, and test outdoors. Firmware will not discover or repair other bauds.
Verify valid coordinates and approximately 0.2 s RMC UTC increments after a full
power cycle; retain receiver model/firmware identification with bench notes.
The physical module identity and saved configuration were not read in this update.

References checked:

- [NEO-M8 datasheet, UBX-15031086 R14](https://content.u-blox.com/sites/default/files/NEO-M8-FW3_DataSheet_UBX-15031086.pdf): UART, module variants and navigation-rate limits.
- [u-blox M8 protocol specification, UBX-13003221 R28](https://content.u-blox.com/sites/default/files/products/documents/u-blox8-M8_ReceiverDescrProtSpec_UBX-13003221.pdf): CFG-PRT, CFG-RATE, CFG-MSG, persistent configuration and NMEA.

The host C++ firmware test compiles the complete sketch with a fake GPS UART that
has **no write or baud-change methods**. It checks NMEA forwarding, overlong-line
rejection/recovery and host INFO/MARK responses. No tests open a physical port.
