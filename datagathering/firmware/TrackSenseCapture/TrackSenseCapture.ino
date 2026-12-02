// Resolve the installed ICM20X family before the older duplicate sensor header.
// clang-format off
#include <Adafruit_ICM20X.h>
#include <Adafruit_ICM20649.h>
// clang-format on
#include <HardwareSerial.h>
#include <Wire.h>
#include <esp_system.h>
#include <esp_timer.h>

// =============================================================================
// USER CONFIGURATION — ESP32-S3-N16R8, two independent QwiicBus links
// =============================================================================
// USB-UART bridge: 921600 baud. See README for native USB settings.
constexpr uint32_t BAUD = 921600;
constexpr int SDA_PIN = 8;
constexpr int SCL_PIN = 9;
constexpr int GNSS_RX = 18;  // ESP32 RX <- NEO-M8N TX
constexpr int GNSS_TX = 17;  // ESP32 TX -> NEO-M8N RX
constexpr int GNSS_UART = 2;
constexpr int RIGHT_SDA = 10;
constexpr int RIGHT_SCL = 11;
constexpr uint32_t GNSS_BAUD = 38400;
constexpr uint32_t POLL_HZ =
    375;  // Nominal sensor ODR, not transport-row rate.
static_assert(portTICK_PERIOD_MS == 1,
              "FIFO service requires a 1 ms RTOS tick");
constexpr uint32_t I2C_HZ = 400000;
constexpr uint8_t LEFT_ADDRESS = 0x68;
constexpr uint8_t RIGHT_ADDRESS = 0x69;

// =============================================================================
// Acquisition state and checked I2C access
// =============================================================================
constexpr size_t LINE_SIZE = 384;
struct Line {
  char text[LINE_SIZE];
};
QueueHandle_t output;
Adafruit_ICM20649 leftIMU, rightIMU;
TwoWire rightBus(1);
HardwareSerial gpsSerial(GNSS_UART);
uint32_t bootId;
bool sensorsReady = false;
bool leftReady = false, rightReady = false;

bool writeReg(TwoWire& bus, uint8_t address, uint8_t reg, uint8_t value) {
  bus.beginTransmission(address);
  bus.write(reg);
  bus.write(value);
  return bus.endTransmission() == 0;
}

bool readRegs(TwoWire& bus, uint8_t address, uint8_t reg, uint8_t* data,
              size_t count) {
  bus.beginTransmission(address);
  bus.write(reg);
  if (bus.endTransmission(false) != 0) return false;
  if (bus.requestFrom(address, count) != count) {
    while (bus.available()) bus.read();
    return false;
  }
  for (size_t i = 0; i < count; ++i) data[i] = bus.read();
  return true;
}

bool configure(Adafruit_ICM20649& imu, uint8_t address, TwoWire& bus) {
  if (!imu.begin_I2C(address, &bus)) return false;
  // The family library also accepts ICM-20948; its ranges/scales are different.
  uint8_t identity;
  if (!writeReg(bus, address, 0x7F, 0) ||
      !readRegs(bus, address, 0, &identity, 1) || identity != 0xE1)
    return false;
  imu.setAccelRange(ICM20649_ACCEL_RANGE_30_G);
  imu.setGyroRange(ICM20649_GYRO_RANGE_2000_DPS);
  // Align accel/gyro within this IMU; the two IMUs still have independent
  // clocks.
  if (!writeReg(bus, address, 0x7F, 0x20) || !writeReg(bus, address, 0x09, 1))
    return false;
  imu.setAccelRateDivisor(2);
  imu.setGyroRateDivisor(2);
  // ICM20X 2.0.7's gyro-filter setter targets the accel register instead.
  const uint8_t gyroConfig =
      (ICM20X_GYRO_FREQ_51_2_HZ << 3) | (ICM20649_GYRO_RANGE_2000_DPS << 1) | 1;
  if (!imu.enableAccelDLPF(true, ICM20X_ACCEL_FREQ_50_4_HZ) ||
      !writeReg(bus, address, ICM20X_B0_REG_BANK_SEL, 0x20) ||
      !writeReg(bus, address, ICM20X_B2_GYRO_CONFIG_1, gyroConfig))
    return false;
  // Verify bank-2 configuration; never describe failed writes as valid
  // settings.
  uint8_t gyro[2], accel[5], align;
  if (!writeReg(bus, address, 0x7F, 0x20) ||
      !readRegs(bus, address, 0x00, gyro, 2) ||
      !readRegs(bus, address, 0x10, accel, 5) ||
      !readRegs(bus, address, 0x09, &align, 1))
    return false;
  bool good = gyro[0] == 2 && (gyro[1] & 0x3F) == 0x1D && accel[0] == 0 &&
              accel[1] == 2 && (accel[4] & 0x3F) == 0x1F && (align & 1);
  if (!writeReg(bus, address, 0x7F, 0x00) || !good) return false;
  // One FIFO, accel XYZ then gyro XYZ; stop at full rather than overwrite
  // history.
  if (!writeReg(bus, address, 0x66, 0) || !writeReg(bus, address, 0x67, 0) ||
      !writeReg(bus, address, 0x76, 0) || !writeReg(bus, address, 0x69, 0x1F) ||
      !writeReg(bus, address, 0x68, 0x1F) || !writeReg(bus, address, 0x68, 0) ||
      !writeReg(bus, address, 0x12, 1) || !writeReg(bus, address, 0x03, 0x40) ||
      !writeReg(bus, address, 0x67, 0x1E))
    return false;
  uint8_t control, fifo[4], cfg;
  return readRegs(bus, address, 0x03, &control, 1) && control == 0x40 &&
         readRegs(bus, address, 0x66, fifo, 4) && fifo[0] == 0 &&
         fifo[1] == 0x1E && fifo[2] == 0 && fifo[3] == 0x1F &&
         readRegs(bus, address, 0x76, &cfg, 1) && cfg == 0;
}

void sendInfo() {
  Serial.printf(
      "B,{\"schema\":2,\"firmware\":\"tracksense-capture-2\","
      "\"boot_id\":\"%08lx\",\"sensors_ready\":%s,"
      "\"gnss_mode\":\"preconfigured-receive-only\",\"imu_mode\":\"independent-"
      "fifo\","
      "\"poll_hz\":%lu,\"i2c_hz\":%lu,\"gnss_baud\":%lu,"
      "\"left_address\":%u,\"right_address\":%u,"
      "\"gnss_target_hz\":5,\"accel_lsb_per_g\":1024,"
      "\"gyro_lsb_per_dps\":16.4,\"accel_odr_hz\":375,"
      "\"gyro_odr_hz\":375,\"rate_divider\":2,\"accel_dlpf_hz\":50.4,"
      "\"gyro_dlpf_hz\":51.2}\n",
      (unsigned long)bootId, sensorsReady ? "true" : "false",
      (unsigned long)POLL_HZ, (unsigned long)I2C_HZ, (unsigned long)GNSS_BAUD,
      LEFT_ADDRESS, RIGHT_ADDRESS);
}

// -1: fault (stop this channel), 0: FIFO empty, 1: one new six-axis sample.
int readIMU(TwoWire& bus, uint8_t address, int16_t values[6],
            int64_t& timestamp, uint16_t& fifoBytes) {
  timestamp = esp_timer_get_time();
  fifoBytes = 0;
  uint8_t power[2], overflow, count[2];
  if (!readRegs(bus, address, 0x06, power, 2) || (power[0] & 0xE0) ||
      (power[0] & 7) != 1 || (power[1] & 0x3F) ||
      !readRegs(bus, address, 0x1B, &overflow, 1) || (overflow & 0x1F) ||
      !readRegs(bus, address, 0x70, count, 2))
    return -1;
  fifoBytes = (uint16_t(count[0] & 0x1F) << 8) | count[1];
  if (fifoBytes < 12) return 0;
  uint8_t bytes[12];
  // Any short FIFO read loses byte alignment: fail closed until reboot.
  timestamp = esp_timer_get_time();
  if (!readRegs(bus, address, 0x72, bytes, sizeof(bytes))) return -1;
  for (int i = 0; i < 6; ++i)
    values[i] = (int16_t)((uint16_t(bytes[2 * i]) << 8) | bytes[2 * i + 1]);
  return 1;
}

void acquire(void*) {
  uint64_t sequence = 0, faults = 0, dropped = 0;
  bool leftActive = leftReady, rightActive = rightReady;
  for (;;) {
    int16_t l[6] = {}, r[6] = {};
    uint16_t lb = 0, rb = 0;
    int64_t lt = esp_timer_get_time();
    int lok = leftActive ? readIMU(Wire, LEFT_ADDRESS, l, lt, lb) : 0;
    int64_t rt = esp_timer_get_time();
    int rok = rightActive ? readIMU(rightBus, RIGHT_ADDRESS, r, rt, rb) : 0;
    if (lok < 0) {
      leftActive = false;
      ++faults;
    }
    if (rok < 0) {
      rightActive = false;
      ++faults;
    }
    if (lok || rok) {
      Line line;
      snprintf(line.text, LINE_SIZE,
               "I,%llu,%lld,%lld,%lld,%d,%d,%llu,%llu,"
               "%d,%d,%d,%d,%d,%d,%d,%d,%d,%d,%d,%d,%u,%u\n",
               (unsigned long long)sequence++, (long long)lt, (long long)rt,
               (long long)esp_timer_get_time(), lok, rok,
               (unsigned long long)dropped, (unsigned long long)faults, l[0],
               l[1], l[2], l[3], l[4], l[5], r[0], r[1], r[2], r[3], r[4], r[5],
               lb, rb);
      if (xQueueSend(output, &line, 0) != pdTRUE) ++dropped;
    }
    // Service both FIFOs independently; never pair their sample indices/clocks.
    vTaskDelay(1);
  }
}

bool restartFIFO(TwoWire& bus, uint8_t address) {
  uint8_t discarded;
  return writeReg(bus, address, 0x67, 0) &&
         writeReg(bus, address, 0x68, 0x1F) &&
         writeReg(bus, address, 0x68, 0) &&
         readRegs(bus, address, 0x1B, &discarded, 1) &&
         writeReg(bus, address, 0x67, 0x1E);
}

void setup() {
  Serial.begin(BAUD);
  bootId = esp_random();
  bool leftBusReady = Wire.begin(SDA_PIN, SCL_PIN, I2C_HZ);
  Wire.setTimeOut(2);
  bool rightBusReady = rightBus.begin(RIGHT_SDA, RIGHT_SCL, I2C_HZ);
  rightBus.setTimeOut(2);
  gpsSerial.setRxBufferSize(4096);
  gpsSerial.begin(GNSS_BAUD, SERIAL_8N1, GNSS_RX, GNSS_TX);
  leftReady = leftBusReady && configure(leftIMU, LEFT_ADDRESS, Wire);
  rightReady = rightBusReady && configure(rightIMU, RIGHT_ADDRESS, rightBus);
  leftReady = Wire.setClock(I2C_HZ) && leftReady;
  rightReady = rightBus.setClock(I2C_HZ) && rightReady;
  if (leftReady) leftReady = restartFIFO(Wire, LEFT_ADDRESS);
  if (rightReady) rightReady = restartFIFO(rightBus, RIGHT_ADDRESS);
  // Stream available sensors; per-row status marks the missing channel.
  sensorsReady = leftReady || rightReady;
  output = xQueueCreate(128, sizeof(Line));
  if (!output) sensorsReady = false;
  sendInfo();
  if (sensorsReady && xTaskCreatePinnedToCore(acquire, "imu", 4096, nullptr, 2,
                                              nullptr, 1) != pdPASS) {
    sensorsReady = false;
    sendInfo();
  }
}

void loop() {
  static char command[80], nmea[160];
  static size_t commandLength = 0, nmeaLength = 0;
  static bool commandOverflow = false, nmeaOverflow = false;
  while (Serial.available()) {
    char c = Serial.read();
    if (c == '\r') continue;
    if (c == '\n') {
      command[commandLength] = 0;
      if (!commandOverflow && strcmp(command, "INFO") == 0)
        sendInfo();
      else if (!commandOverflow && strncmp(command, "MARK ", 5) == 0) {
        bool valid = commandLength > 5;
        for (size_t i = 5; i < commandLength; ++i)
          valid &= isalnum((unsigned char)command[i]) || command[i] == '-';
        if (valid)
          Serial.printf("M,%s,%lld\n", command + 5,
                        (long long)esp_timer_get_time());
      }
      commandLength = 0;
      commandOverflow = false;
    } else if (commandLength < sizeof(command) - 1)
      command[commandLength++] = c;
    else
      commandOverflow = true;
  }
  while (gpsSerial.available()) {
    char c = gpsSerial.read();
    if (c == '\r') continue;
    if (c == '\n') {
      nmea[nmeaLength] = 0;
      if (!nmeaOverflow && nmeaLength && nmea[0] == '$')
        Serial.printf("N,%lld,%s\n", (long long)esp_timer_get_time(), nmea);
      else
        Serial.printf("E,%lld,nmea_invalid_or_overflow\n",
                      (long long)esp_timer_get_time());
      nmeaLength = 0;
      nmeaOverflow = false;
    } else if (nmeaLength < sizeof(nmea) - 1)
      nmea[nmeaLength++] = c;
    else
      nmeaOverflow = true;
  }
  Line line;
  // Bound each drain so GNSS and annotation commands get serviced regularly.
  for (int i = 0; output && i < 16 && xQueueReceive(output, &line, 0) == pdTRUE;
       ++i)
    Serial.print(line.text);
  delay(1);
}
