"""三环按画面横坐标排序，仅返回唯一可信组合。"""
from itertools import combinations
from math import dist

import cv2
import numpy as np


def select_trio(circles, cfg):
    low, high = cfg["spacing_px"]
    found = None
    for a, b, c in combinations(sorted(circles, key=lambda v: v[0]), 3):
        if not a[0] < b[0] < c[0]:
            continue
        radii = [v[2] for v in (a, b, c)]
        if max(radii)-min(radii) > cfg["max_radius_spread_px"]:
            continue
        if not all(low <= d <= high for d in (dist(a[:2], b[:2]), dist(b[:2], c[:2]))):
            continue
        midpoint = ((a[0]+c[0])/2, (a[1]+c[1])/2)
        if dist(b[:2], midpoint) > cfg["max_midpoint_error_px"]:
            continue
        if found is not None:
            return None
        found = (a, b, c)
    return found


def detect(rgb, cfg):
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    blur = cv2.GaussianBlur(gray, (5, 5), 1.3)
    lo, hi = cfg["radius_px"]
    circles = cv2.HoughCircles(blur, cv2.HOUGH_GRADIENT, 1,
                               cfg["spacing_px"][0]*0.8, param1=cfg["canny"],
                               param2=cfg["votes"], minRadius=lo, maxRadius=hi)
    if circles is None:
        return None
    return select_trio(np.rint(circles[0]).astype(int).tolist(), cfg)
