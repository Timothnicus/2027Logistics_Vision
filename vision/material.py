"""HSV 分割，逐轮廓筛选，再按面积选择目标。"""
import cv2
import numpy as np


def detect(hsv, key, cfg):
    param = cfg["hsv"][key]
    lo, hi = tuple(param["lower"]), tuple(param["upper"])
    if lo[0] > hi[0]:
        mask = cv2.bitwise_or(cv2.inRange(hsv, lo, (179, *hi[1:])),
                              cv2.inRange(hsv, (0, *lo[1:]), hi))
    else:
        mask = cv2.inRange(hsv, lo, hi)
    limits = cfg | cfg["overrides"].get(key, {})
    # 极暗区域的 S 值不稳定。黑色附加低 V 区间，同时保留实测反光阈值。
    if key == "black" and limits.get("dark_v_max") is not None:
        dark = cv2.inRange(hsv, (0,0,0), (179,255,limits["dark_v_max"]))
        mask = cv2.bitwise_or(mask, dark)
    for op, size in ((cv2.MORPH_OPEN, 3), (cv2.MORPH_CLOSE, 5)):
        mask = cv2.morphologyEx(mask, op, cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(size,size)))
    filtered = np.zeros_like(mask)
    candidates = []
    for c in cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]:
        area = cv2.contourArea(c)
        if not limits["min_area_px2"] <= area <= limits["max_area_px2"]:
            continue
        x,y,w,h = cv2.boundingRect(c)
        if x == 0 or y == 0 or x+w == mask.shape[1] or y+h == mask.shape[0]:
            continue  # 被画面截断的物体质心不可靠
        _, radius = cv2.minEnclosingCircle(c)
        fill = area / (np.pi * radius**2)
        if fill < limits["min_fill_ratio"]:
            continue
        cv2.drawContours(filtered,[c],-1,255,cv2.FILLED)
        m = cv2.moments(c)
        candidates.append(dict(x=round(m["m10"]/area), y=round(m["m01"]/area),
                               area=area, fill=round(fill,3), radius=round(radius)))
    best = max(candidates, key=lambda t:t["area"], default=None)
    return best, filtered, len(candidates)


class StillGate:
    """只在起始时要求静止。开始对中后目标在图像中会移动。"""
    def __init__(self, cfg):
        self.cfg = cfg
        self.reset()

    def reset(self):
        self.last = self.start = self.anchor = None
        self.tracking = False

    def update(self, ts, point):
        if point is None:
            self.reset()
            return False
        if self.last is not None:
            if ts <= self.last:
                return False
            if ts-self.last > self.cfg["max_gap_seconds"]:
                self.reset()
        self.last = ts
        if not self.tracking:
            if self.anchor is None or max(abs(x-y) for x,y in zip(point,self.anchor)) > self.cfg["still_radius_px"]:
                self.anchor, self.start = point, ts
            self.tracking = ts-self.start >= self.cfg["still_seconds"] - 1e-9
        return self.tracking
