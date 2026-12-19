"""花雀扫码线程，预览与串口使用同一份验证结果。"""
import base64
import threading
import time
from http.client import HTTPException

import cv2
import numpy as np

from camera.camera_manager import qr_frames
from config.settings import COLORS
from task.task_parser import Task, KEYS


def describe(task):
    return [{"colors": [COLORS[KEYS[i]] for i in task.batch(n)],
             "positions": task.positions[(n-1)*3:n*3]} for n in (1,2)]


class Consensus:
    def __init__(self, cfg):
        self.need = cfg["confirm_frames"]
        self.max_age = cfg["max_age_seconds"]
        self.last = None
        self.count = 0
        self.ts = 0

    def accept(self, text, ts):
        code = text.strip()
        try:
            task = Task.parse(code)
        except ValueError:
            self.last, self.count = None, 0
            return None
        if code != self.last or ts-self.ts > self.max_age:
            self.count = 0
        self.last, self.ts = code, ts
        self.count += 1
        return task if self.count >= self.need else None


class Scanner(threading.Thread):
    def __init__(self, cfg, shared_port):
        super().__init__(daemon=True)
        self.cfg = cfg
        self.shared_port = shared_port
        self.stop = threading.Event()
        self.locked = None
        self.latest = None
        self.detector = cv2.QRCodeDetector()
        self.consensus = Consensus(cfg)

    def process(self, image, ts):
        try:
            text, corners, _ = self.detector.detectAndDecode(image)
        except (cv2.error, UnicodeError):
            text, corners = "", None
        task = self.consensus.accept(text,ts)
        if corners is not None:
            cv2.polylines(image,[np.int32(corners.reshape(-1,2))],True,
                          (80,240,100) if task else (0,190,255),3,cv2.LINE_AA)
        state = "已确认" if task else ("确认中" if self.consensus.count else
                                    ("非比赛任务码" if text else "未识别到二维码"))
        info = dict(ts=ts, state=state, count=min(self.consensus.count,self.consensus.need),
                    code=self.consensus.last if task else None, batches=describe(task) if task else [])
        self.latest = info, image

    def snapshot(self, view=False):
        sample = self.latest
        result = dict(required=self.consensus.need, state="等待花雀画面",
                      code=None, batches=[], count=0)
        if sample and time.monotonic()-sample[0]["ts"] <= self.consensus.max_age:
            result.update(sample[0])
            if view:
                result["image"] = base64.b64encode(cv2.imencode(".jpg",sample[1])[1]).decode()
        return result

    def run(self):
        while not self.stop.is_set():
            try:
                for frame in qr_frames(self.cfg,self.shared_port,self.stop):
                    self.process(frame,time.monotonic())
            except (ValueError, OSError, HTTPException, cv2.error) as error:
                print("花雀重连",error,flush=True)
            self.latest = None
            self.consensus = Consensus(self.cfg)
            self.stop.wait(1)
