# -*- coding: utf-8 -*-
"""补拍：首屏 / 第二步红头 / 设置-主题 / 设置-关于，用于整改前后对照。"""
import ctypes, os, sys, time, tkinter as tk
from ctypes import wintypes
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "src"))
os.environ["APPDATA"] = os.path.join(os.environ["TEMP"], "gw_fresh_" + str(int(time.time())))
import main
from PIL import ImageGrab

OUT = os.path.join(HERE, "ux_shots")
u = ctypes.windll.user32
u.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]


def outer(w):
    rc = wintypes.RECT()
    if u.GetWindowRect(int(w.wm_frame(), 16), ctypes.byref(rc)):
        return rc.left, rc.top, rc.right - rc.left, rc.bottom - rc.top
    return w.winfo_rootx(), w.winfo_rooty(), w.winfo_width(), w.winfo_height()


def shot(w, name):
    x, y, ww, hh = outer(w)
    ImageGrab.grab(bbox=(x, y, x + ww, y + hh), all_screens=True).save(
        os.path.join(OUT, name + ".png"))
    print("SHOT", name, ww, hh)


def pump(r, sec):
    end = time.time() + sec
    while time.time() < end:
        r.update()
        time.sleep(0.02)


r = tk.Tk()
app = main.App(r)
pump(r, 1.4)
r.geometry("1360x880+0+0")
pump(r, 0.8)
shot(r, "50-首屏")
app.open_demo()
pump(r, 1.8)
app.select_file(0)
app.wiz.step = 1
app.show_step(1)
pump(r, 1.0)
app.set_view(side="header")
pump(r, 0.8)
shot(r, "51-第二步-红头")
app.open_templates()
pump(r, 1.2)
wins = [w for w in r.winfo_children()
        if isinstance(w, tk.Toplevel) and w.winfo_ismapped() and w.winfo_width() > 80]
if wins:
    shot(max(wins, key=lambda x: x.winfo_width() * x.winfo_height()), "52-红头模板库")
for w in r.winfo_children():
    if isinstance(w, tk.Toplevel) and w.winfo_ismapped():
        w.destroy()
pump(r, 0.5)
app.open_settings()
pump(r, 1.2)
shot(app.settings_win, "53-设置-主题")
app._settings_goto("about")
pump(r, 0.8)
shot(app.settings_win, "54-设置-关于")
app.close_settings()
pump(r, 0.5)



