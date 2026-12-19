"""按真实请求推进视觉任务。空闲帧不能证明抓取成功。"""
from task.task_parser import KEYS, Task
from communication.protocol import position, qr_frames, ring_position, RING_CMD, STACK_CMD
from vision.material import StillGate


class Pickup:
    def __init__(self, cfg, task=None, batch=1):
        self.task = task
        self.batch = batch
        self.pending = None
        self.plan = task.batch(batch) if task else ()
        self.index = 0
        self.active = None
        self.reported = False
        self.gate = StillGate(cfg)
        self.age = cfg["max_age_seconds"]
        self.message = "等待底盘请求"

    def scanned(self, task):
        if self.pending is None or self.task is not None:
            return ()
        self.task = task
        self.plan = task.batch(self.batch)
        return self.request(*self.pending)

    def request(self, cmd, target):
        if cmd == 3 and target == self.active and target is not None:
            return ()
        self.active = None
        self.gate.reset()
        self.pending = None
        if self.task is None and ((cmd,target) == (1,0) or (cmd == 3 and target < len(KEYS))):
            self.pending = (cmd,target)
            self.message = "等待花雀确认任务码"
            return ()
        if (cmd,target) == (1,0):
            self.message = "回传已锁定的二维码任务"
            return qr_frames(self.task)
        if (cmd,target) == (0,0):
            self.message = "空闲，等待下一次请求"
            return ()
        if cmd != 3 or target >= len(KEYS):
            self.message = f"暂停，未处理任务 {cmd:#04x} 目标 {target}"
            return ()
        # 只有上个目标已回传、且收到下一颜色的明确请求才推进。
        # 同色重试（包括空闲后重试）保持当前序号。整批只服务三个槽位。
        if self.reported and self.index < 2 and target == self.plan[self.index+1]:
            self.index += 1
            self.reported = False
        if target != self.plan[self.index]:
            self.message = f"顺序冲突，期望 {self.plan[self.index]}，收到 {target}，不回传"
            return ()
        self.active = target
        self.message = f"第 {self.index+1}/3 件 {KEYS[target]}，等待稳定"
        return ()

    def sample(self, obs, now):
        if self.active is None:
            return
        if not obs or obs["key"] != KEYS[self.active] or not 0 <= now-obs["ts"] <= self.age:
            self.gate.reset()
            return
        target = obs["target"]
        point = (target["x"],target["y"]) if target else None
        if self.gate.update(obs["ts"], point):
            self.reported = True
            return position(self.active,*point)


class Race:
    """整场共用一个实例。底盘按任务码选色和切换批次，重发请求不会推进任务。"""
    def __init__(self, cfg):
        self.cfg = cfg
        self.mode = "idle"
        self.color = None
        self.task = None
        self.gate = StillGate(cfg["material"])
        self.last_ts = None
        self.started = 0
        self.pending = False

    def request(self, cmd, target, now):
        modes = {(0,0): "idle", (1,0): "qr", (RING_CMD,0): "ring", (STACK_CMD,0): "stack"}
        if cmd == 3 and 0 <= target < len(KEYS):
            mode, color = "material", target
        else:
            mode, color = modes.get((cmd,target)), None
        if mode is None:
            print(f"未支持的请求 {cmd:02X} {target:02X}，暂停回传", flush=True)
            mode = "idle"
        if mode == "qr":
            self.pending = True
        elif mode == self.mode and color == self.color:
            return
        else:
            self.pending = False
        if (mode,color) != (self.mode,self.color):
            self.started = now
            self.last_ts = None
            self.gate.reset()
            self.mode, self.color = mode, color
            print("状态", mode.upper(), KEYS[color] if color is not None else "", flush=True)

    @property
    def active(self):
        return self.pending or self.mode in ("material","ring","stack")

    def reply(self, observation, now):
        if not self.active:
            return ()
        if self.mode == "qr":
            if self.task is None:
                if not observation:
                    return ()
                self.task = Task.parse(observation)
                print("已锁定任务码", observation, flush=True)
            self.pending = False
            return qr_frames(self.task)
        if observation is None:
            self.gate.reset()
            return ()
        ts, point = observation
        if ts < self.started or not 0 <= now-ts <= self.cfg[self.mode]["max_age_seconds"]:
            self.gate.reset()
            return ()
        if self.last_ts is not None and ts <= self.last_ts:
            return ()
        self.last_ts = ts
        if self.mode == "material":
            if not self.gate.update(ts,point):
                return ()
            return (position(self.color,*point),)
        return (ring_position(*point),) if point else ()
