// Host model: register banks, asynchronous FIFO producers, UART and RTOS queue.
#include <algorithm>
#include <cassert>
#include <cctype>
#include <cstdarg>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <deque>
#include <string>
#include <vector>
using std::size_t;
int64_t clock_us = 0;
int64_t esp_timer_get_time() { return clock_us; }
uint32_t esp_random() { return 123; }
void delay(int ms) { clock_us += ms*1000; }
struct TwoWire {
  uint8_t bank = 0, reg = 0;
  uint8_t regs[4][128] = {};
  std::vector<uint8_t> tx;
  std::deque<uint8_t> rx, fifo;
  bool failed = false, shortFIFO = false, corruptDivider = false;
  int64_t next = 0;
  int period = 2667, produced = 0, txOverheadUs = 0, timeoutMs = 0;
  bool running = false;
  explicit TwoWire(int = 0) { regs[0][6] = 1; regs[0][0] = 0xE1; }
  bool begin(int, int, uint32_t) { return true; }
  void setTimeOut(int ms) { timeoutMs = ms; }
  bool setClock(uint32_t hz) { assert(hz == 400000); return true; }
  void beginTransmission(uint8_t address) { assert(address==0x68 || address==0x69); tx.clear(); }
  size_t write(uint8_t v) { tx.push_back(v); return 1; }
  void produce() {
    while (running && clock_us >= next) {
      ++produced;
      for (int i=0; i<6; ++i) {
        int16_t value = i==0 ? -produced : i==2 ? 1024 : produced+i;
        fifo.push_back(uint16_t(value)>>8); fifo.push_back(value & 255);
      }
      if (fifo.size() > 512) { regs[0][0x1B] = 1; running = false; }
      next += period;
    }
  }
  int endTransmission(bool = true) {
    if (failed) return 4;
    assert(!tx.empty()); reg=tx[0];
    if (tx.size()==2) {
      if (reg==0x7F) bank=tx[1]>>4;
      else {
        regs[bank][reg]=tx[1];
        if (bank==2 && reg==0 && corruptDivider) regs[bank][reg]=0;
        if (bank==0 && reg==0x68 && tx[1]) fifo.clear();
        if (bank==0 && reg==0x67) {
          running=tx[1]==0x1E; next=clock_us+period;
        }
      }
    }
    return 0;
  }
  size_t requestFrom(uint8_t, size_t n) {
    produce(); rx.clear();
    if (failed) return 0;
    if (reg==0x72) {
      size_t take = shortFIFO ? 5 : n;
      assert(fifo.size() >= take);
      for (size_t i=0; i<take; ++i) { rx.push_back(fifo.front()); fifo.pop_front(); }
    } else {
      if (bank==0 && reg==0x70) {
        regs[0][0x70]=fifo.size()>>8; regs[0][0x71]=fifo.size() & 255;
      }
      for (size_t i=0; i<n; ++i) rx.push_back(regs[bank][reg+i]);
      if (bank==0 && reg==0x1B) regs[0][0x1B]=0;
    }
    clock_us += txOverheadUs + ((3+n)*9*1000000+399999)/400000;
    return rx.size();
  }
  int available() { return rx.size(); }
  int read() { assert(!rx.empty()); int v=rx.front(); rx.pop_front(); return v; }
} Wire;
typedef enum {
  ICM20649_ACCEL_RANGE_4_G = 0,
  ICM20649_ACCEL_RANGE_8_G = 1,
  ICM20649_ACCEL_RANGE_16_G = 2,
  ICM20649_ACCEL_RANGE_30_G = 3,
} icm20649_accel_range_t;
typedef enum {
  ICM20649_GYRO_RANGE_500_DPS = 0,
  ICM20649_GYRO_RANGE_1000_DPS = 1,
  ICM20649_GYRO_RANGE_2000_DPS = 2,
  ICM20649_GYRO_RANGE_4000_DPS = 3,
} icm20649_gyro_range_t;
typedef enum {
  ICM20X_ACCEL_FREQ_246_0_HZ = 1,
  ICM20X_ACCEL_FREQ_111_4_HZ = 2,
  ICM20X_ACCEL_FREQ_50_4_HZ = 3,
  ICM20X_ACCEL_FREQ_23_9_HZ = 4,
  ICM20X_ACCEL_FREQ_11_5_HZ = 5,
  ICM20X_ACCEL_FREQ_5_7_HZ = 6,
  ICM20X_ACCEL_FREQ_473_HZ = 7,
} icm20x_accel_cutoff_t;
struct Adafruit_ICM20649 {
  TwoWire* bus = nullptr;
  bool begin_I2C(uint8_t, TwoWire* b) { bus=b; return !b->failed; }
  void setAccelRange(icm20649_accel_range_t r) { bus->regs[2][0x14]=(static_cast<int>(r)<<1); }
  void setGyroRange(icm20649_gyro_range_t r) { bus->regs[2][1]=(static_cast<int>(r)<<1); }
  void setAccelRateDivisor(int v) { bus->regs[2][0x10]=v>>8; bus->regs[2][0x11]=v&255; }
  void setGyroRateDivisor(int v) { bus->regs[2][0]=bus->corruptDivider ? 0 : v; }
  bool enableAccelDLPF(bool enabled, icm20x_accel_cutoff_t cfg) {
    bus->regs[2][0x14] |= (static_cast<int>(cfg)<<3)|enabled; return true;
  }
};
struct Console {
  std::string tx, rx;
  void begin(uint32_t) {}
  int available() { return rx.size(); }
  int read() { char c=rx[0]; rx.erase(0,1); return uint8_t(c); }
  void printf(const char* fmt, ...) {
    char line[2048]; va_list args; va_start(args,fmt);
    vsnprintf(line,sizeof(line),fmt,args); va_end(args); tx+=line;
  }
  void print(const char* s) { tx+=s; }
} Serial;
// No GPS write/updateBaudRate API: any startup configuration fails compilation.
struct HardwareSerial {
  std::string rx;
  uint32_t baud = 0;
  explicit HardwareSerial(int) {}
  size_t setRxBufferSize(size_t v) { return v; }
  void begin(uint32_t b, int, int, int) { baud=b; }
  int available() { return rx.size(); }
  int read() { char c=rx[0]; rx.erase(0,1); return uint8_t(c); }
};
constexpr int SERIAL_8N1=0, pdTRUE=1, pdPASS=1, portTICK_PERIOD_MS=1;
using QueueHandle_t = int;
std::deque<std::string> queue;
std::vector<std::string> captured;
bool rejectNext = false;
int xQueueCreate(int, size_t) { return 1; }
int xTaskCreatePinnedToCore(void (*)(void*), const char*, int, void*, int, void*, int) { return pdPASS; }
int xQueueSend(int, const void* item, int) {
  captured.emplace_back(static_cast<const char*>(item));
  if (rejectNext) { rejectNext=false; return 0; }
  queue.emplace_back(static_cast<const char*>(item)); return 1;
}
int xQueueReceive(int, void* item, int) {
  if (queue.empty()) return 0;
  std::strcpy(static_cast<char*>(item), queue.front().c_str()); queue.pop_front(); return 1;
}
struct Finished {};
int64_t endTime=0, stallAt=0;
int stallUs=0, delayCalls=0;
void vTaskDelay(int ticks) {
  ++delayCalls;
  clock_us+=ticks*1000;
  queue.clear();
  if (stallAt && clock_us>=stallAt) { clock_us+=stallUs; stallAt=0; }
  if (clock_us>=endTime) throw Finished{};
}
