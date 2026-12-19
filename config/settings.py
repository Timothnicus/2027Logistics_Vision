"""所有模块共用 settings.json。页面保存仅更新被选中的颜色。"""
import json
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock

FILE = Path(__file__).with_name("settings.json")
COLORS = dict(red="红色", yellow="黄色", blue="蓝色", green="绿色", black="黑色", light_blue="浅蓝色")
LOCK = Lock()


def validate(entry):
    lo, hi = entry["lower"], entry["upper"]
    for row in (lo, hi):
        if not isinstance(row, list) or len(row) != 3 or any(
            type(v) is not int or not 0 <= v <= limit
            for v, limit in zip(row, (179, 255, 255))
        ):
            raise ValueError("HSV 范围错误")
    # H 为环形，lower > upper 表示跨越 179/0。
    if lo[1] > hi[1] or lo[2] > hi[2] or type(entry["calibrated"]) is not bool:
        raise ValueError("上下限或标定状态错误")


def load():
    cfg = json.loads(FILE.read_text(encoding="utf8"))
    for key in COLORS:
        validate(cfg["material"]["hsv"][key])
    dark = cfg["material"]["overrides"]["black"].get("dark_v_max")
    if dark is not None and (type(dark) is not int or not 0 <= dark <= 255):
        raise ValueError("黑色暗部上限须在 0–255 内")
    return cfg


def save(color, lower, upper, previous):
    if color not in COLORS:
        raise ValueError("未知颜色")
    with LOCK:
        cfg = load()
        colors = cfg["material"]["hsv"]
        if colors[color] != previous:
            raise FileExistsError("该颜色已被其他页面或编辑器修改，请刷新")
        entry = {**colors[color], "lower": lower, "upper": upper, "calibrated": True}
        validate(entry)
        colors[color] = entry
        # 保持数值数组和每种颜色在单行，方便手动编辑。
        def pretty(obj, level=0):
            if not isinstance(obj, dict) or level >= 3:
                return json.dumps(obj, ensure_ascii=False, allow_nan=False)
            pad = "  " * level
            rows = [f'{pad}  {json.dumps(k, ensure_ascii=False)}: {pretty(v, level+1)}'
                    for k, v in obj.items()]
            return "{\n" + ",\n".join(rows) + "\n" + pad + "}"
        content = pretty(cfg) + "\n"
        with NamedTemporaryFile("w", dir=FILE.parent, encoding="utf8", delete=False) as f:
            f.write(content)
        Path(f.name).replace(FILE)
        return entry


def markdown():
    mat = load()["material"]
    rows = ["# C100 六色物料 HSV 标定", "",
            "H 为 0–179，S、V 为 0–255。H 下限大于上限时跨越 179/0。", "",
            "| 物料 | 下限 H,S,V | 上限 H,S,V | 状态 |", "|---|---|---|---|"]
    for key, name in COLORS.items():
        e = mat["hsv"][key]
        status = "已标定" if e["calibrated"] else "未标定，仅供试调"
        rows.append(f'| {name} | {e["lower"]} | {e["upper"]} | {status} |')
    dark = mat["overrides"]["black"].get("dark_v_max")
    if dark is not None:
        rows.extend(["", f"黑色附加暗部区间 [0, 0, 0] 至 [179, 255, {dark}]，取两个区间的并集。"])
    return "\n".join(rows) + "\n"
