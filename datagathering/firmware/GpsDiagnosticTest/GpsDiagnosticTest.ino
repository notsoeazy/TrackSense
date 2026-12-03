// Standalone NEO-M8N GPS Diagnostic Sketch for ESP32-S3
// Uses the EXACT same UART and GPIO pins as TrackSenseCapture.ino:
//   - ESP32 GPIO18 (UART2 RX) <-- NEO-M8N TX
//   - ESP32 GPIO17 (UART2 TX) --> NEO-M8N RX (unused / receive-only)
//   - ESP32 GND               --- NEO-M8N GND
//
// Open Arduino IDE Serial Monitor at 115200 baud (Newline or Both NL & CR).
// Live Serial Monitor commands (type and press Enter):
//   9600 / 38400 / 57600 / 115200  -> switch GPS UART baud rate on the fly
//   HEX                            -> toggle raw hex dump (useful for UBX/garbled data)

#include <HardwareSerial.h>

constexpr uint32_t HOST_BAUD = 115200;
constexpr int GNSS_UART = 2;
constexpr int GNSS_RX_PIN = 18;  // ESP32 RX <- NEO-M8N TX
constexpr int GNSS_TX_PIN = 17;  // ESP32 TX -> NEO-M8N RX
constexpr uint32_t DEFAULT_GNSS_BAUD = 38400;

HardwareSerial gpsSerial(GNSS_UART);

uint32_t currentBaud = DEFAULT_GNSS_BAUD;
bool hexMode = false;
uint32_t bytesInWindow = 0;
uint32_t totalBytes = 0;
uint32_t lastReportMs = 0;

void startGpsUart(uint32_t baud) {
  currentBaud = baud;
  gpsSerial.end();
  gpsSerial.setRxBufferSize(4096);
  gpsSerial.begin(currentBaud, SERIAL_8N1, GNSS_RX_PIN, GNSS_TX_PIN);
  bytesInWindow = 0;
  lastReportMs = millis();
  Serial.printf("\n[GPS-TEST] Listening on UART%d (RX=GPIO%d <- GPS TX, TX=GPIO%d) at %lu baud\n",
                GNSS_UART, GNSS_RX_PIN, GNSS_TX_PIN,
                static_cast<unsigned long>(currentBaud));
}

void handleSerialCommand() {
  static char cmd[32];
  static size_t len = 0;

  while (Serial.available()) {
    char c = static_cast<char>(Serial.read());
    if (c == '\r') continue;
    if (c == '\n') {
      cmd[len] = '\0';
      if (len > 0) {
        if (strcasecmp(cmd, "HEX") == 0) {
          hexMode = !hexMode;
          Serial.printf("\n[GPS-TEST] Hex dump mode: %s\n", hexMode ? "ON" : "OFF");
        } else {
          uint32_t baud = static_cast<uint32_t>(strtoul(cmd, nullptr, 10));
          if (baud == 9600 || baud == 19200 || baud == 38400 ||
              baud == 57600 || baud == 115200) {
            startGpsUart(baud);
          } else {
            Serial.println("\n[GPS-TEST] Commands: 9600, 19200, 38400, 57600, 115200, or HEX");
          }
        }
      }
      len = 0;
    } else if (len < sizeof(cmd) - 1) {
      cmd[len++] = c;
    }
  }
}

void setup() {
  Serial.begin(HOST_BAUD);
  delay(800);
  Serial.println("\n====================================================");
  Serial.println(" TrackSense NEO-M8N GPS Diagnostic Test");
  Serial.println(" Type 9600 / 38400 / 57600 / 115200 to change baud");
  Serial.println(" Type HEX to toggle raw hex output");
  Serial.println("====================================================");
  startGpsUart(DEFAULT_GNSS_BAUD);
}

void loop() {
  handleSerialCommand();

  while (gpsSerial.available()) {
    uint8_t b = static_cast<uint8_t>(gpsSerial.read());
    ++bytesInWindow;
    ++totalBytes;

    if (hexMode) {
      Serial.printf("%02X ", b);
      if (totalBytes % 24 == 0) Serial.println();
    } else if (b == '\n' || b == '\r' || (b >= 32 && b <= 126)) {
      Serial.write(b);
    } else {
      // Make non-ASCII / wrong-baud / UBX binary bytes visible instead of silent.
      Serial.printf("[0x%02X]", b);
    }
  }

  uint32_t now = millis();
  if (now - lastReportMs >= 3000) {
    if (bytesInWindow == 0) {
      Serial.printf(
          "[GPS-TEST] 0 bytes received in last 3s on GPIO%d at %lu baud "
          "(check VCC, GND, GPS TX -> GPIO%d, or try typing 9600)\n",
          GNSS_RX_PIN, static_cast<unsigned long>(currentBaud), GNSS_RX_PIN);
    }
    bytesInWindow = 0;
    lastReportMs = now;
  }
}
