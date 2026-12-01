"""Stationary gyro-bias and gravity-based tilt calibration; no raw data is changed."""
import math
import statistics

CALIBRATION_SECONDS = 20.0
# Provisional acceptance limits; retain them with every calibration for bench review.
LIMITS = {"accel_std_g": 0.02, "gyro_std_dps": 0.5, "gyro_bias_dps": 5.0,
          "gravity_min_g": 0.9, "gravity_max_g": 1.1, "minimum_coverage": 0.95}


def rotate(matrix, vector):
    return [sum(a * b for a, b in zip(row, vector)) for row in matrix]


def gravity_rotation(gravity):
    length = math.sqrt(sum(x*x for x in gravity))
    if length == 0:
        raise ValueError("Cannot align a zero gravity vector")
    x, y, z = [a / length for a in gravity]
    if z < -0.999999:
        return [[1., 0., 0.], [0., -1., 0.], [0., 0., -1.]]
    cross = [[0., 0., -x], [0., 0., -y], [x, y, 0.]]
    return [[float(i == j) + cross[i][j] +
             sum(cross[i][k] * cross[k][j] for k in range(3)) / (1 + z)
             for j in range(3)] for i in range(3)]


def stationary_result(samples, device, minimum_seconds=CALIBRATION_SECONDS, *, sides=("left", "right")):
    offsets = {"left": (8, 4), "right": (14, 5)}
    if not sides or len(set(sides)) != len(sides) or any(side not in offsets for side in sides):
        raise ValueError("Choose distinct left/right sensors for calibration")
    if len(samples) < 2:
        raise ValueError("Waiting for both IMUs")
    duration = (samples[-1][1] - samples[0][1]) / 1e6
    if duration < minimum_seconds:
        raise ValueError(f"Keep still: {duration:.1f}/{minimum_seconds:.0f} seconds")
    if len(samples) < duration * device["poll_hz"] * LIMITS["minimum_coverage"]:
        raise ValueError("Too few samples; inspect acquisition timing")
    for a, b in zip(samples, samples[1:]):
        if b[0] != a[0] + 1 or b[6:8] != a[6:8]:
            raise ValueError("Calibration has sample gaps; check cables and retry")
    if any(not row[offsets[side][1]] for row in samples for side in sides):
        raise ValueError("Calibration has an IMU read failure; check wiring and retry")
    result = {"method": "stationary-gravity-tilt-v1", "duration_s": duration,
              "sample_count": len(samples), "start_device_us": samples[0][1],
              "end_device_us": samples[-1][3], "limits": dict(LIMITS),
              "heading_reference": "physical forward-axis alignment; yaw not measured"}
    for side in sides:
        offset = offsets[side][0]
        columns = list(zip(*(row[offset:offset+6] for row in samples)))
        scales = [device["accel_lsb_per_g"]]*3 + [device["gyro_lsb_per_dps"]]*3
        means = [statistics.fmean(c)/scale for c, scale in zip(columns, scales)]
        stds = [statistics.pstdev(c)/scale for c, scale in zip(columns, scales)]
        magnitude = math.sqrt(sum(x*x for x in means[:3]))
        if not LIMITS["gravity_min_g"] <= magnitude <= LIMITS["gravity_max_g"]:
            raise ValueError(f"{side.title()} IMU gravity magnitude is implausible ({magnitude:.3f} g)")
        if max(stds[:3]) > LIMITS["accel_std_g"] or max(stds[3:]) > LIMITS["gyro_std_dps"]:
            raise ValueError(f"{side.title()} IMU moved or vibrated; engine off, keep still and retry")
        if max(abs(x) for x in means[3:]) > LIMITS["gyro_bias_dps"]:
            raise ValueError(f"{side.title()} IMU rotation is too large for a stationary bias")
        result[side] = {"accel_mean_g": means[:3], "accel_std_g": stds[:3],
                        "gyro_bias_dps": means[3:], "gyro_std_dps": stds[3:],
                        "rotation_sensor_to_level": gravity_rotation(means[:3]),
                        "accel_bias_applied": False}
    return result


def corrected_values(sample, calibration, device):
    values = []
    for side, offset, ok in (("left", 8, sample[4]), ("right", 14, sample[5])):
        if not ok:
            values.append(None)
            continue
        profile = calibration[side]
        accel = [x / device["accel_lsb_per_g"] for x in sample[offset:offset+3]]
        gyro = [x / device["gyro_lsb_per_dps"] - b for x, b in
                zip(sample[offset+3:offset+6], profile["gyro_bias_dps"])]
        values.append(rotate(profile["rotation_sensor_to_level"], accel) +
                      rotate(profile["rotation_sensor_to_level"], gyro))
    return values
