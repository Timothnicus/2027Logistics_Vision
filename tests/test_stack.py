import os
import pty
import select
import threading
import time
import unittest

import cv2
import numpy as np
from config.settings import load
from vision.stack import detect
from communication.serial_manager import run_ring, serial_port


class TestStack(unittest.TestCase):
    def setUp(self):
        self.cfg = load()
        self.scene = np.full((600,800,3),210,np.uint8)
        for i, rgb in enumerate([(175,20,20),(20,25,170),(20,150,30)]):
            x = 200 + 190*i
            for r in [42,48,55,62]:
                cv2.circle(self.scene,(x,315),r,(20,20,20),2,cv2.LINE_AA)
            cv2.circle(self.scene,(x+16,320),31,rgb,-1)

    def test_offset_and_missing(self):
        trio = detect(self.scene,self.cfg["stack"])
        self.assertIsNotNone(trio)
        x,y,_ = trio[1]
        self.assertLessEqual(abs(x-390),4)
        self.assertLessEqual(abs(y-315),4)
        gray = cv2.cvtColor(self.scene, cv2.COLOR_RGB2GRAY)
        monochrome = cv2.cvtColor(gray, cv2.COLOR_GRAY2RGB)
        self.assertEqual(detect(monochrome, self.cfg["stack"]), trio)
        self.scene[:,300:480] = 210
        cv2.circle(self.scene,(406,320),55,(20,25,170),-1)
        self.assertIsNone(detect(self.scene,self.cfg["stack"]))

    def test_only_middle_xy(self):
        master, slave = pty.openpty()
        self.addCleanup(os.close,slave)
        self.addCleanup(os.close,master)
        trio = ([210,300,54],[400,300,54],[590,300,54])
        current = [trio]
        with serial_port(dict(device=os.ttyname(slave),baudrate=921600)) as fd:
            def loop():
                try:
                    run_ring(fd,lambda:(time.monotonic(),current[0]),20,command=7)
                except OSError:
                    pass
            t = threading.Thread(target=loop,daemon=True)
            t.start()
            try:
                os.write(master,bytes.fromhex("66 04 00 04"))
                self.assertFalse(select.select([master],[],[],.1)[0])
                os.write(master,bytes.fromhex("66 07 00 07"))
                for _ in range(2):
                    self.assertTrue(select.select([master],[],[],1)[0])
                    self.assertEqual(os.read(master,7),bytes.fromhex("66 05 01 90 01 2c 77"))
                current[0] = None
                self.assertFalse(select.select([master],[],[],.14)[0])
                os.write(master,bytes.fromhex("66 00 00 00"))
                time.sleep(.07)
                current[0] = trio
                self.assertFalse(select.select([master],[],[],.1)[0])
            finally:
                self.doCleanups()
                t.join(1)
