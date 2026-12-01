import csv
import hashlib
import importlib.util
import json
import math
import queue
from pathlib import Path
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from geometry import Camera, Displacement, Orientation, angles, from_gravity, rotate
from stream import ViewerModel, ViewerWorker, recorded_sample
from calibration import stationary_result
from telemetry import SAMPLE_FIELDS

INFO = {'schema':1,'firmware':'tracksense-viewer-1','boot_id':'abc','sensors_ready':True,
        'left_ready':True,'right_ready':True,'poll_hz':100,'accel_lsb_per_g':1024,'gyro_lsb_per_dps':16.4}


def row(seq=0, left_ok=1, right_ok=1):
    tick = 1000000+seq*10000
    return [seq,tick,tick+400,tick+800,left_ok,right_ok,0,0,0,0,1024,0,0,0,0,0,1024,0,0,0]


def wire(sample):
    return ('I,'+','.join(map(str,sample))).encode()


def wait_for(predicate, pump=None, timeout=6):
    deadline = time.monotonic()+timeout
    while time.monotonic() < deadline:
        if pump: pump()
        if predicate(): return
        time.sleep(.01)
    raise AssertionError('Timed out waiting for tester state')


class GeometryTests(unittest.TestCase):
    def test_xyz_integration_each_axis_and_constant_velocity(self):
        for axis in range(3):
            d=Displacement();d.start(0,[1,0,0,0],[0,0,1])
            for n in range(1,101):
                accel=[0.,0.,1.];accel[axis]+=1/Displacement.GRAVITY
                d.update(n*10000,[1,0,0,0],accel)
            self.assertAlmostEqual(d.position[axis],.5,delta=.006)
            self.assertAlmostEqual(d.velocity[axis],1,delta=.006)
            before=d.position[axis]
            for n in range(101,126):d.update(n*10000,[1,0,0,0],[0,0,1])
            self.assertGreater(d.position[axis],before+.24)
            for other in set(range(3))-{axis}:self.assertAlmostEqual(d.position[other],0)

    def test_rotation_alone_does_not_translate_and_feedback_can_be_disabled(self):
        d=Displacement();d.start(0,[1,0,0,0],[0,0,1])
        for n in range(1,201):
            angle=n/200*math.pi/2;q=[math.cos(angle/2),math.sin(angle/2),0,0]
            accel=rotate([q[0],-q[1],-q[2],-q[3]],[0,0,1])
            d.update(n*10000,q,accel)
        for p in d.position:self.assertAlmostEqual(p,0,places=8)
        f=Orientation();f.update(0,[0,0,1],[0,0,0])
        for n in range(1,101):f.update(n*10000,[.1,0,1],[0,0,0],gravity_feedback=False)
        self.assertEqual(f.q,[1.,0.,0.,0.])

    def test_xyz_limits_stationary_tare_and_timing_failure(self):
        d=Displacement();d.start(0,[1,0,0,0],[.01,0,1.02])
        for n in range(1,502):d.update(n*10000,[1,0,0,0],[.01,0,1.02])
        self.assertFalse(d.active);self.assertIn('complete',d.status)
        self.assertEqual(d.position,[0.,0.,0.])
        d.start(0,[1,0,0,0],[0,0,1]);d.update(300000,[1,0,0,0],[0,0,1])
        self.assertFalse(d.active);self.assertIn('timing',d.status)
        d.start(0,[1,0,0,0],[0,0,1])
        for n in range(1,100):d.update(n*10000,[1,0,0,0],[1,0,1])
        self.assertFalse(d.active);self.assertLessEqual(math.dist(d.position,[0,0,0]),1)
    def test_all_zero_samples_explain_recovery_without_claiming_orientation(self):
        f=Orientation()
        f.update(1000000,[0,0,0],[0,0,0])
        self.assertFalse(f.initialized)
        self.assertIn('reset ESP32',f.status)
        f.update(1010000,[0,0,1],[0,0,0])
        self.assertTrue(f.initialized)
    def test_known_gravity_orientation_and_pure_yaw(self):
        for accel in ([0,0,1], [0,1,0], [0,0,-1], [.6,0,.8]):
            result = rotate(from_gravity(accel), accel)
            for actual, expected in zip(result, [0,0,1]): self.assertAlmostEqual(actual,expected,places=6)
        f=Orientation();f.update(1000000,[0,0,1],[0,0,0])
        for n in range(1,101): f.update(1000000+n*10000,[0,0,1],[0,0,90])
        self.assertAlmostEqual(angles(f.q)[2],90,places=6)
        f.reset_heading()
        self.assertAlmostEqual(angles(f.q)[2],0,places=6)

    def test_sensor_bias_and_acceleration_gate_and_gap_reset(self):
        f=Orientation(); f.bias=[0,0,2]
        for n in range(100): f.update(1000000+n*10000,[0,0,1],[0,0,2])
        self.assertAlmostEqual(angles(f.q)[2],0,places=6)
        f.update(2000000,[3,0,0],[0,0,2])
        self.assertIn('gyro only', f.status)
        f.update(3000000,[0,1,0],[0,0,0])
        self.assertIn('gap reset',f.status)
        self.assertEqual(f.gap_resets,1)
        with self.assertRaises(ValueError): f.update(3000000,[0,0,1],[0,0,0])
        with self.assertRaises(ValueError): f.update(4000000,[float('nan'),0,1],[0,0,0])

    def test_tilt_gravity_feedback_converges(self):
        f=Orientation();f.update(0,[0,0,1],[0,0,0])
        for n in range(1,501): f.update(n*10000,[0,.5,math.sqrt(.75)],[0,0,0])
        self.assertAlmostEqual(angles(f.q)[0],30,delta=.1)
        self.assertAlmostEqual(sum(x*x for x in f.q),1,places=8)

    def test_camera_all_axes_orthonormal_finite_and_pan_zoom(self):
        camera=Camera()
        for name in ('+X','-X','+Y','-Y','+Z','-Z'):
            camera.axis(name)
            right,up,back=camera.basis()
            self.assertAlmostEqual(sum(x*x for x in right),1)
            self.assertAlmostEqual(sum(x*y for x,y in zip(right,up)),0)
            self.assertAlmostEqual(sum(x*y for x,y in zip(up,back)),0)
            center=camera.project(camera.target,1000,600)
            self.assertAlmostEqual(center[0],500)
            self.assertAlmostEqual(center[1],300)
            original_target=list(camera.target)
            camera.pan(30,-20,600)
            panned=camera.project(original_target,1000,600)
            self.assertAlmostEqual(panned[0],530)
            self.assertAlmostEqual(panned[1],280)
            self.assertTrue(all(math.isfinite(x) for x in camera.target))
        camera.home(); before=camera.project([1,0,0],1000,600)
        camera.orbit(80,60);self.assertNotEqual(before,camera.project([1,0,0],1000,600))
        camera.zoom(1000);self.assertGreaterEqual(camera.distance,3)
        camera.zoom(-1000);self.assertLessEqual(camera.distance,40)
        self.assertIsNone(camera.project([x*100 for x in camera.basis()[2]],1000,600))
        camera.home();self.assertEqual(camera.target,[0,0,0])


class ModelTests(unittest.TestCase):
    def test_xyz_requires_calibration_then_moves_and_stops_on_missing_samples(self):
        m=ViewerModel();m.set_info({**INFO,'right_ready':False,'sensors_ready':False})
        m.sample(row(right_ok=0),1)
        with self.assertRaises(ValueError):m.begin_xyz(1)
        m.begin_calibration(1)
        for n in range(1,2003):m.sample(row(n,right_ok=0),1+n/100)
        self.assertTrue(m.gyro_calibrated)
        m.begin_xyz(21.02)
        for n in range(2003,2205):m.sample(row(n,right_ok=0),1+n/100)
        self.assertTrue(m.displacements[0].active)
        for n in range(2205,2255):
            sample=row(n,right_ok=0);sample[8]=100;m.sample(sample,1+n/100)
        self.assertGreater(m.snapshot(23.54)['sensors'][0]['position_m'][0],.05)
        self.assertAlmostEqual(angles(m.filters[0].q)[1],0,places=6)
        position=list(m.displacements[0].position)
        m.sample(row(2256,right_ok=0),23.56)
        self.assertFalse(m.xyz_active());self.assertIn('gap',m.xyz_status)
        self.assertEqual(m.displacements[0].position,position)
        m.stop_xyz('reset',clear=True);self.assertEqual(m.displacements[0].position,[0.,0.,0.])

    def test_xyz_rejects_moving_origin_and_cancels_for_gyro_recalibration(self):
        m=ViewerModel();m.set_info(INFO);m.sample(row(),1);m.gyro_calibrated=True;m.begin_xyz(1)
        for n in range(1,203):
            sample=row(n);sample[8]=300 if n%2 else -300;m.sample(sample,1+n/100)
        self.assertFalse(m.xyz_active());self.assertIn('rejected',m.xyz_status)
        m.begin_xyz(3.02);m.begin_calibration(3.02)
        self.assertFalse(m.xyz_active());self.assertTrue(m.calibrating)
    def test_one_sensor_calibration_does_not_weaken_recording_requirement(self):
        samples=[row(i,right_ok=0) for i in range(2001)]
        with self.assertRaises(ValueError): stationary_result(samples,INFO)
        result=stationary_result(samples,INFO,sides=('left',))
        self.assertIn('left',result);self.assertNotIn('right',result)
        model=ViewerModel();model.set_info({**INFO,'right_ready':False,'sensors_ready':False})
        model.sample(row(right_ok=0),1)
        model.begin_calibration(1)
        for n in range(1,2002): model.sample(row(n,right_ok=0),1+n/100)
        self.assertFalse(model.calibrating)
        self.assertIn('calibrated',model.calibration_text)
        self.assertFalse(model.snapshot(21)['sensors'][1]['valid'])

    def test_motion_rejection_and_metadata_reset_and_stale_display(self):
        model=ViewerModel();model.set_info(INFO);model.sample(row(),1);model.begin_calibration(1)
        for n in range(1,2002):
            sample=row(n);sample[8]=300 if n%2 else -300
            model.sample(sample,1+n/100)
        self.assertIn('rejected',model.calibration_text)
        self.assertFalse(model.snapshot(100)['sensors'][0]['valid'])
        model.filters[0].bias=[1,2,3]
        model.set_info({**INFO,'boot_id':'new'})
        self.assertEqual(model.filters[0].bias,[0,0,0])
        self.assertIsNone(model.last)
        model.sample(row(),1)
        with self.assertRaises(RuntimeError): model.sample(row(),2)
        with self.assertRaises(RuntimeError): model.set_info({**INFO,'sensors_ready':False,'left_ready':False,'right_ready':False})

    def test_invalid_packets_and_recorded_missing_values(self):
        model=ViewerModel();model.ingest(b'B,invalid',1)
        self.assertEqual(model.rejected,1)
        record=dict(zip(SAMPLE_FIELDS,map(str,row(right_ok=0))))
        for name in SAMPLE_FIELDS[14:]:record[name]=''
        parsed=recorded_sample(record)
        self.assertEqual(parsed[14:],['']*6)
        record['left_ax_count']=''
        with self.assertRaises(ValueError):recorded_sample(record)


class FakePort:
    def __init__(self):
        self.buffer=bytearray();self.lock=threading.Lock();self.broken=False;self.seq=0
        self.delay=.003;self.gyro_rate=30.;self.ax_count=0
    def __enter__(self):return self
    def __exit__(self,*_args):pass
    @property
    def in_waiting(self):return len(self.buffer)
    def write(self,command):
        if command==b'INFO\n':self.buffer.extend(('B,'+json.dumps(INFO)+'\n').encode())
        return len(command)
    def read(self,count):
        if self.broken:raise OSError('simulated cable removal')
        time.sleep(self.delay)
        if not self.buffer:
            sample=row(self.seq);sample[13]=round(16.4*self.gyro_rate);sample[8]=self.ax_count;self.seq+=1
            self.buffer.extend(wire(sample)+b'\n')
        data=bytes(self.buffer[:count]);del self.buffer[:count];return data


class WorkerTests(unittest.TestCase):
    def test_serial_samples_commands_and_disconnect(self):
        fake=FakePort();worker=ViewerWorker(port='TEST')
        with patch('serial.Serial',return_value=fake):
            try:
                worker.start();wait_for(lambda:worker.model.last is not None)
                wait_for(lambda:worker.model.filters[0].tick>1200000)
                worker.commands.put('heading')
                wait_for(lambda:abs(angles(worker.model.filters[0].q)[2])<2)
                self.assertLessEqual(worker.snapshots.qsize(),1)
                fake.broken=True;worker.join(3)
                self.assertFalse(worker.is_alive())
                self.assertTrue(any(event=='error' for event,_ in list(worker.events.queue)))
            finally:worker.stop.set();worker.join(3)

    def test_readonly_replay_uses_saved_bias(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);path=root/'recording.csv'
            with path.open('w',newline='') as f:
                writer=csv.writer(f);writer.writerow(SAMPLE_FIELDS)
                writer.writerows(row(i) for i in range(10))
            (root/'run.json').write_text(json.dumps({'device':INFO,'calibration':{'left':{'gyro_bias_dps':[1,2,3]}}}))
            original=hashlib.sha256(path.read_bytes()).hexdigest()
            worker=ViewerWorker(recording=path);worker.start();worker.join(3)
            self.assertFalse(worker.is_alive())
            self.assertEqual(worker.model.last[0],9)
            self.assertEqual(worker.model.filters[0].bias,[1,2,3])
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(),original)
            self.assertFalse(any(event=='error' for event,_ in list(worker.events.queue)))


try:
    import tkinter as tk
    from viewer import ViewerWindow
except ImportError:
    tk=None


@unittest.skipIf(tk is None,'Tk runtime unavailable')
class GUITests(unittest.TestCase):
    def test_xyz_buttons_translate_the_model_and_reset_it(self):
        try:root=tk.Tk()
        except tk.TclError:self.skipTest('No display')
        fake=FakePort();fake.gyro_rate=0;fake.delay=.00005
        app=ViewerWindow(root)
        try:
            root.overrideredirect(True);root.geometry('1100x780+20+20');root.update()
            with patch('serial.Serial',return_value=fake):
                app.port.set('TEST');app.connect_button.invoke()
                wait_for(lambda:str(app.calibrate_button['state'])=='normal',pump=root.update)
                self.assertEqual(str(app.xyz_button['state']),'disabled')
                app.calibrate_button.invoke()
                wait_for(lambda:str(app.xyz_button['state'])=='normal',pump=root.update)
                fake.delay=.0015
                app.xyz_button.invoke()
                wait_for(lambda:app.worker.model.xyz_capturing,pump=root.update)
                wait_for(lambda:any(d.active for d in app.worker.model.displacements),pump=root.update)
                before=app.scene.bbox('Left')
                fake.ax_count=100
                wait_for(lambda:app.scene.sensors[0] and app.scene.sensors[0].get('position_m',[0])[0]>.03,pump=root.update)
                self.assertGreater(app.scene.sensor_center(0)[0],-2.2)
                self.assertNotEqual(app.scene.bbox('Left'),before)
                self.assertIn('XYZ estimated [cm]',app.readouts[0].get())
                app.freeze_button.invoke();center=list(app.scene.sensor_center(0));tick=app.worker.model.last[0]
                wait_for(lambda:app.worker.model.last[0]>tick+20,pump=root.update)
                self.assertEqual(app.scene.sensor_center(0),center)
                app.xyz_button.invoke();wait_for(lambda:not app.worker.model.xyz_active(),pump=root.update)
                fake.ax_count=0
                app.xyz_clear_button.invoke()
                wait_for(lambda:app.scene.sensors[0]['position_m']==[0.,0.,0.],pump=root.update)
                self.assertEqual(app.scene.sensor_center(0),[-2.2,0.,.3])
        finally:
            if app.worker:app.worker.stop.set();app.worker.join(3)
            root.destroy()

    def test_prefers_usb_and_failed_connection_before_samples_keeps_ui_alive(self):
        try:root=tk.Tk()
        except tk.TclError:self.skipTest('No display')
        ports=[SimpleNamespace(device='/dev/ttyS31',vid=None),
               SimpleNamespace(device='/dev/ttyACM0',vid=0x303a)]
        try:
            with patch('serial.tools.list_ports.comports',return_value=ports):
                app=ViewerWindow(root)
            self.assertEqual(app.port.get(),'/dev/ttyACM0')
            events=queue.Queue()
            events.put(('error','Test connection failure'))
            events.put(('stopped',''))
            app.worker=SimpleNamespace(snapshots=queue.Queue(),events=events,
                                       port='TEST',is_alive=lambda:False)
            app.poll()
            self.assertEqual(app.notice_text.get(),'Test connection failure')
            self.assertIn('No measured samples',app.readouts[0].get())
            self.assertEqual(str(app.connect_button['state']),'normal')
            self.assertEqual(len(app.scene.sensors),2)
        finally:root.destroy()

    def test_real_camera_gestures_axis_views_freeze_and_connection(self):
        try:root=tk.Tk()
        except tk.TclError:self.skipTest('No display')
        fake=FakePort();app=ViewerWindow(root)
        try:
            root.overrideredirect(True);root.geometry('1100x750+20+20');root.update()
            scene=app.scene
            self.assertEqual(len(scene.find_withtag('board')),12)
            before=scene.coords(scene.find_withtag('board')[0])
            scene.event_generate('<ButtonPress-1>',x=200,y=150)
            scene.event_generate('<B1-Motion>',x=280,y=195)
            root.update();self.assertNotEqual(before,scene.coords(scene.find_withtag('board')[0]))
            previous=list(scene.camera.target)
            scene.event_generate('<ButtonPress-3>',x=200,y=150)
            scene.event_generate('<B3-Motion>',x=250,y=180)
            root.update();self.assertNotEqual(previous,scene.camera.target)
            distance=scene.camera.distance
            scene.event_generate('<MouseWheel>',delta=120,x=200,y=150)
            root.update();self.assertLess(scene.camera.distance,distance)
            for name,button in app.axis_buttons.items():
                button.invoke();root.update()
                self.assertEqual(len(scene.find_withtag('board')),12)
                self.assertTrue(all(math.isfinite(v) for item in scene.find_withtag('board') for v in scene.coords(item)))
            scene.select('Left');self.assertEqual(len(scene.find_withtag('board')),6)
            scene.select('Both');app.home_button.invoke();self.assertEqual(scene.camera.target,[0,0,0])
            with patch('serial.Serial',return_value=fake):
                app.port.set('TEST');app.connect_button.invoke()
                wait_for(lambda:app.latest and app.latest['sensors'][0]['valid'],pump=root.update)
                wait_for(lambda:app.frame_count>3,pump=root.update)
                app.freeze_button.invoke()
                pose=list(app.scene.sensors[0]['q']);tick=app.worker.model.last[0]
                wait_for(lambda:app.worker.model.last[0]>tick+10,pump=root.update)
                self.assertEqual(app.scene.sensors[0]['q'],pose)
                scene.orbit(20,10);self.assertEqual(app.scene.sensors[0]['q'],pose)
                app.freeze_button.invoke();wait_for(lambda:app.scene.sensors[0]['q']!=pose,pump=root.update)
                app.connect_button.invoke();wait_for(lambda:app.source_finished,pump=root.update)
                self.assertFalse(app.worker.is_alive())
                self.assertFalse(app.scene.sensors[0]['valid'])
        finally:
            if app.worker:app.worker.stop.set();app.worker.join(3)
            root.destroy()


if __name__=='__main__':unittest.main()
