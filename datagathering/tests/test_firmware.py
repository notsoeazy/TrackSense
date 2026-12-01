"""Exercise the actual sensor-read function on a host with a simulated I2C bus."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


@unittest.skipUnless(shutil.which('g++'), 'Host firmware check requires g++')
class FirmwareTests(unittest.TestCase):
    def test_sleep_reset_read_failures_and_signed_dual_bus_data(self):
        sketch = (Path(__file__).parents[1] /
                  'firmware/TrackSenseCapture/TrackSenseCapture.ino').read_text()
        read_function = sketch[sketch.index('bool readIMU('):sketch.index('void setup(')]
        harness = r'''
#include <cassert>
#include <cstdint>
#include <cstddef>
#include <cstring>
#include <cstdio>
struct TwoWire { uint8_t power[2] = {}; bool failed = false; uint8_t data[12] = {}; };
int64_t clock_us = 1234;
bool scheduling = false;
int64_t esp_timer_get_time() { return clock_us; }
bool readRegs(TwoWire& bus, uint8_t address, uint8_t reg, uint8_t* data, size_t count) {
  assert(address == 0x68 || address == 0x69);
  if (bus.failed) return false;
  assert((reg == 0x06 && count == 2) || (reg == 0x2D && count == 12));
  std::memcpy(data, reg == 0x06 ? bus.power : bus.data, count);
  if (scheduling) clock_us += ((3+count)*9*1000000+399999)/400000;
  return true;
}
constexpr uint32_t POLL_HZ = 375;
constexpr int portTICK_PERIOD_MS = 1, pdTRUE = 1;
constexpr size_t LINE_SIZE = 384;
constexpr uint8_t LEFT_ADDRESS = 0x68, RIGHT_ADDRESS = 0x69;
struct Line { char text[LINE_SIZE]; };
TwoWire Wire, rightBus;
int output = 0, pending = 0, sent = 0, drops = 0, yields = 0;
struct Finished {};
void delayMicroseconds(uint32_t us) { clock_us += us; }
void vTaskDelay(int ticks) {
  clock_us += ticks*1000; ++yields;
  // Model the lower-priority loop's bounded queue drain on each yield.
  pending = pending > 16 ? pending-16 : 0;
  if (clock_us >= 1000000) throw Finished{};
}
int xQueueSend(int, Line* line, int) {
  unsigned long long seq, dropped, missed; long long lt, rt, done; int lok, rok;
  assert(std::sscanf(line->text, "I,%llu,%lld,%lld,%lld,%d,%d,%llu,%llu",
                    &seq, &lt, &rt, &done, &lok, &rok, &dropped, &missed) == 8);
  assert(lok && rok && lt <= rt && rt <= done && !dropped && !missed);
  if (pending == 128) { ++drops; return 0; }
  ++pending; ++sent; return pdTRUE;
}
'''
        checks = r'''
int main() {
  TwoWire left, right; int16_t values[6] = {}; int64_t tick = 0;
  left.data[0] = 0xFF; left.data[1] = 0xFE;
  right.data[0] = 0x01; right.data[1] = 0x23;
  assert(readIMU(left, 0x68, values, tick) && values[0] == -2 && tick == 1234);
  assert(readIMU(right, 0x69, values, tick) && values[0] == 291);
  for (uint8_t power : {0x41, 0x81, 0x07}) {
    left.power[0] = power;
    assert(!readIMU(left, 0x68, values, tick));
  }
  left.power[0] = 0x21;
  assert(readIMU(left, 0x68, values, tick));
  left.power[0] = 1; left.power[1] = 0x01;
  assert(!readIMU(left, 0x68, values, tick));
  left.power[1] = 0; left.failed = true;
  assert(!readIMU(left, 0x68, values, tick));
  // Zero samples alone are not rejected: an awake sensor can experience freefall.
  TwoWire zero;
  assert(readIMU(zero, 0x68, values, tick) && values[0] == 0);
  scheduling = true; clock_us = 0;
  try { acquire(nullptr); } catch (Finished&) {}
  assert(sent >= 374 && sent <= 376 && drops == 0 && yields >= 300);
}
'''
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp)/'read.cpp'
            source.write_text('#include <initializer_list>\n'+harness+read_function+checks)
            executable = Path(tmp)/'read-test'
            subprocess.run(['g++', '-std=c++11', '-Wall', '-Wextra', '-Werror',
                            str(source), '-o', str(executable)], check=True, capture_output=True)
            subprocess.run([str(executable)], check=True, capture_output=True)
