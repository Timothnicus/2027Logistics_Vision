"""MC02 USART1。按运行代码的颜色枚举与 HMI 显示顺序编码。"""
import struct
RING_CMD = 0x04
STACK_CMD = 0x07


def requests(buf):
    while len(buf) >= 4:
        head, cmd, target, check = buf[:4]
        if head != 0x66 or check != (cmd+target) & 255:
            del buf[0]
            continue
        del buf[:4]
        yield cmd, target


def qr_frames(task):
    # MC02 309890a：0x01 返回两批颜色，0x08 返回两批环位。
    return (bytes([0x66, 1, *(i+1 for i in task.colors), 0x77]),
            bytes([0x66, 8, *task.positions, 0x77]))


def position(color, x, y):
    if not (0 <= color < 6 and 0 <= x < 800 and 0 <= y < 600):
        raise ValueError("物料编号或坐标越界")
    return struct.pack(">BBBhhB", 0x66, 3, color, x, y, 0x77)


def ring_position(x, y):
    if not (0 <= x < 800 and 0 <= y < 600):
        raise ValueError("色环坐标越界")
    return struct.pack(">BBhhB", 0x66, 5, x, y, 0x77)
