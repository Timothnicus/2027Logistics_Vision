"""串口空闲时只接收。联调程序独占串口时通过本地套接字观察。"""
import argparse
import fcntl
import os
import select
import socket
import struct
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from communication.protocol import requests


def paths(device):
    folder = Path(os.environ.get("XDG_RUNTIME_DIR", Path.home()/".cache")) / "logistics-serial"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    base = folder / str(os.stat(device).st_rdev)
    return str(base)+".lock", str(base)+".sock"


@contextmanager
def mirror(device):
    """先申请独占权。观察端不在线或来不及接收时，绝不阻塞控制循环。"""
    lock, address = paths(device)
    with open(lock, "a") as token, socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
        fcntl.flock(token, fcntl.LOCK_EX | fcntl.LOCK_NB)
        sock.setblocking(False)
        def publish(tag, data):
            try:
                sock.sendto(tag.encode()+data, address)
            except OSError:
                pass
        yield publish


def listen(cfg):
    from communication.serial_manager import serial_port
    device = cfg["device"]
    lock, address = paths(device)
    buf = bytearray()
    def show(tag, data=b""):
        stamp = datetime.now().strftime("%H:%M:%S.%f")[:-3]
        note = ""
        if tag == "RX":
            buf.extend(data)
            for cmd, target in requests(buf):
                note += {(4,0):"  色环请求", (7,0):"  码垛请求", (0,0):"  空闲"}.get(
                    (cmd,target),f"  其他请求 {cmd:02X} {target:02X}")
        if tag == "TX" and len(data)==7 and data[:2]==b"\x66\x05":
            x,y = struct.unpack(">hh",data[2:6])
            note = f"  2号环 ({x}, {y})"
        print(stamp, tag, data.hex(" ").upper(), note, flush=True)

    with open(lock,"a") as token, open(lock+".listener","a") as owner, socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM) as sock:
        fcntl.flock(owner,fcntl.LOCK_EX|fcntl.LOCK_NB)
        Path(address).unlink(missing_ok=True)
        sock.bind(address)
        def busy():
            try:
                fcntl.flock(token,fcntl.LOCK_SH|fcntl.LOCK_NB)
            except BlockingIOError:
                return True
            fcntl.flock(token,fcntl.LOCK_UN)
            return False
        def drain():
            while select.select([sock],[],[],0)[0]:
                msg = sock.recv(8192)
                show(msg[:2].decode(),msg[2:])
        show(f"{device} · {cfg['baudrate']} 8N1 · RX 底盘→PC / TX PC→底盘")
        try:
            while True:
                if busy():
                    buf.clear()
                    show("联调监听 · 串口由视觉程序管理")
                    while busy():
                        select.select([sock],[],[],.1)
                        drain()
                    drain()
                try:
                    with serial_port(cfg, passive=True) as fd:
                        buf.clear()
                        show("只接收 · 等待底盘请求，不发送")
                        while not busy():
                            if select.select([fd],[],[],.03)[0]:
                                data = os.read(fd,4096)
                                if not data:
                                    raise OSError("串口断开")
                                show("RX",data)
                except BlockingIOError:
                    time.sleep(.1)
        finally:
            Path(address).unlink(missing_ok=True)


if __name__ == "__main__":
    from config.settings import load
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device")
    args = parser.parse_args()
    cfg = load()["communication"]
    if args.device:
        cfg["device"] = args.device
    try:
        listen(cfg)
    except KeyboardInterrupt:
        pass
    except OSError as exc:
        raise SystemExit(f"监听停止 {exc}")
