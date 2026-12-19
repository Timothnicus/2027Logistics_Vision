"""全程视觉输入。优先共享现有服务，无服务时直接打开双相机。"""
import json
import struct
import time
from http.client import HTTPException
from urllib.request import urlopen

import cv2
import numpy as np

from camera.camera_manager import C100
from task.task_parser import KEYS
from vision import material, ring, stack
from vision.qrcode import Scanner


class RaceVision:
    def __init__(self, cfg):
        self.cfg = cfg
        self.scanner = None
        self.camera = C100(cfg["camera"])
        self.qr_url = f"http://127.0.0.1:{cfg['web']['port']}/qr.json"
        self.error_at = 0

    def qr_snapshot(self):
        if self.scanner:
            return self.scanner.snapshot()
        with urlopen(self.qr_url,timeout=.25) as r:
            return json.load(r)

    def start(self):
        try:
            info = self.qr_snapshot()
            if "code" not in info:
                raise ValueError("未找到扫码服务")
        except (OSError, ValueError, HTTPException):
            self.camera.start()
            shared = self.cfg["camera"]["shared_port"] if self.camera.thread is None else 0
            self.scanner = Scanner(self.cfg["qr"], shared)
            self.scanner.start()
            print("花雀扫码线程启动", flush=True)
        else:
            print("共享扫码服务", self.qr_url, flush=True)
            # 8081 可直接采集，也可转发 8080 的帧。优先走较短路径。
            try:
                self.camera.shared()
            except (OSError, ValueError, HTTPException):
                self.camera = C100(dict(self.cfg["camera"], shared_port=self.cfg["web"]["port"]))
                self.camera.shared()
            print("共享 C100", self.camera.url, flush=True)

    def close(self):
        self.camera.stop.set()
        if self.scanner:
            self.scanner.stop.set()
            self.scanner.join(timeout=2)
        if self.camera.thread:
            self.camera.thread.join(timeout=2)

    def observe(self, job):
        try:
            if job.mode == "qr":
                if job.task:
                    return None
                info = self.qr_snapshot()
                if info.get("code") and info.get("ts",0) >= job.started:
                    return info["code"]
                return None
            ts, raw = self.camera.sample()
            if struct.unpack_from("<II",raw) != (800,600):
                raise ValueError("需要 800×600 的 C100 画面")
            rgb,hsv = np.frombuffer(raw,np.uint8,offset=8).reshape(2,600,800,3)
            return ts, self.point(job, rgb, hsv)
        except (ValueError, OSError, HTTPException, cv2.error) as exc:
            if time.monotonic()-self.error_at > 1:
                print("图像不可用，暂停回传",exc,flush=True)
                self.error_at = time.monotonic()
            return None

    def point(self, job, rgb, hsv):
        cfg = self.cfg[job.mode]
        if job.mode == "material":
            key = KEYS[job.color]
            if not cfg["hsv"][key]["calibrated"]:
                return None
            obj, _, _ = material.detect(hsv,key,cfg)
            return (obj["x"],obj["y"]) if obj else None
        detector = {"ring":ring.detect, "stack":stack.detect}[job.mode]
        trio = detector(rgb,cfg)
        return tuple(trio[1][:2]) if trio else None
