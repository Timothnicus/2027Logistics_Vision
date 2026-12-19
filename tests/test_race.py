import os
import pty
import select
import threading
import time
import unittest

import cv2
import numpy as np

from communication.serial_manager import run_race, serial_port
from config.settings import load
from state_machine import Race
from vision.race import RaceVision

CODE = "354+321+543+213"
QR = bytes.fromhex("66 01 03 05 04 05 04 03 77 66 08 03 02 01 02 01 03 77")


class TestRace(unittest.TestCase):
    def setUp(self):
        self.cfg = load()
        self.job = Race(self.cfg)

    def test_retries_and_loss(self):
        j = self.job
        j.request(1,0,0)
        j.request(0,0,.1)
        self.assertFalse(j.reply(CODE,.2))
        self.assertIsNone(j.task)
        j.request(3,2,1)
        for ts in (1,1.1,1.2):
            j.request(3,2,ts)
            frames = j.reply((ts,(400,300)),ts)
            self.assertEqual(bool(frames),ts==1.2)
        self.assertFalse(j.reply((1.2,(400,300)),1.21))
        self.assertFalse(j.reply((1.3,None),1.3))
        self.assertFalse(j.reply((1.4,(400,300)),1.4))
        j.request(4,0,2)
        self.assertFalse(j.reply((1.99,(400,300)),2))
        self.assertFalse(j.reply((2,(400,300)),2.5))
        j.request(7,0,3)
        self.assertEqual(j.mode,"stack")
        self.assertFalse(j.reply((3,None),3))
        j.request(7,1,4)
        self.assertFalse(j.active)

    def test_two_rounds(self):
        master, slave = pty.openpty()
        self.addCleanup(os.close,master)
        self.addCleanup(os.close,slave)
        stop = threading.Event()
        vision = RaceVision(self.cfg)
        observed = []
        def observe(j):
            if j.mode == "qr":
                return CODE if not j.task else None
            observed.append((j.mode,j.color))
            rgb = np.full((600,800,3),210,np.uint8)
            if j.mode == "material":
                hsv = cv2.cvtColor(rgb,cv2.COLOR_RGB2HSV)
                color = {2:(118,200,200),3:(60,200,200),4:(98,40,90)}[j.color]
                cv2.circle(hsv,(405,280),43,color,-1)
            else:
                for x in (200,390,580):
                    for r in (42,48,55,62):
                        cv2.circle(rgb,(x,315),r,(20,20,20),2,cv2.LINE_AA)
                    if j.mode == "stack":
                        cv2.circle(rgb,(x+16,320),31,(20,25,170),-1)
                hsv = None
            return time.monotonic(),vision.point(j,rgb,hsv)

        def read(n):
            data = b""
            while len(data)<n:
                self.assertTrue(select.select([master],[],[],2)[0],self.job.mode)
                data += os.read(master,n-len(data))
            return data

        def idle():
            os.write(master,bytes.fromhex("66 00 00 00"))
            time.sleep(.08)
            self.assertFalse(select.select([master],[],[],.03)[0])

        with serial_port(dict(device=os.ttyname(slave),baudrate=921600)) as fd:
            t = threading.Thread(target=run_race,args=(fd,self.job,observe,20,stop),daemon=True)
            t.start()
            try:
                os.write(master,bytes.fromhex("66 04 00 FF 66 01"))
                time.sleep(.04)
                self.assertFalse(select.select([master],[],[],0)[0])
                os.write(master,bytes.fromhex("00 01"))
                self.assertEqual(read(18),QR)
                os.write(master,bytes.fromhex("66 01 00 01"))
                self.assertEqual(read(18),QR)
                idle()
                for batch,colors in enumerate(((2,4,3),(4,3,2))):
                    for color in colors:
                        os.write(master,bytes([0x66,3,color,3+color]))
                        self.assertEqual(read(8),bytes([0x66,3,color,1,149,1,24,0x77]))
                        idle()
                    for cmd in (4, 7 if batch else 4):
                        os.write(master,bytes([0x66,0,0,0,0x66,cmd,0,cmd]))
                        frame = read(7)
                        self.assertEqual(observed[-1],("stack" if cmd==7 else "ring",None))
                        self.assertEqual(frame[:2],b"\x66\x05")
                        self.assertEqual(frame[-1],0x77)
                        for i,expected in [(2,390),(4,315)]:
                            self.assertLessEqual(abs(int.from_bytes(frame[i:i+2],"big")-expected),4)
                        idle()
            finally:
                stop.set()
                t.join(1)
