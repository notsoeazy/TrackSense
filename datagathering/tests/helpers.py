import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).parents[1] / 'laptop'))
DEVICE = {'schema': 2, 'firmware': 'tracksense-capture-2', 'boot_id': 'abc',
          'sensors_ready': True, 'poll_hz': 375, 'accel_lsb_per_g': 1024,
          'gyro_lsb_per_dps': 16.4}


def nmea(body):
    checksum = 0
    for char in body:
        checksum ^= ord(char)
    return f'${body}*{checksum:02X}'


def sample(seq=0, left_ok=1, left=None, right=None):
    tick = 1_000_000 + seq*1_000_000//375
    return [seq, tick, tick+400, tick+800, left_ok, 1, 0, 0,
            *(left or [0, 0, 1024, 0, 0, 0]), *(right or [0, 0, 1024, 0, 0, 0]), 12, 12]


def wire_sample(row):
    return ('I,'+','.join(map(str, row))).encode()


def gps(tick, valid=True, epoch=0, speed='0.0'):
    hour, rem = divmod(epoch//5, 3600)
    minute, second = divmod(rem, 60)
    stamp = f'{hour:02d}{minute:02d}{second:02d}.{epoch%5*20:02d}'
    body = f'GNRMC,{stamp},{"A" if valid else "V"},1337.2000,N,12310.8000,E,{speed},0,011226,,,A'
    return f'N,{tick},{nmea(body)}'.encode()


def calibrated_capture(output):
    from capture import Capture
    model = Capture(output)
    model.ingest(('B,'+json.dumps(DEVICE)).encode(), now=1)
    model.ingest(wire_sample(sample(0)), now=1)
    model.begin_calibration(1)
    for seq in range(1, 7502):
        row = sample(seq)
        now = row[1]/1e6
        if seq % 75 == 0:
            model.ingest(gps(row[1]-1000, epoch=seq//75), now)
        model.ingest(wire_sample(row), now)
    return model, now
