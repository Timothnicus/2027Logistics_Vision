"""--run 启动整场视觉应答。默认启动标定及检测服务。--grab 显式启动一次三件原料区任务。"""
import argparse
import json
import time
from urllib.request import Request, urlopen
from vision.qrcode import Scanner
from http.server import ThreadingHTTPServer
from camera.camera_manager import C100
from config.settings import load, COLORS
from web.preview import Handler
from communication.serial_manager import serial_port, observe, run
from task.task_parser import Task, KEYS
from state_machine import Pickup


def serve(cfg):
    with ThreadingHTTPServer(("127.0.0.1", cfg["web"]["port"]), Handler) as server:
        camera = server.camera = C100(cfg["camera"])
        camera.start()
        shared = cfg["camera"]["shared_port"] if camera.thread is None else 0
        scanner = server.scanner = Scanner(cfg["qr"], shared)
        scanner.start()
        print(f"http://127.0.0.1:{server.server_port}/qr", flush=True)
        try:
            server.serve_forever()
        finally:
            scanner.stop.set()
            camera.stop.set()
            scanner.join(timeout=2)
            if camera.thread:
                camera.thread.join(timeout=2)


def read_qr(port, action=None):
    url = f"http://127.0.0.1:{port}/qr"
    req = Request(url+"/"+action, data=b"", headers={"X-HSV":"1"}) if action else url+".json"
    with urlopen(req,timeout=.5) as r:
        code = json.load(r)["code"]
    if not code:
        return None
    task = Task.parse(code)
    print("任务码",code,flush=True)
    for i in (1,2):
        print(f"第 {i} 批", " → ".join(COLORS[KEYS[c]] for c in task.batch(i)),flush=True)
    return task


def grab(cfg, args):
    port = cfg["web"]["port"]
    def scan():
        return read_qr(port,"lock")

    serial = cfg["communication"].copy()
    if args.device:
        serial["device"] = args.device
    print(f"第 {args.batch} 批 · {serial['device']} · 等待扫码或物料请求，Ctrl+C 停止")
    try:
        with serial_port(serial) as fd:
            task = read_qr(port, "reset" if args.batch == 1 else "resume")
            job = Pickup(cfg["material"], task, args.batch)
            run(fd, job, lambda key: observe(port,key), serial["send_hz"], scan=scan)
    except BlockingIOError:
        raise SystemExit("串口被占用。若旧监视器仍在运行，执行 systemctl --user stop visual1217-serial")


def race(cfg, args):
    from communication.serial_manager import run_race
    from state_machine import Race
    from vision.race import RaceVision

    serial = cfg["communication"].copy()
    if args.device:
        serial["device"] = args.device
    vision = RaceVision(cfg)
    try:
        vision.start()
        with serial_port(serial) as fd:
            print(f"视觉就绪 · {serial['device']} · {serial['baudrate']} 8N1 · IDLE 等待底盘请求",flush=True)
            run_race(fd, Race(cfg), vision.observe, serial["send_hz"])
    except BlockingIOError:
        raise SystemExit("串口已占用，请先退出单项 --ring、--stack 或 --grab 程序")
    finally:
        vision.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--run", action="store_true", help="整场视觉状态机，按底盘请求自动切换")
    modes.add_argument("--stack-preview", action="store_true", help="仅预览码垛定位")
    modes.add_argument("--stack", action="store_true", help="码垛时仅回传2号环坐标")
    modes.add_argument("--ring-preview", action="store_true", help="仅预览色环定位，不打开串口")
    modes.add_argument("--ring", action="store_true", help="预览并应答底盘色环请求")
    modes.add_argument("--grab",action="store_true",help="启动物料抓取串口应答")
    modes.add_argument("--scan",action="store_true",help="等待花雀确认一个任务码，打印后退出，不打开串口")
    parser.add_argument("--batch",choices=[1,2],type=int,default=1)
    parser.add_argument("--device",help="覆盖串口设备")
    args = parser.parse_args()
    try:
        cfg = load()
        if args.run:
            race(cfg, args)
        elif args.stack or args.stack_preview:
            from web.ring import serve_ring
            serve_ring(cfg, args, mode="stack")
        elif args.ring or args.ring_preview:
            from web.ring import serve_ring
            serve_ring(cfg, args)
        elif args.scan:
            print("等待花雀识别任务码，Ctrl+C 取消")
            while not read_qr(cfg["web"]["port"]):
                time.sleep(.1)
        elif args.grab:
            grab(cfg,args)
        else:
            serve(cfg)
    except KeyboardInterrupt:
        print("已退出")
    except (ValueError,OSError) as e:
        raise SystemExit(str(e))
