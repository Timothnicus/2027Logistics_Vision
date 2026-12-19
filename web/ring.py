"""预览与串口共享同一次检测，浏览器关闭时仍然工作。"""
import struct
import time
from threading import Thread
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

import cv2
import numpy as np

from camera.camera_manager import C100
from communication.serial_manager import serial_port, run_ring
from communication.protocol import RING_CMD, STACK_CMD
from vision.ring import detect


class Stream:
    def __init__(self, camera, cfg, stacking=False):
        self.stacking = stacking
        self.detect = detect
        if stacking:
            from vision import stack
            self.detect = stack.detect
        self.cam = camera
        self.cfg = cfg
        self.latest = (0, None, None)

    def update(self):
        previous = None
        while not self.cam.stop.is_set():
            try:
                ts, raw = self.cam.sample()
                if struct.unpack_from("<II", raw) != (800, 600):
                    raise ValueError("C100 需设置为 800×600")
                if ts == previous:
                    self.cam.stop.wait(.01)
                    continue
                rgb = np.frombuffer(raw, np.uint8, offset=8).reshape(2,600,800,3)[0]
                self.latest = ts, self.detect(rgb, self.cfg), rgb
                previous = ts
            except (OSError, ValueError, cv2.error) as exc:
                print("C100 读取失败", exc, flush=True)
                self.latest = (0, None, None)
                previous = None
                self.cam.stop.wait(.5)

    def snapshot(self):
        result = self.latest
        if time.monotonic()-result[0] > self.cfg["max_age_seconds"]:
            return 0, None, None
        return result

    def image(self):
        _, trio, rgb = self.snapshot()
        center = tuple(self.cfg["center_px"])
        view = (cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR) if rgb is not None
                else np.zeros((600,800,3), np.uint8))
        label = "NO FRAME" if rgb is None else "WAITING FOR 3 RINGS"
        if trio:
            for i, (x,y,r) in enumerate(trio, 1):
                color = (60,255,90) if i == 2 else (0,180,255)
                cv2.circle(view,(x,y),r,color,2)
                cv2.circle(view,(x,y),3,color,-1)
                cv2.putText(view,str(i),(x-8,y-r-8),0,.8,color,2)
            x,y = trio[1][:2]
            label = f"2: ({x}, {y})   dx={x-center[0]:+d} dy={y-center[1]:+d}"
        cv2.drawMarker(view,center,(255,230,0),cv2.MARKER_CROSS,24,2)
        cv2.rectangle(view,(0,0),(800,42),(24,24,24),-1)
        cv2.putText(view,label,(12,30),0,.8,(255,255,255),2)
        return cv2.imencode(".jpg",view)[1].tobytes()


class Handler(BaseHTTPRequestHandler):
    def log_request(self, *args):
        pass

    def do_GET(self):
        if self.path == "/":
            mode = "串口应答" if self.server.live else "仅预览 · 串口关闭"
            center = tuple(self.server.stream.cfg["center_px"])
            title = "码垛 · 2 号色环定位" if self.server.stream.stacking else "2 号色环定位"
            data = f"""<!doctype html><meta charset="utf-8"><title>C100 {title}</title>
            <body style="background:#111820;color:white;font:16px sans-serif;margin:4vh auto;max-width:800px">
            <h2>C100 · {title}</h2><p>{mode}　目标 {center}　绿色圆点为实测中心，青色十字为目标</p>
            <img style="width:100%" onload="setTimeout(()=>this.src='/frame.jpg',80)" src="/frame.jpg">""".encode()
            mime = "text/html; charset=utf-8"
        elif self.path == "/frame.jpg":
            data = self.server.stream.image()
            mime = "image/jpeg"
        else:
            return self.send_error(404)
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def serve_ring(cfg, args, mode="ring"):
    port = cfg[mode]["preview_port"]
    camera = C100(cfg["camera"])
    with ThreadingHTTPServer(("127.0.0.1", port), Handler) as server:
        server.live = getattr(args, mode)
        stream = server.stream = Stream(camera, cfg[mode], stacking=(mode == "stack"))
        camera.start()
        Thread(target=stream.update, daemon=True).start()
        print(f"色环预览 http://127.0.0.1:{port}/", flush=True)
        try:
            if not server.live:
                server.serve_forever()
                return
            serial = cfg["communication"].copy()
            if args.device:
                serial["device"] = args.device
            try:
                with serial_port(serial) as fd:
                    serve_serial(server, stream, serial, fd)
            except BlockingIOError:
                raise SystemExit("串口已占用，请先退出原色环或抓取程序")
        finally:
            camera.stop.set()


def serve_serial(server, stream, serial, fd):
    Thread(target=server.serve_forever, daemon=True).start()
    command = STACK_CMD if stream.stacking else RING_CMD
    print(serial["device"], f"等待请求 66 {command:02X} 00 {command:02X}", flush=True)
    try:
        run_ring(fd, lambda: stream.snapshot()[:2], serial["send_hz"], command)
    finally:
        server.shutdown()
