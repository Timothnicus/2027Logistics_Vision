import json
import base64
import struct
import cv2
import numpy as np
from urllib.parse import urlsplit, parse_qs
from vision.material import detect
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from config import settings

PAGE = Path(__file__).with_name("hsv.html")


class Handler(BaseHTTPRequestHandler):
    def log_request(self, code="-", size="-"):
        if not self.path.startswith(("/hsv/frame","/detect?","/qr.json")):
            super().log_request(code, size)

    def reply(self, body, mime="application/json", status=200):
        if isinstance(body, dict):
            body = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if mime.startswith("text/markdown"):
            self.send_header("Content-Disposition", 'attachment; filename="C100_HSV.md"')
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        try:
            if self.path in ("/", "/hsv"):
                self.reply(PAGE.read_bytes(), "text/html; charset=utf-8")
            elif self.path == "/qr":
                self.reply(PAGE.with_name("qr.html").read_bytes(), "text/html; charset=utf-8")
            elif urlsplit(self.path).path == "/qr.json":
                self.reply(self.server.scanner.snapshot("view=1" in self.path))
            elif self.path == "/material":
                self.reply(PAGE.with_name("material.html").read_bytes(), "text/html; charset=utf-8")
            elif self.path.startswith("/detect?"):
                self.detect(parse_qs(urlsplit(self.path).query))
            elif self.path == "/hsv/config":
                mat = settings.load()["material"]
                self.reply({"names": settings.COLORS, "colors": mat["hsv"],
                            "black_dark": mat["overrides"]["black"].get("dark_v_max")})
            elif self.path == "/hsv/frame":
                self.reply(self.server.camera.frame(), "application/octet-stream")
            elif self.path == "/C100_HSV.md":
                self.reply(settings.markdown().encode(), "text/markdown; charset=utf-8")
            else:
                self.send_error(404)
        except ConnectionResetError:
            pass
        except (ValueError, OSError, TypeError, KeyError):
            self.send_error(503)

    def detect(self, query):
        key = query["color"][0]
        if key not in settings.COLORS:
            return self.send_error(400)
        cfg = settings.load()["material"]
        with self.server.camera.lock:
            ts, raw = self.server.camera.sample()
        w,h = struct.unpack_from("<II",raw)
        if (w,h) != (800,600):
            return self.send_error(503,"Expected 800x600")
        rgb,hsv = np.frombuffer(raw,np.uint8,offset=8).reshape(2,h,w,3)
        target,mask,count = detect(hsv,key,cfg)
        data = dict(ts=ts,key=key,target=target,count=count,
                    calibrated=cfg["hsv"][key]["calibrated"])
        if "view" in query:
            view = cv2.cvtColor(rgb,cv2.COLOR_RGB2BGR)
            cv2.drawMarker(view,tuple(cfg["center_px"]),(240,220,0),cv2.MARKER_CROSS,22,2)
            if target:
                pt = (target["x"],target["y"])
                cv2.circle(view,pt,target["radius"],(30,255,100),2)
                cv2.drawMarker(view,pt,(0,0,255),cv2.MARKER_CROSS,18,2)
            both = np.hstack([view,cv2.cvtColor(mask,cv2.COLOR_GRAY2BGR)])
            data["image"] = base64.b64encode(cv2.imencode(".jpg",both)[1]).decode()
        self.reply(data)

    def do_POST(self):
        if (self.headers.get("X-HSV") != "1"
                or self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}"):
            return self.send_error(403)
        if self.path in ("/qr/reset", "/qr/lock", "/qr/resume"):
            scanner = self.server.scanner
            if self.path == "/qr/reset":
                scanner.locked = None
            elif self.path == "/qr/lock":
                scanner.locked = scanner.snapshot()["code"]
            return self.reply({"code": scanner.locked})
        if self.path != "/hsv/save":
            return self.send_error(404)
        try:
            n = int(self.headers.get("Content-Length", 0))
            if not 0 < n <= 4096:
                raise ValueError
            obj = json.loads(self.rfile.read(n))
            result = settings.save(obj["color"], obj["lower"], obj["upper"], obj["previous"])
        except FileExistsError as exc:
            return self.reply({"error": str(exc)}, status=409)
        except (ValueError, KeyError, TypeError, OSError):
            return self.reply({"error": "保存失败，请检查阈值和配置文件"}, status=400)
        self.reply(result)
