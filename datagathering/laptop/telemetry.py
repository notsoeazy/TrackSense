"""Wire-protocol parsing shared by live acquisition and tests."""
import math
from datetime import datetime, timezone

SAMPLE_FIELDS = ["seq", "left_us", "right_us", "done_us", "left_ok", "right_ok",
                 "queue_drops", "acquisition_faults"] + [
    f"{side}_{axis}_count" for side in ("left", "right")
    for axis in ("ax", "ay", "az", "gx", "gy", "gz")] + ["left_fifo_bytes", "right_fifo_bytes"]


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def coordinate(value, hemisphere, degree_digits):
    degrees = int(value[:degree_digits])
    minutes = float(value[degree_digits:])
    if not 0 <= minutes < 60:
        raise ValueError("invalid coordinate minutes")
    return (degrees + minutes / 60) * (-1 if hemisphere in ("S", "W") else 1)


def _verify_nmea_fields(sentence):
    body, checksum = sentence.strip().rsplit("*", 1)
    if not body.startswith("$") or len(checksum) != 2:
        raise ValueError("missing NMEA checksum")
    actual = 0
    for c in body[1:]:
        actual ^= ord(c)
    if actual != int(checksum, 16):
        raise ValueError("NMEA checksum mismatch")
    return body[1:].split(",")


def parse_gga(sentence):
    """Return fix quality and satellite count from a valid GGA sentence, or None for other types."""
    f = _verify_nmea_fields(sentence)
    if f[0][2:] != "GGA":
        return None
    if len(f) < 8:
        raise ValueError("malformed GGA")
    quality = int(f[6]) if f[6] else None
    satellites = int(f[7]) if f[7] else None
    return {"quality": quality, "satellites": satellites}


def parse_rmc(sentence):
    """Return one RMC epoch; never carry a previous valid fix into an invalid one."""
    f = _verify_nmea_fields(sentence)
    if f[0][2:] != "RMC":
        return None
    if len(f) < 10 or f[2] not in ("A", "V"):
        raise ValueError("malformed RMC")
    stamp = ""
    if f[1] and f[9]:
        stamp = datetime.strptime(f[9] + f[1],
                                  "%d%m%y%H%M%S.%f" if "." in f[1]
                                  else "%d%m%y%H%M%S").replace(tzinfo=timezone.utc).isoformat()
    lat = lon = speed = ""
    valid = f[2] == "A"
    if valid:
        if f[4] not in ("N", "S") or f[6] not in ("E", "W"):
            raise ValueError("invalid RMC hemisphere")
        lat = coordinate(f[3], f[4], 2)
        lon = coordinate(f[5], f[6], 3)
        speed = float(f[7]) * 1.852
        if not all(math.isfinite(x) for x in (lat, lon, speed)) or not (
                -90 <= lat <= 90 and -180 <= lon <= 180 and speed >= 0):
            raise ValueError("invalid RMC coordinates or speed")
    return [stamp, int(valid), lat, lon, speed]


def parse_sample(line):
    fields = line.split(",")
    if len(fields) != len(SAMPLE_FIELDS) + 1 or fields[0] != "I":
        raise ValueError("wrong IMU field count")
    values = [int(x) for x in fields[1:]]
    if any(x < 0 for x in values[:4] + values[6:8]):
        raise ValueError("negative time, sequence or counter")
    if values[4] not in (-1, 0, 1) or values[5] not in (-1, 0, 1):
        raise ValueError("invalid IMU status")
    if values[4] == 0 and values[5] == 0:
        raise ValueError("empty IMU record")
    if not values[1] <= values[2] <= values[3]:
        raise ValueError("IMU timestamps out of order")
    if any(not -32768 <= x <= 32767 for x in values[8:20]):
        raise ValueError("raw count outside int16")
    if any(not 0 <= x <= 8191 for x in values[20:22]):
        raise ValueError("invalid FIFO byte count")
    if any(values[ok] == 1 and values[depth] < 12 for ok, depth in ((4, 20), (5, 21))):
        raise ValueError("sample without a complete FIFO packet")
    # Empty FIFOs and faults are missing measurements, never zero acceleration.
    if values[4] != 1:
        values[8:14] = [""] * 6
    if values[5] != 1:
        values[14:20] = [""] * 6
    return values

