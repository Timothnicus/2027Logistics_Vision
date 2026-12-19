import time
import unittest
from unittest.mock import patch
import cv2
import numpy as np

from config.settings import load
from state_machine import Pickup
from task.task_parser import Task
from vision.qrcode import Consensus, Scanner

CFG = load()
CODE = "354+321+543+213"
TASK = Task.parse(CODE)


class QRTest(unittest.TestCase):
    def test_camera_decoder(self):
        scanner = Scanner({"confirm_frames":3,"max_age_seconds":.5},0)
        qr = cv2.QRCodeEncoder_create().encode(CODE)
        qr = np.pad(qr,6,constant_values=255)
        qr = cv2.resize(qr,None,fx=7,fy=7,interpolation=cv2.INTER_NEAREST)
        frame = cv2.cvtColor(cv2.rotate(qr,cv2.ROTATE_90_CLOCKWISE),cv2.COLOR_GRAY2BGR)
        for i in range(3):
            scanner.process(frame.copy(),time.monotonic())
            self.assertEqual(scanner.snapshot()["code"],CODE if i == 2 else None)
        with patch('vision.qrcode.time.monotonic',return_value=time.monotonic()+1):
            self.assertIsNone(scanner.snapshot()["code"])
        scanner.process(np.full_like(frame,255),time.monotonic())
        self.assertIsNone(scanner.snapshot()["code"])

    def test_consensus(self):
        c = Consensus({"confirm_frames":3,"max_age_seconds":.5})
        for i, text in enumerate([CODE,CODE,"",CODE,"invalid","123+111+123+321",
                                  CODE,"156+123+516+231",CODE,CODE]):
            self.assertIsNone(c.accept(text,i*.1))
        self.assertIsNone(c.accept(CODE,2))
        self.assertIsNone(c.accept(CODE,2.1))
        self.assertEqual(c.accept(CODE,2.2),TASK)

    def test_task_lock(self):
        job = Pickup(CFG["material"])
        self.assertEqual(job.request(1,0),())
        job.request(0,0)
        self.assertEqual(job.scanned(TASK),())
        self.assertIsNone(job.task)
        job.request(1,0)
        frames = (bytes.fromhex("66 01 03 05 04 05 04 03 77"),
                  bytes.fromhex("66 08 03 02 01 02 01 03 77"))
        self.assertEqual(job.scanned(TASK),frames)
        self.assertEqual(job.request(1,0),frames)
        job.request(0,0)
        job.request(3,1)
        self.assertIsNone(job.active)
        job.request(3,2)
        self.assertEqual(job.active,2)
        self.assertEqual(job.plan,(2,4,3))
        job2 = Pickup(CFG["material"],batch=2)
        job2.request(3,4)
        self.assertEqual(job2.scanned(TASK),())
        self.assertEqual(job2.plan,(4,3,2))
        self.assertEqual(job2.active,4)
