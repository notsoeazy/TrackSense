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
// 1. USER CONFIGURATION — ESP32-S3-N16R8 + Dual QwiicBus + NEO-M8N
// =============================================================================
// USB-UART bridge: 921600 baud. See README for native USB CDC settings.
constexpr uint32_t HOST_BAUD = 921600;
constexpr uint32_t I2C_HZ = 400000;
constexpr uint16_t I2C_TIMEOUT_MS = 10;

constexpr int LEFT_SDA_PIN = 8;
constexpr int LEFT_SCL_PIN = 9;
constexpr uint8_t LEFT_ADDRESS = 0x68;  // AD0 low (default)

constexpr int RIGHT_SDA_PIN = 10;
constexpr int RIGHT_SCL_PIN = 11;
constexpr uint8_t RIGHT_ADDRESS = 0x68;  // AD0 low (default; independent I2C1 bus)

constexpr int GNSS_UART = 2;
constexpr int GNSS_RX_PIN = 18;  // ESP32 RX <- NEO-M8N TX
constexpr int GNSS_TX_PIN = 17;  // ESP32 TX -> NEO-M8N RX
constexpr uint32_t GNSS_BAUD = 38400;
constexpr uint8_t GNSS_TARGET_HZ = 5;

// -----------------------------------------------------------------------------
// ICM-20649 Sensor & Filter Presets (TDK InvenSense DS-000192)
// Change ONLY these 4 variables to adjust ranges, DLPF cutoff, or sample rate.
// Register values, Bank-2 read-back checks, and host JSON metadata update
// automatically at compile time.
// -----------------------------------------------------------------------------
// Accel FSR:   0 = ±4g (8192 LSB/g), 1 = ±8g (4096), 2 = ±16g (2048),
//              3 = ±30g (1024, default)
constexpr uint8_t IMU_ACCEL_RANGE_SEL = 3;

// Gyro FSR:    0 = ±500 dps (65.5 LSB/dps), 1 = ±1000 dps (32.8),
//              2 = ±2000 dps (16.4, default), 3 = ±4000 dps (8.2)
constexpr uint8_t IMU_GYRO_RANGE_SEL = 2;

// Hardware DLPF Preset (DLPFCFG[2:0], FCHOICE = 1):
//   0 = 246.0 / 196.6 Hz   1 = 246.0 / 151.8 Hz   2 = 111.4 / 119.5 Hz
//   3 =  50.4 /  51.2 Hz (default — recommended anti-aliasing for 375 Hz)
//   4 =  23.9 /  23.9 Hz (tighter fallback if heavy 30–150 Hz noise observed)
//   5 =  11.5 /  11.6 Hz   6 =   5.7 /   5.7 Hz
constexpr uint8_t IMU_DLPF_PRESET = 3;

// Sample Rate Divider (Bank 2 ACCEL_SMPLRT_DIV & GYRO_SMPLRT_DIV):
//   DS-000192 v1.1 Tables 15 & 17 nominal ODR = 1125 / (1 + div) Hz for both
//   accel and gyro when DLPF is enabled (verify actual oscillator rate on
//   hardware). Supported range: 2..255 (<= 375.0 Hz nominal). Dividers 0
//   (1125 Hz) and 1 (562.5 Hz) are rejected at compile time because single-frame
//   dual-IMU I2C reads (~1.95 ms/pair at 400 kHz) cap drain rate near ~512 Hz.
constexpr uint8_t IMU_RATE_DIVIDER = 2;

// =============================================================================
// 2. ICM-20649 DATASHEET REGISTER MAP & DERIVED CONSTANTS (DS-000192)
// =============================================================================
constexpr uint8_t MIN_SUPPORTED_RATE_DIVIDER = 2;
static_assert(IMU_ACCEL_RANGE_SEL <= 3, "IMU_ACCEL_RANGE_SEL must be 0..3");
static_assert(IMU_GYRO_RANGE_SEL <= 3, "IMU_GYRO_RANGE_SEL must be 0..3");
static_assert(IMU_DLPF_PRESET <= 6, "IMU_DLPF_PRESET must be 0..6");
static_assert(
    IMU_RATE_DIVIDER >= MIN_SUPPORTED_RATE_DIVIDER,
    "IMU_RATE_DIVIDER < 2 exceeds the dual-IMU single-frame I2C drain ceiling "
    "and will overflow the FIFO; redesign acquire() for multi-frame bursts "
    "before using divider 0 or 1");
static_assert(portTICK_PERIOD_MS == 1,
              "FIFO service requires a 1 ms RTOS tick");

namespace icm20649 {

// Bank selector register (common to all banks)
constexpr uint8_t REG_BANK_SEL = 0x7F;
constexpr uint8_t BANK_0 = 0x00;
constexpr uint8_t BANK_2 = 0x20;

// User Bank 0 registers
constexpr uint8_t B0_WHO_AM_I = 0x00;      // Expected: 0xE1 (ICM-20649)
constexpr uint8_t B0_USER_CTRL = 0x03;     // Bit 6: FIFO_EN
constexpr uint8_t B0_PWR_MGMT_1 = 0x06;    // [7:5] RST/SLEEP/LP, [2:0] CLKSEL
constexpr uint8_t B0_PWR_MGMT_2 = 0x07;    // [5:0] Disable accel/gyro axes
constexpr uint8_t B0_INT_ENABLE_2 = 0x12;  // Bit 0: FIFO_OVERFLOW_EN
constexpr uint8_t B0_INT_STATUS_2 = 0x1B;  // [4:0] FIFO_OVERFLOW_INT
constexpr uint8_t B0_FIFO_EN_1 = 0x66;     // External I2C slave FIFO enables
constexpr uint8_t B0_FIFO_EN_2 = 0x67;     // [4:1] Accel + Gyro XYZ, [0] Temp
constexpr uint8_t B0_FIFO_RST = 0x68;      // [4:0] Assert then release reset
constexpr uint8_t B0_FIFO_MODE = 0x69;     // [4:0] 1 = snapshot (stop on full)
constexpr uint8_t B0_FIFO_COUNTH = 0x70;   // 13-bit FIFO byte count (big-endian)
constexpr uint8_t B0_FIFO_R_W = 0x72;      // FIFO data read port
constexpr uint8_t B0_FIFO_CFG = 0x76;      // 0x00 = single FIFO

// User Bank 2 registers
constexpr uint8_t B2_GYRO_SMPLRT_DIV = 0x00;
constexpr uint8_t B2_GYRO_CONFIG_1 = 0x01;   // [5:3] DLPFCFG, [2:1] FS, [0] EN
constexpr uint8_t B2_ODR_ALIGN_EN = 0x09;    // Bit 0: align accel/gyro ODR
constexpr uint8_t B2_ACCEL_SMPLRT_DIV_1 = 0x10;
constexpr uint8_t B2_ACCEL_SMPLRT_DIV_2 = 0x11;
constexpr uint8_t B2_ACCEL_CONFIG = 0x14;    // [5:3] DLPFCFG, [2:1] FS, [0] EN

// Expected values & bitmasks
constexpr uint8_t WHO_AM_I_EXPECTED = 0xE1;
constexpr uint8_t USER_CTRL_FIFO_EN = 0x40;
constexpr uint8_t PWR_MGMT_1_FAULT_MASK = 0xE0;  // RESET | SLEEP | LP_EN
constexpr uint8_t PWR_MGMT_1_CLKSEL_AUTO = 0x01;
constexpr uint8_t PWR_MGMT_2_AXES_MASK = 0x3F;   // 0 = all 6 axes active
constexpr uint8_t FIFO_EN_ACCEL_GYRO = 0x1E;     // 12 B/sample: AX..GZ, no temp
constexpr uint8_t FIFO_SNAPSHOT_MODE = 0x1F;
constexpr uint8_t FIFO_RESET_ALL = 0x1F;
constexpr uint8_t FIFO_OVERFLOW_MASK = 0x1F;
constexpr uint8_t CONFIG_VERIFY_MASK = 0x3F;     // Bits [5:0]
constexpr size_t FIFO_FRAME_BYTES = 12;

// Compile-time lookup tables from DS-000192 Tables 1, 2, 15, 17
constexpr uint16_t ACCEL_LSB_TABLE[4] = {8192, 4096, 2048, 1024};
constexpr double GYRO_LSB_TABLE[4] = {65.5, 32.8, 16.4, 8.2};
constexpr double ACCEL_DLPF_HZ_TABLE[7] = {246.0, 246.0, 111.4, 50.4,
                                           23.9,  11.5,  5.7};
constexpr double GYRO_DLPF_HZ_TABLE[7] = {196.6, 151.8, 119.5, 51.2,
                                          23.9,  11.6,  5.7};

// Derived active configuration values
constexpr uint8_t EXPECTED_GYRO_CONFIG_1 =
    static_cast<uint8_t>((IMU_DLPF_PRESET << 3) | (IMU_GYRO_RANGE_SEL << 1) |
                         1U);
constexpr uint8_t EXPECTED_ACCEL_CONFIG =
    static_cast<uint8_t>((IMU_DLPF_PRESET << 3) | (IMU_ACCEL_RANGE_SEL << 1) |
                         1U);
constexpr uint16_t ACCEL_LSB_PER_G = ACCEL_LSB_TABLE[IMU_ACCEL_RANGE_SEL];
constexpr double GYRO_LSB_PER_DPS = GYRO_LSB_TABLE[IMU_GYRO_RANGE_SEL];
constexpr double ACCEL_DLPF_HZ = ACCEL_DLPF_HZ_TABLE[IMU_DLPF_PRESET];
constexpr double GYRO_DLPF_HZ = GYRO_DLPF_HZ_TABLE[IMU_DLPF_PRESET];
// DS-000192 v1.1 Tables 15 & 17 nominal ODRs (actual clock rate varies by unit
// and must be verified on hardware).
constexpr uint32_t NOMINAL_POLL_HZ = 1125U / (1U + IMU_RATE_DIVIDER);
constexpr double ACCEL_ODR_HZ = 1125.0 / (1.0 + IMU_RATE_DIVIDER);
constexpr double GYRO_ODR_HZ = 1125.0 / (1.0 + IMU_RATE_DIVIDER);

}  // namespace icm20649

// =============================================================================
// 3. RUNTIME STATE & CHECKED I2C HELPERS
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

bool selectBank(TwoWire& bus, uint8_t address, uint8_t bank) {
  return writeReg(bus, address, icm20649::REG_BANK_SEL, bank);
}

// =============================================================================
// 4. IMU CONFIGURATION, VERIFICATION & FIFO CONTROL
// =============================================================================
bool configureSensorCore(Adafruit_ICM20649& imu, uint8_t address,
                         TwoWire& bus) {
  using namespace icm20649;
  if (!imu.begin_I2C(address, &bus)) return false;

  // Verify WHO_AM_I = 0xE1 (ICM-20649); Adafruit_ICM20X also accepts ICM-20948.
  uint8_t identity = 0;
  if (!selectBank(bus, address, BANK_0) ||
      !readRegs(bus, address, B0_WHO_AM_I, &identity, 1) ||
      identity != WHO_AM_I_EXPECTED)
    return false;

  imu.setAccelRange(static_cast<icm20649_accel_range_t>(IMU_ACCEL_RANGE_SEL));
  imu.setGyroRange(static_cast<icm20649_gyro_range_t>(IMU_GYRO_RANGE_SEL));

  // DS-000192: enable ODR_ALIGN_EN before writing SMPLRT_DIV registers.
  if (!selectBank(bus, address, BANK_2) ||
      !writeReg(bus, address, B2_ODR_ALIGN_EN, 1))
    return false;
  imu.setAccelRateDivisor(IMU_RATE_DIVIDER);
  imu.setGyroRateDivisor(IMU_RATE_DIVIDER);

  // Adafruit_ICM20X 2.0.7's enableGyrolDLPF() writes B2_ACCEL_CONFIG instead
  // of B2_GYRO_CONFIG_1; write B2_GYRO_CONFIG_1 directly to avoid that bug.
  if (!imu.enableAccelDLPF(
          true, static_cast<icm20x_accel_cutoff_t>(IMU_DLPF_PRESET)) ||
      !selectBank(bus, address, BANK_2) ||
      !writeReg(bus, address, B2_GYRO_CONFIG_1, EXPECTED_GYRO_CONFIG_1))
    return false;

  // Read back Bank-2 registers and verify exact configuration before accepting.
  uint8_t gyro[2] = {}, accel[5] = {}, align = 0;
  if (!selectBank(bus, address, BANK_2) ||
      !readRegs(bus, address, B2_GYRO_SMPLRT_DIV, gyro, sizeof(gyro)) ||
      !readRegs(bus, address, B2_ACCEL_SMPLRT_DIV_1, accel, sizeof(accel)) ||
      !readRegs(bus, address, B2_ODR_ALIGN_EN, &align, 1))
    return false;

  const bool good =
      gyro[0] == IMU_RATE_DIVIDER &&
      (gyro[1] & CONFIG_VERIFY_MASK) == EXPECTED_GYRO_CONFIG_1 &&
      accel[0] == 0 && accel[1] == IMU_RATE_DIVIDER &&
      (accel[4] & CONFIG_VERIFY_MASK) == EXPECTED_ACCEL_CONFIG &&
      (align & 1U) == 1U;
  return selectBank(bus, address, BANK_0) && good;
}

bool configureFIFO(TwoWire& bus, uint8_t address) {
  using namespace icm20649;
  // Single FIFO, accel XYZ then gyro XYZ; snapshot mode stops at full rather
  // than silently overwriting history. Assumes Bank 0 is selected.
  if (!writeReg(bus, address, B0_FIFO_EN_1, 0) ||
      !writeReg(bus, address, B0_FIFO_EN_2, 0) ||
      !writeReg(bus, address, B0_FIFO_CFG, 0) ||
      !writeReg(bus, address, B0_FIFO_MODE, FIFO_SNAPSHOT_MODE) ||
      !writeReg(bus, address, B0_FIFO_RST, FIFO_RESET_ALL) ||
      !writeReg(bus, address, B0_FIFO_RST, 0) ||
      !writeReg(bus, address, B0_INT_ENABLE_2, 1) ||
      !writeReg(bus, address, B0_USER_CTRL, USER_CTRL_FIFO_EN) ||
      !writeReg(bus, address, B0_FIFO_EN_2, FIFO_EN_ACCEL_GYRO))
    return false;

  uint8_t control = 0, fifo[4] = {}, cfg = 0;
  return readRegs(bus, address, B0_USER_CTRL, &control, 1) &&
         control == USER_CTRL_FIFO_EN &&
         readRegs(bus, address, B0_FIFO_EN_1, fifo, sizeof(fifo)) &&
         fifo[0] == 0 && fifo[1] == FIFO_EN_ACCEL_GYRO && fifo[2] == 0 &&
         fifo[3] == FIFO_SNAPSHOT_MODE &&
         readRegs(bus, address, B0_FIFO_CFG, &cfg, 1) && cfg == 0;
}

bool configure(Adafruit_ICM20649& imu, uint8_t address, TwoWire& bus) {
  return configureSensorCore(imu, address, bus) && configureFIFO(bus, address);
}

bool restartFIFO(TwoWire& bus, uint8_t address) {
  using namespace icm20649;
  uint8_t discarded = 0;
  return writeReg(bus, address, B0_FIFO_EN_2, 0) &&
         writeReg(bus, address, B0_FIFO_RST, FIFO_RESET_ALL) &&
         writeReg(bus, address, B0_FIFO_RST, 0) &&
         readRegs(bus, address, B0_INT_STATUS_2, &discarded, 1) &&
         writeReg(bus, address, B0_FIFO_EN_2, FIFO_EN_ACCEL_GYRO);
}

// =============================================================================
// 5. HOST TELEMETRY & REAL-TIME ACQUISITION TASK (CORE 1)
// =============================================================================
void sendInfo() {
  using namespace icm20649;
  Serial.printf(
      "B,{\"schema\":2,\"firmware\":\"tracksense-capture-2\","
      "\"boot_id\":\"%08lx\",\"sensors_ready\":%s,"
      "\"gnss_mode\":\"preconfigured-receive-only\",\"imu_mode\":\"independent-"
      "fifo\","
      "\"poll_hz\":%lu,\"i2c_hz\":%lu,\"gnss_baud\":%lu,"
      "\"left_address\":%u,\"right_address\":%u,"
      "\"gnss_target_hz\":%u,\"accel_lsb_per_g\":%u,"
      "\"gyro_lsb_per_dps\":%.1f,\"accel_odr_hz\":%.1f,"
      "\"gyro_odr_hz\":%.1f,\"rate_divider\":%u,\"dlpf_preset\":%u,"
      "\"accel_dlpf_hz\":%.1f,\"gyro_dlpf_hz\":%.1f}\n",
      static_cast<unsigned long>(bootId), sensorsReady ? "true" : "false",
      static_cast<unsigned long>(NOMINAL_POLL_HZ),
      static_cast<unsigned long>(I2C_HZ), static_cast<unsigned long>(GNSS_BAUD),
      static_cast<unsigned>(LEFT_ADDRESS), static_cast<unsigned>(RIGHT_ADDRESS),
      static_cast<unsigned>(GNSS_TARGET_HZ),
      static_cast<unsigned>(ACCEL_LSB_PER_G), GYRO_LSB_PER_DPS, ACCEL_ODR_HZ,
      GYRO_ODR_HZ, static_cast<unsigned>(IMU_RATE_DIVIDER),
      static_cast<unsigned>(IMU_DLPF_PRESET), ACCEL_DLPF_HZ, GYRO_DLPF_HZ);
}

// -1: fault (stop this channel), 0: FIFO empty, 1: one new six-axis sample.
// Invariant: Bank 0 remains selected throughout runtime.
int readIMU(TwoWire& bus, uint8_t address, int16_t values[6],
            int64_t& timestamp, uint16_t& fifoBytes) {
  using namespace icm20649;
  timestamp = esp_timer_get_time();
  fifoBytes = 0;
  uint8_t power[2] = {}, overflow = 0, count[2] = {};
  if (!readRegs(bus, address, B0_PWR_MGMT_1, power, sizeof(power)) ||
      (power[0] & PWR_MGMT_1_FAULT_MASK) != 0 ||
      (power[0] & 0x07U) != PWR_MGMT_1_CLKSEL_AUTO ||
      (power[1] & PWR_MGMT_2_AXES_MASK) != 0 ||
      !readRegs(bus, address, B0_INT_STATUS_2, &overflow, 1) ||
      (overflow & FIFO_OVERFLOW_MASK) != 0 ||
      !readRegs(bus, address, B0_FIFO_COUNTH, count, sizeof(count)))
    return -1;

  fifoBytes = static_cast<uint16_t>((static_cast<uint16_t>(count[0] & 0x1FU)
                                     << 8) |
                                    count[1]);
  if (fifoBytes < FIFO_FRAME_BYTES) return 0;

  uint8_t bytes[FIFO_FRAME_BYTES] = {};
  // Any short FIFO read loses byte alignment: fail closed until reboot.
  timestamp = esp_timer_get_time();
  if (!readRegs(bus, address, B0_FIFO_R_W, bytes, sizeof(bytes))) return -1;
  for (int i = 0; i < 6; ++i) {
    values[i] = static_cast<int16_t>(
        (static_cast<uint16_t>(bytes[2 * i]) << 8) | bytes[2 * i + 1]);
  }
  return 1;
}

void acquire(void*) {
  using namespace icm20649;
  constexpr uint8_t MAX_BACKLOG_BURST = 8;
  uint64_t sequence = 0, faults = 0, dropped = 0;
  uint8_t burst = 0;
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
    // Yield 1 ms only once both active FIFOs are caught up (lb/rb were sampled
    // before popping 1 frame, so < 2 frames means <= 11 bytes remain), or after
    // a bounded backlog burst so Core 1 IDLE/loop tasks never starve.
    const bool hasBacklog =
        (leftActive && lb >= 2 * FIFO_FRAME_BYTES) ||
        (rightActive && rb >= 2 * FIFO_FRAME_BYTES);
    if (hasBacklog && ++burst < MAX_BACKLOG_BURST) continue;
    burst = 0;
    vTaskDelay(1);
  }
}

// =============================================================================
// 6. SETUP & HOST / GNSS PASS-THROUGH LOOP (CORE 0)
// =============================================================================
void setup() {
  Serial.begin(HOST_BAUD);
  bootId = esp_random();
  bool leftBusReady = Wire.begin(LEFT_SDA_PIN, LEFT_SCL_PIN, I2C_HZ);
  Wire.setTimeOut(I2C_TIMEOUT_MS);
  bool rightBusReady = rightBus.begin(RIGHT_SDA_PIN, RIGHT_SCL_PIN, I2C_HZ);
  rightBus.setTimeOut(I2C_TIMEOUT_MS);
  gpsSerial.setRxBufferSize(4096);
  gpsSerial.begin(GNSS_BAUD, SERIAL_8N1, GNSS_RX_PIN, GNSS_TX_PIN);

  leftReady = leftBusReady && configure(leftIMU, LEFT_ADDRESS, Wire);
  rightReady = rightBusReady && configure(rightIMU, RIGHT_ADDRESS, rightBus);
  // Re-assert 400 kHz after Adafruit_I2CDevice::begin() calls Wire.begin().
  leftReady = Wire.setClock(I2C_HZ) && leftReady;
  rightReady = rightBus.setClock(I2C_HZ) && rightReady;
  if (leftReady) leftReady = restartFIFO(Wire, LEFT_ADDRESS);
  if (rightReady) rightReady = restartFIFO(rightBus, RIGHT_ADDRESS);

  // Stream available sensors; per-row status marks any missing channel.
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
      if (!commandOverflow && strcmp(command, "INFO") == 0) {
        sendInfo();
      } else if (!commandOverflow && strncmp(command, "MARK ", 5) == 0) {
        bool valid = commandLength > 5;
        for (size_t i = 5; i < commandLength; ++i)
          valid &= isalnum((unsigned char)command[i]) || command[i] == '-';
        if (valid) {
          Serial.printf("M,%s,%lld\n", command + 5,
                        (long long)esp_timer_get_time());
        }
      }
      commandLength = 0;
      commandOverflow = false;
    } else if (commandLength < sizeof(command) - 1) {
      command[commandLength++] = c;
    } else {
      commandOverflow = true;
    }
  }

  while (gpsSerial.available()) {
    char c = gpsSerial.read();
    if (c == '\r') continue;
    if (c == '\n') {
      nmea[nmeaLength] = 0;
      if (!nmeaOverflow && nmeaLength && nmea[0] == '$') {
        Serial.printf("N,%lld,%s\n", (long long)esp_timer_get_time(), nmea);
      } else {
        Serial.printf("E,%lld,nmea_invalid_or_overflow\n",
                      (long long)esp_timer_get_time());
      }
      nmeaLength = 0;
      nmeaOverflow = false;
    } else if (nmeaLength < sizeof(nmea) - 1) {
      nmea[nmeaLength++] = c;
    } else {
      nmeaOverflow = true;
    }
  }

  Line line;
  // Bound each drain so GNSS and annotation commands get serviced regularly.
  for (int i = 0; output && i < 16 && xQueueReceive(output, &line, 0) == pdTRUE;
       ++i) {
    Serial.print(line.text);
  }
  delay(1);
}
