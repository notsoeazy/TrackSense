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


def stationary_report(samples, device, minimum_seconds=CALIBRATION_SECONDS, *, sides=("left", "right")):
    """Compute diagnostics for both sides even when acceptance fails."""
    offsets = {"left": (8, 4), "right": (14, 5)}
    if not sides or len(set(sides)) != len(sides) or any(side not in offsets for side in sides):
        raise ValueError("Choose distinct left/right sensors for calibration")
    duration = (samples[-1][1]-samples[0][1])/1e6 if len(samples) > 1 else 0.
    errors = []
    gaps = sum(max(0, b[0]-a[0]-1) for a, b in zip(samples, samples[1:]))
    counter_changes = [samples[-1][i]-samples[0][i] if samples else 0 for i in (6, 7)]
    if duration < minimum_seconds:
        errors.append(f"Keep still: {duration:.1f}/{minimum_seconds:.0f} seconds")
    if len(samples) < 2 or len(samples) < duration*device["poll_hz"]*LIMITS["minimum_coverage"]:
        errors.append("Too few samples; inspect acquisition timing")
    if any(b[0] != a[0]+1 or b[6:8] != a[6:8] for a, b in zip(samples, samples[1:])):
        errors.append("Calibration has sample gaps; check cables and retry")
    profile = {"method": "stationary-gravity-tilt-v1", "duration_s": duration,
               "sample_count": len(samples), "start_device_us": samples[0][1] if samples else None,
               "end_device_us": samples[-1][3] if samples else None, "limits": dict(LIMITS),
               "calibrated_sides": list(sides),
               "heading_reference": "physical forward-axis alignment; yaw not measured"}
    report = {"duration_s": duration, "errors": errors, "limits": dict(LIMITS),
              "sides": list(sides),
              "sequence_gaps": gaps, "queue_drops": counter_changes[0],
              "acquisition_faults": counter_changes[1], "profile": profile}
    for side in sides:
        offset, flag = offsets[side]
        valid = [row for row in samples if row[flag] == 1]
        faults = sum(row[flag] < 0 for row in samples)
        span = (valid[-1][1+(side == "right")]-valid[0][1+(side == "right")])/1e6 if len(valid) > 1 else 0
        depth = 20+(side == "right")
        metrics = {"sample_count": len(valid), "read_faults": faults,
                   "observed_hz": (len(valid)-1)/span if span else None,
                   "coverage": len(valid)/(duration*device["poll_hz"]) if duration else 0,
                   "max_fifo_bytes": max((row[depth] for row in samples), default=0)}
        report[side] = metrics
        if faults:
            errors.append(f"{side.title()} calibration has an IMU read failure; check wiring and retry")
        if not valid or len(valid) < duration*device["poll_hz"]*LIMITS["minimum_coverage"]:
            errors.append(f"Too few {side} samples; inspect acquisition timing")
        if not valid:
            continue
        columns = list(zip(*(row[offset:offset+6] for row in valid)))
        scales = [device["accel_lsb_per_g"]]*3 + [device["gyro_lsb_per_dps"]]*3
        means = [statistics.fmean(c)/scale for c, scale in zip(columns, scales)]
        stds = [statistics.pstdev(c)/scale for c, scale in zip(columns, scales)]
        magnitude = math.sqrt(sum(x*x for x in means[:3]))
        metrics.update(accel_mean_g=means[:3], accel_std_g=stds[:3],
                       gyro_bias_dps=means[3:], gyro_std_dps=stds[3:], gravity_g=magnitude)
        if not LIMITS["gravity_min_g"] <= magnitude <= LIMITS["gravity_max_g"]:
            errors.append(f"{side.title()} IMU gravity magnitude is implausible ({magnitude:.3f} g)")
        if max(stds[:3]) > LIMITS["accel_std_g"] or max(stds[3:]) > LIMITS["gyro_std_dps"]:
            errors.append(f"{side.title()} IMU moved or vibrated; engine off, keep still and retry")
        if max(abs(x) for x in means[3:]) > LIMITS["gyro_bias_dps"]:
            errors.append(f"{side.title()} IMU rotation is too large for a stationary bias")
        profile[side] = {"sample_count": len(valid), "accel_mean_g": means[:3], "accel_std_g": stds[:3],
                         "gyro_bias_dps": means[3:], "gyro_std_dps": stds[3:],
                         "rotation_sensor_to_level": gravity_rotation(means[:3]) if magnitude else None,
                         "accel_bias_applied": False}
    report["passed"] = not errors
    return report


def stationary_result(samples, device, minimum_seconds=CALIBRATION_SECONDS, *, sides=("left", "right")):
    report = stationary_report(samples, device, minimum_seconds, sides=sides)
    if not report["passed"]:
        raise ValueError(report["errors"][0])
    return report["profile"]


def corrected_values(sample, calibration, device):
    values = []
    for side, offset, ok in (("left", 8, sample[4]), ("right", 14, sample[5])):
        if ok != 1:
            values.append(None)
            continue
        accel = [x / device["accel_lsb_per_g"] for x in sample[offset:offset+3]]
        profile = calibration.get(side) if calibration else None
        if profile is None:
            gyro = [x / device["gyro_lsb_per_dps"] for x in sample[offset+3:offset+6]]
            values.append(accel + gyro)
            continue
        gyro = [x / device["gyro_lsb_per_dps"] - b for x, b in
                zip(sample[offset+3:offset+6], profile["gyro_bias_dps"])]
        values.append(rotate(profile["rotation_sensor_to_level"], accel) +
                      rotate(profile["rotation_sensor_to_level"], gyro))
    return values
