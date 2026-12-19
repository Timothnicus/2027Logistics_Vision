"""码垛只定位印刷环。仅回传中间环的实测坐标。"""
import cv2
import numpy as np
from vision import ring

ANGLES = np.arange(96) * (2*np.pi/96)
RAYS = np.stack((np.cos(ANGLES), np.sin(ANGLES)), axis=1)


def printed_ring(gray, circle, cfg):
    # 外部同心线沿径向有多次明暗交替，单一物料轮廓不满足此条件。
    x, y, radius = circle
    lo, hi = cfg["radius_px"]
    radii = np.arange(lo - 8, hi + 4)
    points = (RAYS[:, None, :] * radii[None, :, None] + [x, y]).astype(np.float32)
    profile = cv2.remap(gray, points, None, cv2.INTER_LINEAR).astype(np.int16)
    valleys = ((profile[:, :-4] - profile[:, 2:-2] > 30) &
               (profile[:, 4:] - profile[:, 2:-2] > 30))
    # 至少两条不同半径的暗线，忽略连续命中的相邻像素。
    runs = np.count_nonzero(valleys[:, 1:] & ~valleys[:, :-1], axis=1)
    return np.mean(runs >= 2) >= cfg["min_arc_fraction"]


def detect(rgb, cfg):
    trio = ring.detect(rgb, cfg)
    if trio:
        gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
        if all(printed_ring(gray, c, cfg) for c in trio):
            return trio
    return None
