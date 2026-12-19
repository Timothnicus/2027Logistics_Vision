"""优先共享旧预览服务的原始帧。独立启动时直接采集 C100。"""
import struct
from threading import Event, Thread, Lock
from time import monotonic
from urllib.request import urlopen

import cv2


class C100:
    def __init__(self, config):
        self.cfg = config
        self.lock = Lock()
        self.latest = None
        self.stop = Event()
        self.thread = None
        self.url = f"http://127.0.0.1:{config['shared_port']}/hsv/frame"

    def shared(self):
        with urlopen(self.url, timeout=1) as response:
            data = response.read(32*1024*1024)
        if len(data) >= 8:
            w, h = struct.unpack_from("<II", data)
            if w and h and len(data) == 8 + 6*w*h:
                return data
        raise ValueError("共享帧格式错误")

    def start(self):
        if self.cfg["shared_port"]:
            try:
                self.shared()
                print("共享相机", self.url, flush=True)
                return
            except (OSError, ValueError):
                pass
        self.thread = Thread(target=self.capture, daemon=True)
        self.thread.start()
        print("直接采集", self.cfg["device"], flush=True)

    def capture(self):
        c = self.cfg
        while not self.stop.is_set():
            cap = cv2.VideoCapture(c["device"], cv2.CAP_V4L2)
            try:
                if cap.isOpened():
                    cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*c["format"]))
                    cap.set(cv2.CAP_PROP_FRAME_WIDTH, c["width"])
                    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, c["height"])
                    cap.set(cv2.CAP_PROP_FPS, c["fps"])
                    cap.set(cv2.CAP_PROP_BUFFERSIZE, 2)
                    while not self.stop.is_set():
                        ok, im = cap.read()
                        if not ok:
                            break
                        self.latest = (monotonic(), im)
            finally:
                self.latest = None
                cap.release()
            self.stop.wait(2)

    def frame(self):
        if self.thread is None:
            return self.shared()
        return self.sample()[1]

    def sample(self):
        """同一共享帧只计一次，防止反复读取静止的缓存满足停留条件。"""
        from hashlib import blake2s
        if self.thread is None:
            ts = monotonic()
            raw = self.shared()
            token = blake2s(raw).digest()
            if getattr(self, "_token", None) != token:
                self._token, self._time = token, ts
            return self._time, raw
        latest = self.latest
        if latest is None:
            raise OSError("没有新帧")
        ts, image = latest
        h, w = image.shape[:2]
        return ts, (struct.pack("<II", w, h) + cv2.cvtColor(image, cv2.COLOR_BGR2RGB).tobytes()
                    + cv2.cvtColor(image, cv2.COLOR_BGR2HSV).tobytes())


def qr_frames(config, shared_port, stop):
    """花雀。共享模式逐帧读取 multipart，独立模式直接采集 USB。"""
    import numpy as np
    if shared_port:
        with urlopen(f"http://127.0.0.1:{shared_port}/qr.mjpg", timeout=2) as stream:
            while not stop.is_set():
                line = stream.readline(256)
                if not line:
                    raise OSError("花雀共享流断开")
                if not line.lower().startswith(b"content-length:"):
                    continue
                size = int(line.split(b":",1)[1])
                if not 0 < size < 4000000 or stream.readline(256).strip():
                    raise ValueError("花雀帧格式错误")
                raw = stream.read(size)
                if len(raw) != size:
                    raise OSError("花雀图像不完整")
                image = cv2.imdecode(np.frombuffer(raw,np.uint8), cv2.IMREAD_COLOR)
                if image is not None:
                    yield image
        return
    cap = cv2.VideoCapture(config["device"], cv2.CAP_V4L2)
    try:
        if not cap.isOpened():
            raise OSError("花雀打开失败")
        cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*config["format"]))
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, config["width"])
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, config["height"])
        cap.set(cv2.CAP_PROP_FPS, config["fps"])
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 2)
        while not stop.is_set():
            ok, image = cap.read()
            if not ok:
                raise OSError("花雀读帧失败")
            yield image
    finally:
        cap.release()
