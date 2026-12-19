"""Linux USART1 串口，按请求启动，串口读写仅由本循环执行。"""
import fcntl
import json
import os
import select
import termios
import time
import tty
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
from communication.monitor import mirror

_observer = ContextVar("serial_observer", default=None)
from datetime import datetime
from urllib.request import urlopen
from communication.protocol import requests, RING_CMD
from task.task_parser import KEYS


def log(tag, data):
    publish = _observer.get()
    if publish:
        publish(tag, data)
    print(datetime.now().strftime("%H:%M:%S.%f")[:-3], tag, data.hex(" ").upper(), flush=True)


@contextmanager
def serial_port(cfg, passive=False):
    with (nullcontext() if passive else mirror(cfg["device"])) as publish:
        token = _observer.set(publish)
        try:
            with _open_port(cfg, passive) as fd:
                yield fd
        finally:
            _observer.reset(token)


@contextmanager
def _open_port(cfg, passive):
    access = os.O_RDONLY if passive else os.O_RDWR
    fd = os.open(cfg["device"], os.O_NOCTTY | os.O_NONBLOCK | access)
    try:
        deadline = time.monotonic() + (0 if passive else .4)
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(.01)
        tty.setraw(fd)
        attrs = termios.tcgetattr(fd)
        attrs[2] &= ~(termios.CRTSCTS | termios.CSTOPB | termios.PARENB | termios.CSIZE)
        attrs[2] |= termios.CS8 | termios.CLOCAL | termios.CREAD
        attrs[4] = attrs[5] = getattr(termios, "B"+str(cfg["baudrate"]))
        termios.tcsetattr(fd, termios.TCSANOW, attrs)
        termios.tcflush(fd, termios.TCIFLUSH)
        yield fd
    finally:
        os.close(fd)


def observe(port, key):
    try:
        with urlopen(f"http://127.0.0.1:{port}/detect?color={key}", timeout=.12) as r:
            data = json.load(r)
        if data.get("calibrated"):
            return data
    except (ValueError, OSError):
        pass
    return None


def transmit(fd, frame):
    if os.write(fd, frame) != len(frame):
        raise OSError("串口写入不完整")
    termios.tcdrain(fd)
    log("TX", frame)


def transmit_task(fd, frames):
    for i, frame in enumerate(frames):
        if i:
            time.sleep(.025)  # 两个独立 DMA 空闲帧
        transmit(fd,frame)


def run(fd, job, read_target, hz, stop=None, scan=None):
    buf = bytearray()
    due = 0
    previous = None
    last_status = None
    while stop is None or not stop.is_set():
        wait = .05 if job.active is None else max(0, due-time.monotonic())
        if select.select([fd], [], [], wait)[0]:
            raw = os.read(fd,4096)
            if not raw:
                raise OSError("串口断开")
            log("RX",raw)
            buf.extend(raw)
            for cmd, target in requests(buf):
                transmit_task(fd,job.request(cmd,target))
        if job.pending and scan:
            task = scan()
            # 扫码时若已有新的底盘命令，先处理新命令，防止空闲后仍应答。
            if select.select([fd],[],[],0)[0]:
                continue
            if task:
                transmit_task(fd,job.scanned(task))
        if previous != job.message:
            print(job.message,flush=True)
            previous = job.message
        if job.active is None or time.monotonic() < due:
            continue
        due = time.monotonic()+1/hz
        obs = read_target(KEYS[job.active])
        # 处理图像期间若底盘改变任务，先读指令，丢弃这次结果。
        if select.select([fd],[],[],0)[0]:
            continue
        frame = job.sample(obs, time.monotonic())
        if frame:
            transmit(fd, frame)
            last_status = None
        else:
            status = "等待静止" if obs and obs["target"] else "无有效目标，暂停回传"
            if last_status != status:
                print(status, flush=True)
                last_status = status


def run_ring(fd, observe_ring, hz, command=RING_CMD):
    """只应答指定定位请求。收到空闲或其他任务就停止回传。"""
    from communication.protocol import ring_position
    buf = bytearray()
    active = False
    due = 0
    last_ts = None
    while True:
        wait = max(0, due-time.monotonic()) if active else None
        if select.select([fd], [], [], wait)[0]:
            raw = os.read(fd, 4096)
            if not raw:
                raise OSError("串口断开")
            log("RX", raw)
            buf.extend(raw)
            for cmd, target in requests(buf):
                active = (cmd, target) == (command, 0)
        if not active or time.monotonic() < due:
            continue
        due = time.monotonic() + 1/hz
        ts, trio = observe_ring()
        if not trio or ts == last_ts or select.select([fd], [], [], 0)[0]:
            continue
        transmit(fd, ring_position(*trio[1][:2]))
        last_ts = ts


def run_race(fd, job, observe_state, hz, stop=None):
    """串口只有一个读写者。处理图像后先检查是否切换任务。"""
    buf = bytearray()
    due = 0
    last_notice = 0
    while stop is None or not stop.is_set():
        wait = min(.05, max(0, due-time.monotonic())) if job.active else .05
        if select.select([fd], [], [], wait)[0]:
            raw = os.read(fd,4096)
            if not raw:
                raise OSError("串口断开")
            log("RX",raw)
            buf.extend(raw)
            for cmd, target in requests(buf):
                before = job.started
                job.request(cmd,target,time.monotonic())
                if job.started != before:
                    due = last_notice = 0
        if not job.active or time.monotonic() < due:
            continue
        due = time.monotonic() + 1/hz
        obs = observe_state(job)
        if select.select([fd],[],[],0)[0]:
            continue
        now = time.monotonic()
        frames = job.reply(obs,now)
        if frames:
            transmit_task(fd,frames)
            last_notice = now
        elif now-last_notice >= 1:
            print(job.mode.upper(), "等待有效识别结果", flush=True)
            last_notice = now
