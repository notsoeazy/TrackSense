"""Quaternion orientation and a perspective orbit camera, independent of Tk."""
import math


def dot(a, b):
    return sum(x*y for x, y in zip(a, b))


def cross(a, b):
    return [a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0]]


def normalized(v):
    length = math.sqrt(dot(v, v))
    if length < 1e-12 or not math.isfinite(length):
        raise ValueError('Cannot normalize a zero/nonfinite vector')
    return [x/length for x in v]


def multiply(a, b):
    w, x, y, z = a
    v, i, j, k = b
    return [w*v-x*i-y*j-z*k, w*i+x*v+y*k-z*j,
            w*j-x*k+y*v+z*i, w*k+x*j-y*i+z*v]


def rotate(q, vector):
    result = multiply(multiply(q, [0., *vector]), [q[0], -q[1], -q[2], -q[3]])
    return result[1:]


def from_gravity(accel):
    x, y, z = normalized(accel)
    return [0., 1., 0., 0.] if z < -.999999 else normalized([1+z, y, -x, 0.])


def angles(q):
    w, x, y, z = q
    return [math.degrees(math.atan2(2*(w*x+y*z), 1-2*(x*x+y*y))),
            math.degrees(math.asin(max(-1., min(1., 2*(w*y-z*x))))),
            math.degrees(math.atan2(2*(w*z+x*y), 1-2*(y*y+z*z)))]


class Orientation:
    def __init__(self):
        self.q = [1., 0., 0., 0.]
        self.bias = [0., 0., 0.]
        self.tick = None
        self.initialized = False
        self.status = 'waiting'
        self.gap_resets = 0
        self.accel = [0., 0., 1.]
        self.gyro = [0., 0., 0.]

    def update(self, tick, accel, gyro, *, gravity_feedback=True):
        if not all(math.isfinite(x) for x in [*accel, *gyro]):
            raise ValueError('Nonfinite IMU measurement')
        if self.tick is not None and tick <= self.tick:
            raise ValueError('Sensor time moved backwards')
        dt = (tick-self.tick)/1e6 if self.tick is not None else 0.
        self.tick = tick
        self.accel, self.gyro = list(accel), list(gyro)
        magnitude = math.sqrt(dot(accel, accel))
        gravity_usable = .8 <= magnitude <= 1.2
        if not self.initialized or dt > .2:
            if dt > .2:
                self.gap_resets += 1
            self.initialized = False
            if gravity_usable:
                self.q = from_gravity(accel)
                self.initialized = True
                self.status = 'gravity initialized' if dt <= .2 else 'gap reset; heading restarted'
            else:
                self.status = ('all-zero readings: check sensor power and reset ESP32'
                               if not any(accel) and not any(gyro)
                               else 'hold still to initialize gravity')
            return
        rate = [math.radians(v-b) for v, b in zip(gyro, self.bias)]
        if gravity_usable and gravity_feedback:
            expected = rotate([self.q[0], -self.q[1], -self.q[2], -self.q[3]], [0., 0., 1.])
            error = cross(normalized(accel), expected)
            rate = [v+2.*e for v, e in zip(rate, error)]
        speed = math.sqrt(dot(rate, rate))
        if speed > 1e-12:
            half = speed*dt/2
            increment = [math.cos(half), *(x*math.sin(half)/speed for x in rate)]
            self.q = normalized(multiply(self.q, increment))
        self.status = ('relative attitude during XYZ estimate' if not gravity_feedback else
                       'relative orientation' if gravity_usable else 'gyro only; acceleration outside gravity gate')

    def reset_heading(self):
        yaw = math.radians(angles(self.q)[2])
        self.q = normalized(multiply([math.cos(yaw/2), 0., 0., -math.sin(yaw/2)], self.q))


class Displacement:
    """Short-burst inertial estimate, deliberately bounded and never a position measurement."""
    MAX_SECONDS = 5.
    MAX_METRES = 1.
    GRAVITY = 9.80665

    def __init__(self):
        self.position = [0., 0., 0.]
        self.velocity = [0., 0., 0.]
        self.previous_accel = [0., 0., 0.]
        self.reference = None
        self.tick = self.start_tick = None
        self.active = False
        self.status = 'XYZ estimate off'

    def start(self, tick, quaternion, stationary_accel):
        self.__init__()
        self.reference = rotate(quaternion, stationary_accel)
        self.tick = self.start_tick = tick
        self.active = True
        self.status = 'experimental XYZ tracking'

    def stop(self, reason):
        self.active = False
        self.status = reason

    def update(self, tick, quaternion, accel):
        if not self.active:
            return
        dt = (tick-self.tick)/1e6
        if dt <= 0 or dt > .2:
            self.stop('XYZ stopped: missing or invalid sample timing')
            return
        if tick-self.start_tick > self.MAX_SECONDS*1e6:
            self.stop('XYZ capture complete (5 s); estimate may have drifted')
            return
        linear = [(a-b)*self.GRAVITY for a, b in zip(rotate(quaternion, accel), self.reference)]
        velocity = [v+.5*(a+b)*dt for v, a, b in zip(self.velocity, self.previous_accel, linear)]
        position = [p+.5*(a+b)*dt for p, a, b in zip(self.position, self.velocity, velocity)]
        if not all(math.isfinite(x) for x in [*velocity, *position]):
            self.stop('XYZ stopped: nonfinite estimate')
            return
        if math.sqrt(dot(position, position)) > self.MAX_METRES:
            self.stop('XYZ stopped at the 1 m estimate limit; start a new origin')
            return
        self.position, self.velocity = position, velocity
        self.previous_accel, self.tick = linear, tick


class Camera:
    def __init__(self):
        self.home()

    def home(self):
        self.yaw = math.radians(-65)
        self.pitch = math.radians(28)
        self.distance = 11.
        self.target = [0., 0., 0.]

    def basis(self):
        y, p = self.yaw, self.pitch
        right = [-math.sin(y), math.cos(y), 0.]
        up = [-math.cos(y)*math.sin(p), -math.sin(y)*math.sin(p), math.cos(p)]
        back = [math.cos(y)*math.cos(p), math.sin(y)*math.cos(p), math.sin(p)]
        return right, up, back

    def orbit(self, dx, dy):
        self.yaw -= dx*.008
        self.pitch = max(-math.pi/2, min(math.pi/2, self.pitch+dy*.008))

    def pan(self, dx, dy, height):
        right, up, _ = self.basis()
        scale = 2*self.distance*math.tan(math.radians(40)/2)/max(height, 1)
        self.target = [v+(-dx*r+dy*u)*scale for v, r, u in zip(self.target, right, up)]

    def zoom(self, steps):
        self.distance = max(3., min(40., self.distance*math.exp(-max(-20., min(20., steps))*.12)))

    def axis(self, name):
        self.yaw, self.pitch = {
            '+X': (0., 0.), '-X': (math.pi, 0.),
            '+Y': (math.pi/2, 0.), '-Y': (-math.pi/2, 0.),
            '+Z': (0., math.pi/2), '-Z': (0., -math.pi/2),
        }[name]

    def project(self, point, width, height):
        right, up, back = self.basis()
        relative = [a-b for a, b in zip(point, self.target)]
        depth = self.distance-dot(relative, back)
        if depth <= .1:
            return None
        focal = max(height, 1)/(2*math.tan(math.radians(40)/2))
        return width/2+focal*dot(relative, right)/depth, height/2-focal*dot(relative, up)/depth, depth
