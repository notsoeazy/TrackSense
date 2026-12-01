// Resolve the installed ICM20X family before the older duplicate sensor header.
// clang-format off
#include <Adafruit_ICM20X.h>
#include <Adafruit_ICM20649.h>
// clang-format on
#include <Wire.h>
#include <esp_system.h>
#include <esp_timer.h>

// =============================================================================
// VIEWER FIRMWARE — direct I2C or QwiicBus; one or two IMUs; no GPS needed
// =============================================================================
constexpr int LEFT_SDA = 8, LEFT_SCL = 9;
constexpr int RIGHT_SDA = 10, RIGHT_SCL = 11;
constexpr uint8_t LEFT_ADDRESS = 0x68, RIGHT_ADDRESS = 0x69;
constexpr uint32_t BAUD = 921600, I2C_HZ = 400000, POLL_HZ = 100;
constexpr int64_t PERIOD_US = 1000000 / POLL_HZ;

Adafruit_ICM20649 leftIMU, rightIMU;
TwoWire rightBus(1);
bool leftReady = false, rightReady = false;
uint32_t bootId;
uint64_t sequence = 0, missed = 0;
int64_t deadline;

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
  imu.setAccelRange(ICM20649_ACCEL_RANGE_30_G);
  imu.setGyroRange(ICM20649_GYRO_RANGE_2000_DPS);
  // Native sensor clocks are independent of the viewer polling rate.
  imu.setAccelRateDivisor(0);
  imu.setGyroRateDivisor(0);
  // ICM20X 2.0.7's gyro-filter setter targets the accel register instead.
  const uint8_t gyroConfig =
      (ICM20X_GYRO_FREQ_51_2_HZ << 3) | (ICM20649_GYRO_RANGE_2000_DPS << 1) | 1;
  if (!imu.enableAccelDLPF(true, ICM20X_ACCEL_FREQ_50_4_HZ) ||
      !writeReg(bus, address, ICM20X_B0_REG_BANK_SEL, 0x20) ||
      !writeReg(bus, address, ICM20X_B2_GYRO_CONFIG_1, gyroConfig))
    return false;
  // Verify bank-2 configuration; never describe failed writes as valid
  // settings.
  uint8_t gyro[2], accel[5];
  if (!writeReg(bus, address, 0x7F, 0x20) ||
      !readRegs(bus, address, 0x00, gyro, 2) ||
      !readRegs(bus, address, 0x10, accel, 5))
    return false;
  bool good = gyro[0] == 0 && (gyro[1] & 0x3F) == 0x1D && accel[0] == 0 &&
              accel[1] == 0 && (accel[4] & 0x3F) == 0x1F;
  return writeReg(bus, address, 0x7F, 0x00) && good;
}

bool readIMU(TwoWire& bus, uint8_t address, int16_t values[6],
             int64_t& timestamp) {
  uint8_t bytes[12];
  timestamp = esp_timer_get_time();
  if (!readRegs(bus, address, 0x2D, bytes, sizeof(bytes))) return false;
  for (int i = 0; i < 6; ++i)
    values[i] = (int16_t)((uint16_t(bytes[2 * i]) << 8) | bytes[2 * i + 1]);
  return true;
}

void sendInfo() {
  Serial.printf(
      "B,{\"schema\":1,\"firmware\":\"tracksense-viewer-1\","
      "\"boot_id\":\"%08lx\",\"sensors_ready\":%s,\"left_ready\":%s,"
      "\"right_ready\":%s,\"poll_hz\":%lu,\"accel_lsb_per_g\":1024,"
      "\"gyro_lsb_per_dps\":16.4,\"i2c_hz\":%lu,\"left_address\":%u,"
      "\"right_address\":%u}\n",
      (unsigned long)bootId, leftReady && rightReady ? "true" : "false",
      leftReady ? "true" : "false", rightReady ? "true" : "false",
      (unsigned long)POLL_HZ, (unsigned long)I2C_HZ, LEFT_ADDRESS,
      RIGHT_ADDRESS);
}

void inspectBus(TwoWire& bus, const char* name) {
  for (uint8_t address = 0x68; address <= 0x69; ++address) {
    bus.beginTransmission(address);
    bool ack = bus.endTransmission() == 0;
    int identity = -1, gyroConfig = -1, accelConfig = -1;
    uint8_t value;
    if (ack && writeReg(bus, address, 0x7F, 0) &&
        readRegs(bus, address, 0, &value, 1)) {
      identity = value;
      if (identity == 0xE1 && writeReg(bus, address, 0x7F, 0x20)) {
        if (readRegs(bus, address, 0x01, &value, 1)) gyroConfig = value;
        if (readRegs(bus, address, 0x14, &value, 1)) accelConfig = value;
      }
      writeReg(bus, address, 0x7F, 0);
    }
    Serial.printf(
        "D,{\"bus\":\"%s\",\"address\":%u,\"ack\":%s,"
        "\"whoami\":%d,\"gyro_config\":%d,\"accel_config\":%d}\n",
        name, address, ack ? "true" : "false", identity, gyroConfig,
        accelConfig);
  }
}

void setup() {
  Serial.begin(BAUD);
  bootId = esp_random();
  Wire.begin(LEFT_SDA, LEFT_SCL, I2C_HZ);
  rightBus.begin(RIGHT_SDA, RIGHT_SCL, I2C_HZ);
  Wire.setTimeOut(2);
  rightBus.setTimeOut(2);
  leftReady = configure(leftIMU, LEFT_ADDRESS, Wire);
  rightReady = configure(rightIMU, RIGHT_ADDRESS, rightBus);
  Wire.setClock(I2C_HZ);
  rightBus.setClock(I2C_HZ);
  sendInfo();
  deadline = esp_timer_get_time();
}

void loop() {
  static char command[16];
  static size_t length = 0;
  static bool overflow = false;
  while (Serial.available()) {
    char c = Serial.read();
    if (c == '\r') continue;
    if (c == '\n') {
      command[length] = 0;
      if (!overflow && strcmp(command, "INFO") == 0) sendInfo();
      if (!overflow && strcmp(command, "SCAN") == 0) {
        inspectBus(Wire, "left");
        inspectBus(rightBus, "right");
      }
      length = 0;
      overflow = false;
    } else if (length < sizeof(command) - 1) {
      command[length++] = c;
    } else {
      overflow = true;
    }
  }
  if (!leftReady && !rightReady) {
    // Serial Monitor can open after the startup message has already been sent.
    static uint32_t lastStatusMs = 0;
    uint32_t nowMs = millis();
    if (nowMs - lastStatusMs >= 2000) {
      sendInfo();
      lastStatusMs = nowMs;
    }
    delay(1);
    return;
  }
  int64_t now = esp_timer_get_time();
  if (now < deadline) {
    delay(1);
    return;
  }
  uint64_t skipped = (now - deadline) / PERIOD_US;
  missed += skipped;
  sequence += skipped;
  deadline += (skipped + 1) * PERIOD_US;
  int16_t l[6] = {}, r[6] = {};
  int64_t lt = esp_timer_get_time();
  bool lok = leftReady && readIMU(Wire, LEFT_ADDRESS, l, lt);
  int64_t rt = esp_timer_get_time();
  bool rok = rightReady && readIMU(rightBus, RIGHT_ADDRESS, r, rt);
  Serial.printf(
      "I,%llu,%lld,%lld,%lld,%d,%d,0,%llu,"
      "%d,%d,%d,%d,%d,%d,%d,%d,%d,%d,%d,%d\n",
      (unsigned long long)sequence, (long long)lt, (long long)rt,
      (long long)esp_timer_get_time(), lok, rok, (unsigned long long)missed,
      l[0], l[1], l[2], l[3], l[4], l[5], r[0], r[1], r[2], r[3], r[4], r[5]);
  ++sequence;
}
