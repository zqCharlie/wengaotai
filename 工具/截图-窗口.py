# -*- coding: utf-8 -*-
"""拍单个窗口的截图：按标题认窗口，用 PrintWindow 直接取窗口自己的像素。

为什么不用抓屏：这台机器 DPI 125%，抓屏会因为窗口矩形与实际绘制区错位、
或被别的窗口压住，把别人的界面一起拍进来。PrintWindow(PW_RENDERFULLCONTENT)
让窗口自己画一遍到内存位图，既不串窗也不受遮挡。

用法：
    python 工具\截图-窗口.py "<标题片段>" <输出png> [bmp|png]
"""
import ctypes
import os
import sys
from ctypes import wintypes

import win32con
import win32gui
import win32ui
from PIL import Image


def 实物化():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def 抓窗口(hwnd):
    l, t, r, b = win32gui.GetWindowRect(hwnd)
    w, h = r - l, b - t
    if w < 50 or h < 50:
        raise RuntimeError("窗口尺寸异常：%r" % ((l, t, r, b),))
    hdc = win32gui.GetWindowDC(hwnd)
    src = win32ui.CreateDCFromHandle(hdc)
    mem = src.CreateCompatibleDC()
    bmp = win32ui.CreateBitmap()
    bmp.CreateCompatibleBitmap(src, w, h)
    mem.SelectObject(bmp)
    # 2 = PW_RENDERFULLCONTENT：Win8.1+ 才会把子窗口（Tk 的控件）真正画进内存位图
    ok = ctypes.windll.user32.PrintWindow(hwnd, mem.GetSafeHdc(), 2)
    if not ok:
        ctypes.windll.user32.PrintWindow(hwnd, mem.GetSafeHdc(), 0)
    info = bmp.GetInfo()
    buf = bmp.GetBitmapBits(True)
    img = Image.frombuffer("RGB", (info["bmWidth"], info["bmHeight"]), buf, "raw", "BGRX", 0, 1)
    win32gui.DeleteObject(bmp.GetHandle())
    mem.DeleteDC()
    src.DeleteDC()
    win32gui.ReleaseDC(hwnd, hdc)
    return img


def main():
    if len(sys.argv) < 3:
        print("用法：python 截图-窗口.py <窗口标题片段> <输出png>")
        return 2
    want, out = sys.argv[1], os.path.abspath(sys.argv[2])
    实物化()

    找到 = []

    def 回调(h, _):
        if not win32gui.IsWindowVisible(h):
            return
        t = win32gui.GetWindowText(h)
        if want in t:
            找到.append((h, t))

    win32gui.EnumWindows(回调, None)
    if not 找到:
        print("没找到窗口：", want)
        return 1
    h, title = 找到[0]
    try:
        win32gui.SetForegroundWindow(h)
    except Exception:
        pass
    img = 抓窗口(h)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    img.save(out)
    print("截图：%s（%dx%d）%s" % (out, img.width, img.height, title))
    return 0


if __name__ == "__main__":
    sys.exit(main())
