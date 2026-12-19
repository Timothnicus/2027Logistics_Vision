"""竞赛任务码。四组三位数依次为颜色、环位、颜色、环位。"""
import re
from dataclasses import dataclass

KEYS = ("red", "yellow", "blue", "green", "black", "light_blue")


@dataclass(frozen=True)
class Task:
    colors: tuple
    positions: tuple

    @classmethod
    def parse(cls, text):
        if not re.fullmatch(r"[1-6]{3}\+[123]{3}\+[1-6]{3}\+[123]{3}", text):
            raise ValueError("二维码格式错误，应为四组三位数字")
        a, b, c, d = text.split("+")
        if len(set(a)) != 3 or set(a) != set(c) or set(b) != set(d) or len(set(b)) != 3:
            raise ValueError("两批须为同三种不同颜色，每批环位须为 123 的排列")
        return cls(tuple(int(x)-1 for x in a+c), tuple(map(int, b+d)))

    def batch(self, number):
        return self.colors[3*(number-1):3*number]
