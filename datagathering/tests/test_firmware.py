"""Compile and exercise the actual sketch against modeled peripherals; no hardware I/O."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


@unittest.skipUnless(shutil.which('g++'), 'Host firmware check requires g++')
class FirmwareTests(unittest.TestCase):
    def test_register_configuration_fifo_stream_faults_and_receive_only_gps(self):
        root = Path(__file__).parents[1]
        sketch = (root/'firmware/TrackSenseCapture/TrackSenseCapture.ino').read_text()
        sketch = '\n'.join(line for line in sketch.splitlines() if not line.startswith('#include'))
        harness = (root/'tests/firmware_harness.cpp').read_text()
        checks = r'''
int main() {
  setup();
  assert(sensorsReady && gpsSerial.baud==38400);
  for (TwoWire* b : {&Wire, &rightBus}) {
    assert(b->regs[2][0]==2 && b->regs[2][0x10]==0 && b->regs[2][0x11]==2);
    assert(b->regs[2][1]==0x1D && b->regs[2][0x14]==0x1F && b->regs[2][9]==1);
    assert(b->regs[0][0x67]==0x1E && b->regs[0][3]==0x40);
  }
  TwoWire bad; bad.corruptDivider=true;
  Adafruit_ICM20649 imu;
  assert(!configure(imu,0x68,bad));
  TwoWire wrong; wrong.regs[0][0]=0xEA;
  assert(!configure(imu,0x68,wrong));
  // Startup info exposes nominal rates and never claims GPS configuration verified.
  assert(Serial.tx.find("\"left_address\":104")!=std::string::npos);
  assert(Serial.tx.find("\"right_address\":104")!=std::string::npos);
  assert(Serial.tx.find("\"rate_divider\":2")!=std::string::npos);
  assert(Serial.tx.find("\"dlpf_preset\":3")!=std::string::npos);
  assert(Serial.tx.find("\"accel_dlpf_hz\":50.4")!=std::string::npos);
  assert(Serial.tx.find("\"gyro_dlpf_hz\":51.2")!=std::string::npos);
  assert(Serial.tx.find("\"accel_odr_hz\":375.0")!=std::string::npos);
  assert(Serial.tx.find("\"gyro_odr_hz\":375.0")!=std::string::npos);
  assert(Serial.tx.find("gnss_configured")==std::string::npos);
  Serial.tx.clear(); gpsSerial.rx="$GNRMC,example*00\r\n"; loop();
  assert(Serial.tx.find(",$GNRMC,example*00\n")!=std::string::npos);
  Serial.tx.clear(); gpsSerial.rx=std::string(180,'x')+"\n$GPGGA,recovered*00\n"; loop();
  assert(Serial.tx.find("nmea_invalid_or_overflow")!=std::string::npos);
  assert(Serial.tx.find("$GPGGA,recovered*00")!=std::string::npos);
  Serial.tx.clear(); Serial.rx="INFO\nMARK pothole-1\nMARK invalid!\n"; loop();
  assert(Serial.tx.find("M,pothole-1,")!=std::string::npos);
  assert(Serial.tx.find("M,invalid!")==std::string::npos);

  for (int mode : {0,1,2,3,4}) {
    Wire=TwoWire(); rightBus=TwoWire(); clock_us=0;
    rightBus.period=2703; // Independent slower sensor: no forced index pairing.
    assert(configure(leftIMU,LEFT_ADDRESS,Wire) && configure(rightIMU,RIGHT_ADDRESS,rightBus));
    assert(restartFIFO(Wire,LEFT_ADDRESS) && restartFIFO(rightBus,RIGHT_ADDRESS));
    leftReady=mode!=1; rightReady=mode!=2;
    if (!leftReady) Wire.running=false;
    if (!rightReady) rightBus.running=false;
    captured.clear(); queue.clear();
    endTime=clock_us+2000000;
    stallAt=mode>=3 ? clock_us+300000 : 0;
    stallUs=mode==3 ? 50000 : 200000;
    rejectNext=mode==0;
    try { acquire(nullptr); } catch (Finished&) {}
    int counts[2]={}, lastValue[2]={}, faultRows=0;
    bool sawEmpty=false, sawDrop=false, sawBacklog=false;
    for (const auto& line : captured) {
      unsigned long long seq,drop,fault; long long lt,rt,done;
      int lok,rok,v[12]; unsigned lb,rb;
      assert(std::sscanf(line.c_str(),
        "I,%llu,%lld,%lld,%lld,%d,%d,%llu,%llu,%d,%d,%d,%d,%d,%d,%d,%d,%d,%d,%d,%d,%u,%u",
        &seq,&lt,&rt,&done,&lok,&rok,&drop,&fault,
        &v[0],&v[1],&v[2],&v[3],&v[4],&v[5],&v[6],&v[7],&v[8],&v[9],&v[10],&v[11],&lb,&rb)==22);
      assert(lt<=rt && rt<=done && (lok || rok));
      int status[]={lok,rok};
      for (int i=0;i<2;++i) {
        if (status[i]==1) {
          assert(v[6*i]==lastValue[i]-1); // Every physical sample once, in order.
          lastValue[i]=v[6*i]; ++counts[i];
          assert(v[6*i+2]==1024);
        }
        if (status[i]<0) ++faultRows;
      }
      sawEmpty |= lok==0 || rok==0; sawDrop |= drop>0; sawBacklog |= lb>=24 || rb>=24;
    }
    if (mode<4) {
      assert(counts[0]==(leftReady ? Wire.produced : 0));
      assert(counts[1]==(rightReady ? rightBus.produced : 0));
      assert(!faultRows && sawEmpty);
      if (mode==0) assert(sawDrop && counts[0]>745 && counts[1]>735);
      if (mode==3) assert(sawBacklog);
    } else assert(faultRows==2 && counts[0]<200 && counts[1]<200);
  }
  TwoWire b; int16_t values[6]; int64_t stamp; uint16_t depth;
  assert(readIMU(b,0x68,values,stamp,depth)==0);
  for (uint8_t power : {0x41,0x81,0x21,0x07,0x00}) {
    b.regs[0][6]=power; assert(readIMU(b,0x68,values,stamp,depth)==-1);
  }
  b.regs[0][6]=1; b.regs[0][7]=1;
  assert(readIMU(b,0x68,values,stamp,depth)==-1);
  b.regs[0][7]=0; b.failed=true;
  assert(readIMU(b,0x68,values,stamp,depth)==-1);
  b.failed=false; b.shortFIFO=true; b.fifo=std::deque<uint8_t>(12,0);
  assert(readIMU(b,0x68,values,stamp,depth)==-1);
}
'''
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp)/'firmware.cpp'
            source.write_text(harness + '\n' + sketch + '\n' + checks)
            executable = Path(tmp)/'firmware-test'
            result = subprocess.run(['g++', '-std=c++11', '-Wall', '-Wextra', '-Werror',
                                     str(source), '-o', str(executable)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            result = subprocess.run([str(executable)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_single_variable_dlpf_and_range_presets_auto_derive(self):
        root = Path(__file__).parents[1]
        sketch = (root/'firmware/TrackSenseCapture/TrackSenseCapture.ino').read_text()
        sketch = '\n'.join(line for line in sketch.splitlines() if not line.startswith('#include'))
        # Switch only the top-level preset variables: DLPF preset 4 (23.9 Hz) + Gyro ±4000 dps (sel 3).
        sketch = sketch.replace('constexpr uint8_t IMU_DLPF_PRESET = 3;',
                                'constexpr uint8_t IMU_DLPF_PRESET = 4;')
        sketch = sketch.replace('constexpr uint8_t IMU_GYRO_RANGE_SEL = 2;',
                                'constexpr uint8_t IMU_GYRO_RANGE_SEL = 3;')
        harness = (root/'tests/firmware_harness.cpp').read_text()
        checks = r'''
int main() {
  setup();
  assert(sensorsReady);
  for (TwoWire* b : {&Wire, &rightBus}) {
    // Preset 4 + Gyro sel 3 => (4<<3)|(3<<1)|1 = 0x27; Preset 4 + Accel sel 3 => 0x27.
    assert(b->regs[2][1]==0x27 && b->regs[2][0x14]==0x27);
  }
  assert(Serial.tx.find("\"dlpf_preset\":4")!=std::string::npos);
  assert(Serial.tx.find("\"accel_dlpf_hz\":23.9")!=std::string::npos);
  assert(Serial.tx.find("\"gyro_dlpf_hz\":23.9")!=std::string::npos);
  assert(Serial.tx.find("\"gyro_lsb_per_dps\":8.2")!=std::string::npos);
}
'''
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp)/'firmware_preset.cpp'
            source.write_text(harness + '\n' + sketch + '\n' + checks)
            executable = Path(tmp)/'firmware-preset-test'
            result = subprocess.run(['g++', '-std=c++11', '-Wall', '-Wextra', '-Werror',
                                     str(source), '-o', str(executable)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            result = subprocess.run([str(executable)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_dual_imu_drains_backlog_under_realistic_i2c_overhead(self):
        root = Path(__file__).parents[1]
        sketch = (root/'firmware/TrackSenseCapture/TrackSenseCapture.ino').read_text()
        sketch = '\n'.join(line for line in sketch.splitlines() if not line.startswith('#include'))
        harness = (root/'tests/firmware_harness.cpp').read_text()
        checks = r'''
int main() {
  setup();
  assert(sensorsReady && Wire.timeoutMs == 10 && rightBus.timeoutMs == 10);
  // Model ~1.99 ms active dual-IMU I2C read time (80 us HAL overhead per read):
  // an unconditional 1 ms vTaskDelay() would run at ~334 Hz (< 375 Hz) and
  // overflow both FIFOs within seconds.
  Wire = TwoWire(); rightBus = TwoWire(); clock_us = 0; delayCalls = 0;
  Wire.txOverheadUs = 80; rightBus.txOverheadUs = 80;
  Wire.period = 2667; rightBus.period = 2640; // Slightly faster right oscillator
  assert(configure(leftIMU, LEFT_ADDRESS, Wire) && configure(rightIMU, RIGHT_ADDRESS, rightBus));
  assert(restartFIFO(Wire, LEFT_ADDRESS) && restartFIFO(rightBus, RIGHT_ADDRESS));
  leftReady = true; rightReady = true;
  captured.clear(); queue.clear();
  endTime = clock_us + 10000000; // 10 simulated seconds
  stallAt = clock_us + 2000000;
  stallUs = 60000; // 60 ms transient stall (~22 frames backlog per IMU)
  try { acquire(nullptr); } catch (Finished&) {}
  int counts[2] = {}, lastValue[2] = {}, faultRows = 0;
  unsigned maxFifo[2] = {};
  for (const auto& line : captured) {
    unsigned long long seq, drop, fault; long long lt, rt, done;
    int lok, rok, v[12]; unsigned lb, rb;
    assert(std::sscanf(line.c_str(),
      "I,%llu,%lld,%lld,%lld,%d,%d,%llu,%llu,%d,%d,%d,%d,%d,%d,%d,%d,%d,%d,%d,%d,%u,%u",
      &seq,&lt,&rt,&done,&lok,&rok,&drop,&fault,
      &v[0],&v[1],&v[2],&v[3],&v[4],&v[5],&v[6],&v[7],&v[8],&v[9],&v[10],&v[11],&lb,&rb) == 22);
    int status[] = {lok, rok};
    for (int i = 0; i < 2; ++i) {
      if (status[i] == 1) {
        assert(v[6*i] == lastValue[i] - 1);
        lastValue[i] = v[6*i]; ++counts[i];
      }
      if (status[i] < 0) ++faultRows;
    }
    if (lb > maxFifo[0]) maxFifo[0] = lb;
    if (rb > maxFifo[1]) maxFifo[1] = rb;
  }
  assert(faultRows == 0);
  assert(counts[0] == Wire.produced && counts[1] == rightBus.produced);
  assert(counts[0] > 3700 && counts[1] > 3740);
  // Bounded recovery after stall and steady-state yielding to Core 1 tasks.
  assert(maxFifo[0] >= 240 && maxFifo[0] < 400);
  assert(maxFifo[1] >= 240 && maxFifo[1] < 400);
  assert(delayCalls > 2000);
}
'''
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp)/'firmware_overhead.cpp'
            source.write_text(harness + '\n' + sketch + '\n' + checks)
            executable = Path(tmp)/'firmware-overhead-test'
            result = subprocess.run(['g++', '-std=c++11', '-Wall', '-Wextra', '-Werror',
                                     str(source), '-o', str(executable)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            result = subprocess.run([str(executable)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_unsustainable_rate_dividers_rejected_at_compile_time(self):
        root = Path(__file__).parents[1]
        base_sketch = (root/'firmware/TrackSenseCapture/TrackSenseCapture.ino').read_text()
        base_sketch = '\n'.join(line for line in base_sketch.splitlines() if not line.startswith('#include'))
        harness = (root/'tests/firmware_harness.cpp').read_text()
        for bad_div in (0, 1):
            sketch = base_sketch.replace('constexpr uint8_t IMU_RATE_DIVIDER = 2;',
                                         f'constexpr uint8_t IMU_RATE_DIVIDER = {bad_div};')
            with tempfile.TemporaryDirectory() as tmp:
                source = Path(tmp)/f'firmware_div{bad_div}.cpp'
                source.write_text(harness + '\n' + sketch + '\nint main(){return 0;}\n')
                executable = Path(tmp)/f'firmware-div{bad_div}-test'
                result = subprocess.run(['g++', '-std=c++11', '-Wall', '-Wextra', '-Werror',
                                         str(source), '-o', str(executable)], capture_output=True, text=True)
                self.assertNotEqual(result.returncode, 0, f'divider {bad_div} should fail static_assert')
                self.assertIn('IMU_RATE_DIVIDER < 2', result.stderr)
