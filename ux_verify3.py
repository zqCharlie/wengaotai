# -*- coding: utf-8 -*-
"""v3.6 十三条整改的界面断言 + 对照截图。

跑法：py312 ux_verify3.py   →  ux_verify3.log + ux_shots\60..67
每条断言对应用户截图里的一条批评，断言写成「可观测事实」，不写主观词。
"""
import ctypes, os, sys, time, tkinter as tk
from ctypes import wintypes
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "src"))
os.environ["APPDATA"] = os.path.join(os.environ["TEMP"], "gw_v36_" + str(int(time.time())))
import main
from PIL import ImageGrab

OUT = os.path.join(HERE, "ux_shots")
os.makedirs(OUT, exist_ok=True)
LOG = []


def say(k, ok, detail=""):
    line = "%s  %-46s %s" % ("PASS" if ok else "FAIL", k, detail)
    print(line)
    LOG.append(line)
    return ok


def pump(r, sec):
    end = time.time() + sec
    while time.time() < end:
        r.update()
        time.sleep(0.02)


u = ctypes.windll.user32
u.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]


def outer(w):
    rc = wintypes.RECT()
    if u.GetWindowRect(int(w.wm_frame(), 16), ctypes.byref(rc)):
        return rc.left, rc.top, rc.right - rc.left, rc.bottom - rc.top
    return w.winfo_rootx(), w.winfo_rooty(), w.winfo_width(), w.winfo_height()


def shot(w, name):
    # 截图前先把这个窗顶到最前并置顶：ImageGrab 抓的是屏幕像素，
    # 后面压着别的程序时抓到的是别人的窗口（上一轮 63 抓成了 WPS）
    try:
        w.lift()
        w.attributes("-topmost", True)
        w.focus_force()
        pump(w, 0.35)
    except Exception:
        pass
    x, y, ww, hh = outer(w)
    ImageGrab.grab(bbox=(x, y, x + ww, y + hh), all_screens=True).save(
        os.path.join(OUT, name + ".png"))
    print("SHOT", name, ww, hh)


try:
    from tkinterdnd2 import TkinterDnD
    r = TkinterDnD.Tk()
except Exception:
    r = tk.Tk()
import traceback


def _tkerr(exc, val, tb):
    print("TKERR", exc.__name__, val)
    traceback.print_tb(tb)


r.report_callback_exception = _tkerr
app = main.App(r)
pump(r, 1.2)
r.geometry("1360x880+0+0")
pump(r, 0.8)

# ---- #1 拖放真的注册上了（依赖在 → 不是被 except 吞掉）
say("1 拖放就绪", getattr(app, "_dnd_ready", False) is True,
    "tkinterdnd2=%s" % ("loaded" if getattr(app, "_dnd_ready", False) else "缺失"))
try:
    kinds = app.drop_cv.tk.call("bind", app.drop_cv._w, "<<Drop>>")
    say("1b 画布绑到 <<Drop>>", bool(kinds), str(kinds)[:40])
except Exception as exc:
    say("1b 画布绑到 <<Drop>>", False, str(exc)[:60])

# ---- #4 菜单与二级菜单字号一致、且不带省略号
def all_menus(bar):
    out = [bar]
    for i in range(bar.index("end") + 1):
        if bar.type(i) == "cascade":
            sub = bar.nametowidget(bar.entrycget(i, "menu"))
            out += all_menus(sub)
    return out


bar = r.nametowidget(r.cget("menu"))
menus = all_menus(bar)
fonts = {str(m.cget("font")) for m in menus}
say("4 菜单字号同源", len(fonts) == 1, " | ".join(sorted(fonts)))
dots = []
for m in menus:
    for i in range(m.index("end") + 1):
        if m.type(i) in ("command", "cascade"):
            lab = m.entrycget(i, "label")
            if "…" in lab or "..." in lab:
                dots.append(lab)
say("4b 菜单项无省略号", not dots, ",".join(dots))

# ---- #3 第一步单栏：拖放区在上、文件列表在下、没有「文件/结构」分段
say("3 无左侧分段控件", getattr(app, "left_seg", "missing") is None)
gi_drop = app.drop_box.grid_info()
gi_list = app.left_box.grid_info()
say("3b 单列堆叠", int(gi_drop.get("column", -1)) == 0 and int(gi_list.get("column", -1)) == 0
    and int(gi_drop.get("row", -1)) == 0 and int(gi_list.get("row", -1)) == 1,
    "drop row0 col0 / list row1 col0")

# ---- #13 右上角设置入口已删
say("13 右上角设置入口", getattr(app, "settings_btn", "missing") is None)

# ---- #5 空列表按 F5 不跑
app.files.clear()
app.start()
say("5 空列表启动被拦", not app.running)

# ---- #12 节点条：宽度跟窗、内容区限宽居中
r.geometry("1920x1200+0+0")
pump(r, 1.0)
st = app.stepper
W = st.winfo_width()
xs = st.node_x()
cw = st.geo.get("CW", 0)
mid = (xs[0] + xs[-1]) / 2.0 if xs else 0
say("12 节点条铺满窗宽", W >= app.px(1400), "W=%d" % W)
say("12b 内容限宽", cw <= app.px(981) and cw >= app.px(979), "CW=%.0f" % cw)
say("12c 节点居中", abs(mid - W / 2.0) <= 2.0, "mid=%.1f W/2=%.1f" % (mid, W / 2.0))
say("8 未到步骤也有字色", st.pal.get("text_muted") is not None)
shot(r, "65-最大化-节点条居中")
r.geometry("1360x880+0+0")
pump(r, 0.8)

# ---- 首屏截图（空）
shot(r, "60-首屏-单栏")

# ---- #2 点示例入口不该弹文件选择
calls = {"add": 0, "demo": 0}
real_add, real_demo = app.add_files, app.open_demo
app.add_files = lambda: calls.__setitem__("add", calls["add"] + 1)
app.open_demo = lambda: calls.__setitem__("demo", calls["demo"] + 1)
app._drop_click(None)
say("2 空白处点=选择文件", calls["add"] == 1 and calls["demo"] == 0,
    "add=%d demo=%d" % (calls["add"], calls["demo"]))
calls.update(add=0, demo=0)
# 直接把「示例」图元的包围盒中心当点击点：Tk 的 current 会命中它
try:
    bb = app.drop_cv.bbox("demo")
    cx, cy = (bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2
    app.drop_cv.event_generate("<Motion>", x=int(cx), y=int(cy))
    pump(r, 0.15)

    class _Ev(object):
        pass

    ev = _Ev()
    ev.x, ev.y = int(cx), int(cy)
    app._drop_click(ev)
    said = (calls["demo"] == 1 and calls["add"] == 0)
    detail = "add=%d demo=%d" % (calls["add"], calls["demo"])
except Exception as exc:
    said, detail = False, str(exc)[:60]
say("2b 点示例=只开示例", said, detail)
app.add_files, app.open_demo = real_add, real_demo

# ---- 加稿：示例一份 + 复制两份，凑够换稿用的三份
app.open_demo()
pump(r, 2.0)
import shutil
base = app.files[0]["path"] if app.files else ""
if base:
    extra = []
    for k in (2, 3):
        dst = os.path.join(os.path.dirname(base), "示例公文_%d.docx" % k)
        if not os.path.exists(dst):
            shutil.copyfile(base, dst)
        extra.append(dst)
    app.add_paths(extra)
    pump(r, 1.2)
say("3c 有稿后入口压条", app.drop_box.winfo_height() <= app.px(96),
    "h=%d" % app.drop_box.winfo_height())
say("11 主按钮文案", app.cta_lbl.cget("text") in ("下一步",), app.cta_lbl.cget("text"))
shot(r, "61-首屏-有文件")

app.wiz.step = 1
app.show_step(1)
pump(r, 0.8)
say("11b 第二步主按钮", app.cta_lbl.cget("text") == "下一步",
    app.cta_lbl.cget("text"))
# v3.7.2 第 1 条：底栏左下不再常驻「N 处需确认」
say("11d 底栏无「需确认」", "需确认" not in (app.status_lbl.cget("text") or ""),
    repr(app.status_lbl.cget("text")))
# v3.7.2 第 4 条：「上一步」是同款描边按钮，不是灰字
say("11e 上一步是按钮", app.back_btn.winfo_class() == "Frame"
    and int(app.back_btn.cget("highlightthickness")) >= 1
    and app.back_btn.winfo_ismapped(),
    "%s ht=%s" % (app.back_btn.winfo_class(), app.back_btn.cget("highlightthickness")))
# v3.7.1 第 5 条：「更多参数」必须在参数卡片内部，不再挂在卡片标题行
say("11c 更多参数在参数框内", app.adv_btn.winfo_parent() == str(app.util_row),
    "parent=%s" % app.adv_btn.winfo_parent())
app._toggle_adv(True)
pump(r, 0.5)
shot(r, "62-第二步-参数展开")
app._toggle_adv(False)
pump(r, 0.5)
mapped = [w for w in app.adv.winfo_children() if w.winfo_ismapped()]
say("9 收起后参数区不再占位", not app.adv.winfo_ismapped(),
    "mapped_child=%d" % len(mapped))
say("9b 收起后摘要行仍在", bool(app.adv_sum.winfo_ismapped()))
say("9c 收起后主按钮仍在", bool(app.cta.winfo_ismapped()))
shot(r, "63-第二步-参数收起")

# ---- 第三步：#10 左栏能换稿、能改判
files = list(app.files)
for i, f in enumerate(files[:3]):
    f["check"] = None
    f["out"] = None
app.wiz.current = 0
app.wiz.step = 2
app.show_step(2)
pump(r, 1.0)
say("10 文档清单可点", len(app.doc_box.winfo_children()) == min(3, len(files)),
    "rows=%d" % len(app.doc_box.winfo_children()))
before = app.wiz.current
if len(files) > 1:
    app._switch_doc(1)
    pump(r, 0.6)
    say("10b 换稿生效", app.wiz.current == 1, "current=%d" % app.wiz.current)
say("10c 结构行可改判", bool(app._struct_cache), "rows=%d" % len(app._struct_cache))
shot(r, "64-第三步-左栏文档与结构")

# ---- #6 设置里的日志开关
app.open_settings()
pump(r, 1.0)
has_chk = hasattr(app, "log_chk") and app.log_chk.winfo_ismapped()
say("6 设置含日志开关", bool(has_chk))
shot(app.settings_win, "66-设置-含日志开关")
if has_chk:
    app.log_chk_var.set(True)
    pump(r, 0.5)
    say("6b 勾上即开抽屉", app.drawer_open is True)
    app.log_chk_var.set(False)
    pump(r, 0.4)
    say("6c 取消即关抽屉", app.drawer_open is False)
app._settings_goto("about")
pump(r, 0.6)
say("7 关于在设置里也有页", app.settings_win.winfo_ismapped())
app.close_settings()
pump(r, 0.4)

# ---- #7 帮助-关于只弹关于
app.open_about()
pump(r, 1.0)
w = getattr(app, "about_win", None)
say("7b 关于独立窗", w is not None and w.winfo_ismapped())
say("7c 关于窗无设置页", getattr(app, "settings_win", None) is None
    or not app.settings_win.winfo_ismapped())
shot(w, "67-关于-独立窗")

# ---------------------------------------------------------------- v3.7 八条
try:
    app.about_win.destroy()
    app.about_win = None
except Exception:
    pass
pump(r, 0.5)
app.jump_step(2)
pump(r, 1.2)
import gw_stepper as GS

say("20 底栏状态可点", bool(app.status_lbl.bind("<Button-1>")),
    "act=%s" % getattr(app, "_status_action", None))
say("20b 第三步无校验面板", getattr(app, "verdict_panel", None) is None
    and not getattr(app, "verdict_body", None))
say("20c 预览挂校验入口", bool(app.pv.check_link.bind("<Button-1>")),
    "shown=%s" % (app.pv.check_link.cget("text") or "-"))

b1 = app.pv._box()
app.pv.set_zoom(1.35)
pump(r, 0.9)
b2 = app.pv._box()
ratio = b2[0] / max(b1[0], 1)
say("21 缩放只改纸面", 1.28 < ratio < 1.42,
    "%dx%d → %dx%d (×%.2f)" % (b1[0], b1[1], b2[0], b2[1], ratio))
cw = app.pv.canvas.winfo_width()
app.pv._pan = [9999, 9999]
app.pv._pan_clamp(b2[0], b2[1], cw, app.pv.canvas.winfo_height())
say("21b 放大后不露白边", abs(app.pv._pan[0]) <= max(0, (b2[0] - cw) / 2.0) + 2,
    "pan=%d cw=%d" % (app.pv._pan[0], cw))
app.pv.set_zoom(1.0)
pump(r, 0.8)

p3w = max(app.pages["prev"].winfo_width(), 1)
pvw = app.pv.winfo_width()
say("22 预览是主区", pvw / float(p3w) > 0.58,
    "pv=%d p3=%d (%.0f%%)" % (pvw, p3w, 100.0 * pvw / p3w))

rows = [w for w in app.inner.winfo_children() if w.winfo_height() > 0]
h = rows[0].winfo_height() if rows else 0
say("23 列表行紧凑", 0 < h <= app.px(60), "h=%d (≤%d)" % (h, app.px(60)))

first_doc = app.doc_box.winfo_children()[0]
labs = [w for w in first_doc.winfo_children() if isinstance(w, tk.Label)]
txt = " ".join(w.cget("text") for w in labs)
say("24 文档名不省略", labs and "…" not in txt, txt)
wrap = max([int(w.cget("wraplength")) for w in labs] or [0])
say("24b 文档名可折两行", wrap >= app.px(200), "wrap=%d" % wrap)

g = GS.TIERS["std"]
say("25 节点字放大", g["num"] >= 14 and g["lbl"] >= 14 and g["d"] >= 32,
    "num=%d lbl=%d d=%d" % (g["num"], g["lbl"], g["d"]))
st = app.stepper
say("25b 节点条更高", st.winfo_height() >= app.px(59),
    "h=%d (≥%.0f)" % (st.winfo_height(), app.px(59)))
shot(r, "68-第三步-预览为主")

# ---- 整页看：窗口全屏 + 只留纸（节点条与左栏都收起）
app.toggle_fullscreen(True)
pump(r, 1.2)
say("26 整页看只留纸", not app.struct_panel.winfo_ismapped()
    and not app.step_wrap.winfo_ismapped() and app.pv._solo is not None,
    "struct=%s step=%s" % (app.struct_panel.winfo_ismapped(),
                           app.step_wrap.winfo_ismapped()))
app.pv.set_zoom(1.6)
pump(r, 1.0)
shot(r, "69-整页看-放大160")
app.pv.set_zoom(1.0)
app.toggle_fullscreen(False)
pump(r, 1.0)
say("26b 退出后左栏回来", app.struct_panel.winfo_ismapped()
    and app.step_wrap.winfo_ismapped())

# ---------------------------------------------------------------- v3.7.1 五条
pump(r, 0.6)


def geom_of():
    out = {}
    for k in ("head", "step_wrap", "body", "foot", "panel", "struct_panel",
              "drop_box", "inner"):
        w = getattr(app, k, None)
        if w is None:
            continue
        out[k] = (w.winfo_x(), w.winfo_y(), w.winfo_width(), w.winfo_height(),
                  int(bool(w.winfo_ismapped())))
    return out


# 27 进出「整页看」后版面必须原样（v3.7.1 第 4 条：全量检查，不能只在一片里对）
for step in (0, 1, 2):
    app.jump_step(step)
    pump(r, 0.9)
    g0 = geom_of()
    app.toggle_fullscreen(True)
    pump(r, 1.0)
    app.toggle_fullscreen(False)
    pump(r, 0.9)
    g1 = geom_of()
    diff = ["%s %s→%s" % (k, g0[k], g1[k]) for k in g0 if g0[k] != g1.get(k)]
    say("27 步骤%d 进出整页看版面不漂" % (step + 1), not diff, "; ".join(diff[:4]) or "none")

# 28 进整页看必须回到 100% 且整页可见（v3.7.1 第 2 条：看不全）
app.jump_step(2)
pump(r, 0.9)
app.pv.set_zoom(1.6)
pump(r, 0.8)
app.toggle_fullscreen(True)
pump(r, 1.4)
bw, bh = app.pv._box()
ch = app.pv.canvas.winfo_height()
say("28 整页看复位 100%", abs(app.pv.zoom - 1.0) < 1e-6, "zoom=%.2f" % app.pv.zoom)
say("28b 整页看得全", bh <= ch - app.px(10),
    "纸高=%d 画布=%d" % (bh, ch))
shot(r, "81-整页看-自动整页")
app.toggle_fullscreen(False)
pump(r, 1.0)

# 29 第一步行用「大小 / 修改时间」填掉名称与状态间的白带
app.jump_step(0)
pump(r, 0.9)
row0 = app.inner.winfo_children()[0]
labels = []


def walk(w):
    for c in w.winfo_children():
        if isinstance(c, tk.Label):
            labels.append(c.cget("text") or "")
        walk(c)


walk(row0)
joined = " | ".join(labels)
say("29 文件行有大小与时间", ("KB" in joined or "MB" in joined) and ":" in joined, joined)
shot(r, "82-第一步-文件行元信息")

# ---------------------------------------------------------------- v3.7.2 七条
app.jump_step(0)
pump(r, 0.8)

# 第 2 条：节点条重设计——标签不再压到底部横线上，节点之间不重叠
st = app.stepper
g = st.geo
say("31 节点条只剩一条浅底轨", len(st.find_withtag("track")) <= 1,
    "track=%d" % len(st.find_withtag("track")))
say("31b 不再画整宽底线", len(st.find_withtag("baseline")) == 0,
    "baseline=%d" % len(st.find_withtag("baseline")))
lab_bottom = g["label_y"] + g["label_line"]
say("32 标签完整落在条内", lab_bottom <= g["H"] - app.px(1),
    "lab_bottom=%.0f H=%d" % (lab_bottom, g["H"]))
slot = g["w"]
say("33 节点间距容得下标签", slot >= g["d"] * 2.6,
    "slot=%.0f d=%d" % (slot, g["d"]))
say("33b 热区不越出条高", g["label_y"] + g["label_line"] + app.px(5) <= g["H"],
    "hot_bottom=%.0f H=%d" % (g["label_y"] + g["label_line"] + app.px(5), g["H"]))

# 第 3 条：自定义规则能改——行内点击传给 _edit 的路径必须带「标准.<preset>.」前缀
spec = main.RulesDialog.GROUPS[0][1][2]          # ("上边距","margins_mm.top",...)
pre = "标准.%s." % getattr(app, "preset_key", "gb9704")
try:
    main.RulesDialog._get(main.R.effective(), pre + spec[1])
    readable = True
except Exception:
    readable = False
raw_ok = True
try:
    main.RulesDialog._get(main.R.effective(), spec[1])
except Exception:
    raw_ok = False
say("34 规则行路径带前缀可取", readable, "%s%s" % (pre, spec[1]))
say("34b 旧的无前缀路径确实取不到", not raw_ok, "（这就是「点行没反应」的根因）")

# 第 6 条：预览进入即自适应（zoom=1.0），左栏可收起/展开
app.jump_step(2)
pump(r, 1.0)
say("35 进预览即按窗口自适应", abs(app.pv.zoom - 1.0) < 1e-6, "zoom=%.2f" % app.pv.zoom)
app.pv.set_zoom(1.4)
pump(r, 0.4)
app.wiz.step = 1
app.show_step(1)
pump(r, 0.4)
app.wiz.step = 2
app.show_step(2)
pump(r, 0.8)
say("35b 再进预览复位 100%", abs(app.pv.zoom - 1.0) < 1e-6, "zoom=%.2f" % app.pv.zoom)
app._toggle_struct(True)
pump(r, 0.5)
say("36 左栏可收起", (not app.struct_panel.winfo_ismapped())
    and app.struct_rail.winfo_ismapped(), "rail=%s" % app.struct_rail.winfo_ismapped())
shot(r, "83-第三步-左栏收起")
app._toggle_struct(False)
pump(r, 0.5)
say("36b 左栏可展开", app.struct_panel.winfo_ismapped())

# 第 7 条：导出后进第 4 步「完成」，点「继续排版」回第一步并清空
nfiles = len(app.files)
app.wiz.step = 2
app.wiz.result[app.wiz.current] = {"ok": True}
app.wiz.stale = False
ok_ex, why_ex = app.wiz.act("export",
                            out=os.path.join(os.environ["APPDATA"], "done_probe.docx"))
say("37 导出动作成功且落到完成步", ok_ex and app.wiz.step == 3,
    "ok=%s why=%s step=%d" % (ok_ex, why_ex, app.wiz.step))
app.show_step(3)
pump(r, 0.8)
say("37b 完成页可见", app.pages["done"].winfo_ismapped())
say("37c 完成页主按钮", app.cta_lbl.cget("text") == "继续排版",
    app.cta_lbl.cget("text"))
say("37d 完成页无上一步", not app.back_btn.winfo_ismapped())
shot(r, "84-第四步-完成")
app.restart_all()
pump(r, 1.0)
say("38 继续排版回第一步", app.wiz.step == 0 and app.cta_lbl.cget("text") == "下一步",
    "step=%d cta=%s" % (app.wiz.step, app.cta_lbl.cget("text")))
say("38b 列表已清空", len(app.files) == 0, "files=%d" % len(app.files))
say("38c 第一步清单也不留旧行", len(app.inner.winfo_children()) <= 1
    and not app.count_bar.winfo_ismapped(),
    "rows=%d（空态只 1 块） count_bar=%s" % (len(app.inner.winfo_children()),
                                            app.count_bar.winfo_ismapped()))
shot(r, "85-继续排版-回到第一步")

with open(os.path.join(HERE, "ux_verify3.log"), "w", encoding="utf-8") as fh:
    fh.write("\n".join(LOG) + "\n")
print("----")
print("FAIL=%d / %d" % (sum(1 for x in LOG if x.startswith("FAIL")), len(LOG)))
os._exit(0)












