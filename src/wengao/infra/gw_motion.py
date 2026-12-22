# -*- coding: utf-8 -*-
"""动效与无障碍降级（B11-5）。

三条规矩：
1. 时长只用 gw_tokens.DURATION 的三档（fast/base/slow），曲线只有一条 EASE；
2. 系统关了动画（SPI_GETCLIENTAREAANIMATION = 0）或用户手动勾了「减少动效」，
   所有时长归零——状态变化照旧可见，只是瞬时到位，不能变成「点了没反应」；
3. 系统开了高对比（SPI_GETHIGHCONTRAST），描边转实色、次文提深一档、阴影去掉。

这里只管「怎么动」，不管动什么。谁想动谁自己 Tween。
"""

import ctypes
import time

# SystemParametersInfo 的取值（Win32 文档固定值，不随后续系统变）
SPI_GETCLIENTAREAANIMATION = 0x1042   # pvParam: BOOL，界面动画是否允许
SPI_GETHIGHCONTRAST = 0x0042          # pvParam: HIGHCONTRAST 结构
HCF_HIGHCONTRASTON = 0x00000001


def _spi_int(index):
    """读一个整数型系统参数；读不到返回 None（不猜）"""
    try:
        from ctypes import wintypes
        val = ctypes.c_int(0)
        ok = ctypes.windll.user32.SystemParametersInfoW(
            index, 0, ctypes.byref(val), 0)
        return int(val.value) if ok else None
    except Exception:
        return None


def system_animations_on():
    """系统「在 Windows 中显示动画」是否开启。读不到就当开启"""
    v = _spi_int(SPI_GETCLIENTAREAANIMATION)
    return True if v is None else bool(v)


def system_high_contrast():
    """系统高对比主题是否开启。读不到就当关闭"""
    try:
        class HIGHCONTRAST(ctypes.Structure):
            _fields_ = [("cbSize", ctypes.c_uint),
                        ("dwFlags", ctypes.c_uint),
                        ("lpszDefaultScheme", ctypes.c_wchar_p)]
        hc = HIGHCONTRAST()
        hc.cbSize = ctypes.sizeof(HIGHCONTRAST)
        ok = ctypes.windll.user32.SystemParametersInfoW(
            SPI_GETHIGHCONTRAST, hc.cbSize, ctypes.byref(hc), 0)
        if not ok:
            return False
        return bool(hc.dwFlags & HCF_HIGHCONTRASTON)
    except Exception:
        return False


def _bezier(t, x1=0.2, y1=0.0, x2=0.0, y2=1.0):
    """cubic-bezier(x1,y1,x2,y2) 在进度 t 处的值：先解 x(s)=t，再取 y(s)"""
    if t <= 0.0:
        return 0.0
    if t >= 1.0:
        return 1.0

    def bx(s):
        return 3 * (1 - s) ** 2 * s * x1 + 3 * (1 - s) * s * s * x2 + s ** 3

    def by(s):
        return 3 * (1 - s) ** 2 * s * y1 + 3 * (1 - s) * s * s * y2 + s ** 3

    lo, hi = 0.0, 1.0
    for _ in range(18):
        mid = (lo + hi) / 2.0
        if bx(mid) < t:
            lo = mid
        else:
            hi = mid
    return by((lo + hi) / 2.0)


def ease(p):
    """标准曲线 cubic-bezier(0.2, 0, 0, 1)"""
    return _bezier(p)


class Tween:
    """一个控件上的一个动画；同一个控件重复触发时，新的一次把旧的顶掉。"""

    def __init__(self, widget):
        self.w = widget
        self.token = 0

    def cancel(self):
        self.token += 1

    def run(self, ms, step, done=None, curve=None):
        """step(进度 0..1) 每帧调一次；ms<=0 表示瞬时（减少动效）"""
        self.cancel()
        token = self.token
        curve = curve or ease
        if ms <= 0:
            try:
                step(1.0)
                if done:
                    done()
            except Exception:
                pass
            return
        t0 = time.perf_counter()

        def tick():
            if token != self.token:
                return
            p = (time.perf_counter() - t0) * 1000.0 / ms
            try:
                step(1.0 if p >= 1.0 else curve(p))
                if p >= 1.0:
                    if done:
                        done()
                    return
            except Exception:
                return
            try:
                self.w.after(16, tick)
            except Exception:
                pass

        try:
            tick()
        except Exception:
            pass
