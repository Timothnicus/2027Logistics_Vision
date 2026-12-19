import os
import pty
import select
import threading
import time
import unittest
from contextlib import redirect_stdout
from io import StringIO

import cv2
import numpy as np

from communication.protocol import requests, qr_frames, position
from communication.serial_manager import serial_port, run
from config.settings import load
from state_machine import Pickup
from task.task_parser import Task, KEYS
from vision.material import detect, StillGate

CFG = load()
MAT = CFG["material"]
TASK = Task.parse("156+123+516+231")


class PickupTest(unittest.TestCase):
    def test_masks(self):
        for i,hsv in enumerate([(177,200,200),(26,200,200),(118,200,200),
                                (60,200,200),(98,40,90),(90,150,200),(3,200,200)]):
            a = np.full((600,800,3), (0,0,220), np.uint8)
            cv2.circle(a,(405,280),43,hsv,-1)
            cv2.rectangle(a,(0,0),(160,599),hsv,-1)
            cv2.rectangle(a,(180,80),(360,106),hsv,-1)
            target, _, count = detect(a,KEYS[i%6],MAT)
            self.assertEqual((count,target["x"],target["y"]),(1,405,280))

    def test_black_dark_cap(self):
        a = np.full((600,800,3), (110,20,185), np.uint8)
        cv2.circle(a,(419,364),45,(90,77,26),-1)
        cv2.circle(a,(426,397),36,(80,170,10),-1)
        cv2.circle(a,(150,200),43,(101,29,99),-1)
        cv2.rectangle(a,(0,470),(799,599),(60,255,6),-1)
        target, _, count = detect(a,"black",MAT)
        self.assertEqual(count,2)
        self.assertLessEqual(abs(target["x"]-421),2)
        self.assertLessEqual(abs(target["y"]-374),2)
        self.assertIsNone(detect(a,"yellow",MAT)[0])

    def test_parse(self):
        self.assertEqual(TASK.batch(2),(4,0,5))
        self.assertEqual(qr_frames(TASK),(bytes.fromhex("66 01 01 05 06 05 01 06 77"),
                                         bytes.fromhex("66 08 01 02 03 02 03 01 77")))
        for code in ("123","123+123+123+121","156+123+152+213","111+123+111+123"):
            with self.assertRaises(ValueError):
                Task.parse(code)
        buf = bytearray.fromhex("ff 66 03 00 05 66 03")
        self.assertEqual(list(requests(buf)),[])
        buf.extend(bytes.fromhex("00 03 66 00 00 00"))
        self.assertEqual(list(requests(buf)),[(3,0),(0,0)])

    def test_gate(self):
        gate = StillGate(MAT)
        for i in range(10):
            self.assertFalse(gate.update(i*.05,(100+i*3,300)))
        gate.reset()
        for i in range(4):
            self.assertFalse(gate.update(i*.05,(400,300)))
        self.assertTrue(gate.update(.2,(400,300)))
        self.assertFalse(gate.update(.2,(400,300)))
        self.assertTrue(gate.update(.25,(410,300)))
        self.assertFalse(gate.update(.30,None))
        self.assertFalse(gate.update(.35,(410,300)))
        self.assertFalse(gate.update(.60,(410,300)))

    def test_retry(self):
        job = Pickup(MAT,TASK)
        job.request(3,4)
        self.assertIsNone(job.active)
        for i in range(5):
            job.request(3,0)
            ts = .05*i
            out = job.sample(dict(ts=ts,key="red",target=dict(x=360,y=289)),ts)
        self.assertEqual(out,position(0,360,289))
        job.request(0,0)
        job.request(3,0)
        self.assertEqual(job.index,0)
        job.request(3,5)
        self.assertIsNone(job.active)
        job.request(3,4)
        self.assertEqual(job.index,1)

    def test_serial(self):
        master,slave = pty.openpty()
        self.addCleanup(os.close,master)
        self.addCleanup(os.close,slave)
        stop = threading.Event()
        job = Pickup(MAT,TASK)
        def read(key):
            return dict(key=key,ts=time.monotonic(),target=dict(x=400,y=300))
        def receive(n):
            result = b""
            while len(result)<n:
                self.assertTrue(select.select([master],[],[],1)[0])
                result += os.read(master,n-len(result))
            return result
        with serial_port(CFG["communication"] | {"device":os.ttyname(slave)}) as fd, redirect_stdout(StringIO()):
            worker = threading.Thread(target=run,args=(fd,job,read,20,stop))
            worker.start()
            try:
                os.write(master,bytes.fromhex("66 01 00 01"))
                self.assertEqual(receive(18),b"".join(qr_frames(TASK)))
                for color in TASK.batch(1):
                    req = bytes([102,3,color,3+color])
                    os.write(master,bytes.fromhex("66 00 00 00")+req)
                    self.assertFalse(select.select([master],[],[],.12)[0])
                    os.write(master,req)
                    self.assertEqual(receive(16),position(color,400,300)*2)
                os.write(master,bytes.fromhex("66 00 00 00 66 03 00 03"))
                self.assertFalse(select.select([master],[],[],.35)[0])
            finally:
                stop.set()
                worker.join(2)
            self.assertFalse(worker.is_alive())
