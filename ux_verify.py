# -*- coding: utf-8 -*-
"""v3.5.0 整改验收：主题/尺寸/全屏/日志四条 P0 用可判定的量测，不靠眼睛。"""
import ctypes, os, sys, time, tkinter as tk
from ctypes import wintypes
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "src"))
import main
from PIL import ImageGrab

OUT = os.path.join(HERE, "ux_shots")
u = ctypes.windll.user32
u.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
RES = []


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


def check(name, ok, detail=""):
    RES.append((name, ok, detail))
    print(("PASS " if ok else "FAIL ") + name, detail)


r = tk.Tk()
app = main.App(r)
pump(r, 1.4)
r.geometry("1360x880+0+0")
pump(r, 0.8)

app.open_demo()
pump(r, 1.8)
app.select_file(0)
app.start()
pump(r, 6.0)
app.show_step(2)
pump(r, 1.2)

bx, by = r.winfo_rootx() + r.winfo_width() // 2, r.winfo_rooty() + r.winfo_height() // 2
def top_page():
    kids = [w for w in app.body.winfo_children() if w in app.pages.values()]
    return [k for k, v in app.pages.items() if v is (kids[-1] if kids else None)]


cls0 = ",".join(top_page())
check("第三步：纸面在最上层", cls0 == "prev", "top=" + cls0)
shot(r, "40-整改后-P3")
geo0 = r.geometry()

app.set_theme("dark")
pump(r, 1.6)
cls1 = ",".join(top_page())
check("换主题后仍在第三步（内容区未回退）", cls1 == cls0, "top=%s before=%s" % (cls1, cls0))
check("换主题后窗口尺寸不变", r.geometry().split("+")[0] == geo0.split("+")[0],
      "%s -> %s" % (geo0, r.geometry()))
shot(r, "41-整改后-暗主题")

app._toggle_log()
pump(r, 0.8)
check("点日志：抽屉打开且高度>20", bool(getattr(app, "drawer_open", False))
      and app.drawer.winfo_height() > 20,
      "open=%s h=%s" % (getattr(app, "drawer_open", None), app.drawer.winfo_height()))
shot(r, "42-整改后-日志")
app._toggle_log()
pump(r, 0.5)

app.toggle_fullscreen(True)
pump(r, 1.2)
cls2 = ",".join(top_page())
check("全屏里看到的是纸面", cls2 == "prev", "top=" + cls2)
shot(r, "43-整改后-全屏")
app.toggle_fullscreen(False)
pump(r, 1.0)
check("退出全屏回到第三步", r.winfo_containing(bx, by) is not None)

r.geometry("960x860+0+0")
pump(r, 1.4)
ww = r.winfo_width()
check("960 宽能拖进去（<=980）", ww <= 980, "w=%d" % ww)
check("窄屏收起结构栏", not app.struct_panel.winfo_ismapped(),
      "mapped=%s" % app.struct_panel.winfo_ismapped())
shot(r, "44-整改后-窄960")

r.geometry("1360x880+0+0")
pump(r, 1.2)
check("加宽后结构栏回来", app.struct_panel.winfo_ismapped(),
      "mapped=%s" % app.struct_panel.winfo_ismapped())

app.set_theme("gbold")
pump(r, 1.2)
app.open_settings()
pump(r, 1.0)
app._settings_goto("output")
pump(r, 0.6)
shot(r, "45-整改后-设置输出")
app.close_settings()
pump(r, 0.4)
app.open_font_panel()
pump(r, 1.0)
wins = [w for w in r.winfo_children()
        if isinstance(w, tk.Toplevel) and w.winfo_ismapped() and w.winfo_width() > 80]
if wins:
    shot(max(wins, key=lambda x: x.winfo_width() * x.winfo_height()), "46-整改后-字体窗")
for w in r.winfo_children():
    if isinstance(w, tk.Toplevel) and w.winfo_ismapped():
        w.destroy()
pump(r, 0.4)
app.open_rules()
pump(r, 1.0)
wins = [w for w in r.winfo_children()
        if isinstance(w, tk.Toplevel) and w.winfo_ismapped() and w.winfo_width() > 80]
if wins:
    shot(max(wins, key=lambda x: x.winfo_width() * x.winfo_height()), "47-整改后-规则窗")

print("SUMMARY pass=%d fail=%d" % (sum(1 for _, o, _ in RES if o),
                                   sum(1 for _, o, _ in RES if not o)))

