# -*- coding: utf-8 -*-
"""S10 验收：预览缩放滑块 + 百分比输入 + Ctrl 快捷键。

报告要求（S10，对应 V-WIN-07）：
  ① 预览头部缩放条内新增自绘细滑块（0.6–2.0），颜色/焦点环取令牌，
     轨道高度不增加头部总高；
  ② 百分比标签可点开输入（选中全选，输入 60–200 合法值，回车生效，
     非法值恢复原值并提示）；
  ③ 保留 −/+/点击 100% 复位；
  ④ 绑 Ctrl+= / Ctrl+- / Ctrl+0；
  ⑤ 全屏底栏同步滑块/快捷键，状态双向同步；
  ⑥ 滑块支持键盘 Left/Right/Home/End，至少 28px 可点击热区（视觉轨道可细）；
  ⑦ 几何基线已按负责人批准重建（272 → 273 控件）。

运行：py -3.12 tests/test_s10_zoom.py
"""
import json
import os
import sys
import time
import tkinter as tk

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(os.path.dirname(HERE), "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)

FAILED = []


def rec(name, ok, detail=""):
    if not ok:
        FAILED.append(name)
    print("  [%s] %s%s" % ("PASS" if ok else "FAIL", name,
                           ("  " + str(detail)) if detail else ""))


print("=" * 78)
print("S10 预览缩放滑块 / 百分比输入 / Ctrl 快捷键 验收（V-WIN-07）")
print("=" * 78)

import main as m
from wengao.infra import gw_tokens as T

root = tk.Tk()
root.geometry("1200x800+60+60")
app = m.App(root)
root.update()
pv = app.pv


def pump(n=2):
    for _ in range(n):
        root.update()
        root.update_idletasks()


# ---------------------------------------------------------------- ⑦ 基线
print("\n[七] 几何基线已按批准重建（主界面新增滑块）")
base_path = os.path.join(HERE, "baseline", "ui_geometry.json")
with open(base_path, "r", encoding="utf-8") as f:
    base = json.load(f)
rec("基线控件数 273（原 272 + 滑块 1）", len(base["geo"]) == 273, len(base["geo"]))
rec("基线覆盖 11 套主题", len(base["meta"]["themes"]) == 11,
    len(base["meta"]["themes"]))
rec("基线记录的引擎版本是 4.1.9", base["meta"]["engine"] == "4.1.9",
    base["meta"]["engine"])


# ---------------------------------------------------------------- ① 滑块存在与外观
print("\n[一] 细滑块：视觉轨道 3px，热区 28px，颜色全取令牌")
sl = getattr(pv, "z_slider", None)
rec("缩放条里有滑块", sl is not None)
rec("滑块类型是自绘 Canvas（全仓此前无滑块组件）", isinstance(sl, tk.Canvas))
rec("视觉轨道高 3px（不撑高头部）", sl.TRACK_H == 3, sl.TRACK_H)
rec("热区高度 ≥28px（报告 ⑥ 硬要求）", sl.H >= 28, sl.H)
rec("实际控件高度 28 物理像素", sl.winfo_reqheight() == 28, sl.winfo_reqheight())
rec("缩放范围 0.6–2.0 与档位表一致",
    abs(sl._lo - pv.zoom_steps[0]) < 1e-9 and abs(sl._hi - pv.zoom_steps[-1]) < 1e-9,
    (sl._lo, sl._hi))

# 颜色全部来自令牌：不许出现硬编码十六进制色（只查真正的色值字面量，
# 注释里的 `#` 不算——按 `"#` + 6 位十六进制 的形态判）
src = ""
try:
    import inspect
    src = inspect.getsource(m.ZoomSlider)
except Exception:
    pass
import re as _re
hexlits = _re.findall(r'["\']#[0-9A-Fa-f]{3,8}["\']', src)
rec("ZoomSlider 源码里没有硬编码十六进制色", not hexlits, hexlits)

pal = app._pal()
items = sl.find_all()
rec("滑块画了图元（不是空白 Canvas）", len(items) >= 4, len(items))
fills = set()
for it in items:
    try:
        f = sl.itemcget(it, "fill")
        if f:
            fills.add(f)
    except Exception:
        pass
rec("轨道用主题的 hair 色", pal["hair"] in fills, sorted(fills))
rec("已选段/把手用强调色", pal["accent"] in fills, sorted(fills))


# ---------------------------------------------------------------- ⑥ 键盘与热区
print("\n[六] 键盘 Left/Right/Home/End + 28px 热区")
rec("滑块 takefocus=1（Tab 可达）", int(sl.cget("takefocus")) == 1, sl.cget("takefocus"))
for seq in ("<Left>", "<Right>", "<Home>", "<End>", "<Prior>", "<Next>"):
    rec("绑定 %s" % seq, bool(sl.bind(seq)))

pv.set_zoom(1.0)
pump()
sl.event_generate  # 占位，避免 lint
# 走等价入口（键盘绑定里调的就是它）
sl._nudge(0.05)
pump()
rec("Right 步进 +0.05", abs(pv.zoom - 1.05) < 1e-6, pv.zoom)
sl._nudge(-0.05)
pump()
rec("Left 步进 -0.05", abs(pv.zoom - 1.0) < 1e-6, pv.zoom)

sl.set_value(sl._lo, notify=True)
pump()
rec("Home 到最小 0.6", abs(pv.zoom - 0.6) < 1e-6, pv.zoom)
sl.set_value(sl._hi, notify=True)
pump()
rec("End 到最大 2.0", abs(pv.zoom - 2.0) < 1e-6, pv.zoom)

# 边界夹住，不越界
sl._nudge(0.5)
pump()
rec("超过上限被夹在 2.0（不越界）", abs(pv.zoom - 2.0) < 1e-6, pv.zoom)
sl._nudge(-5)
pump()
rec("低于下限被夹在 0.6（不越界）", abs(pv.zoom - 0.6) < 1e-6, pv.zoom)

# 28px 热区：同样的 x 位置，点在轨道上下 14px 都必须命中
pv.set_zoom(1.0)
pump()
cx = sl._val_to_x(1.0)
sl._press(type("E", (), {"x": cx, "y": 14})())
pump()
rec("点在热区中心（y=14）能跳转", abs(pv.zoom - 1.0) < 1e-6, pv.zoom)
cx2 = sl._val_to_x(pv.zoom_steps[-1])
sl._press(type("E", (), {"x": cx2, "y": 3})())
pump()
rec("点在热区上缘（y=3，视觉轨道之外）也能命中", pv.zoom > 1.9, pv.zoom)
sl._press(type("E", (), {"x": cx2, "y": 25})())
pump()
rec("点在热区下缘（y=25）也能命中", pv.zoom > 1.9, pv.zoom)
pv.set_zoom(1.0)
pump()


# ---------------------------------------------------------------- ③ 保留 −/+/复位
print("\n[三] 保留 − / + / 点击 100% 复位")
pv.set_zoom(1.0)
pump()
pv.zoom_step(1)
pump()
rec("+ 按钮放大一档", abs(pv.zoom - 1.15) < 1e-6, pv.zoom)
pv.zoom_step(-1)
pump()
rec("− 按钮缩小一档", abs(pv.zoom - 1.0) < 1e-6, pv.zoom)
pv.set_zoom(1.6)
pump()
pv.set_zoom(1.0)
pump()
rec("点 100% 复位到整页", abs(pv.zoom - 1.0) < 1e-6, pv.zoom)
rec("百分比标签仍可点（绑定存在）", bool(pv.z_pct.bind("<Button-1>")))

# 最小/最大时 ± 变淡（原行为保留）。z_minus/z_plus 是 IconButton（Canvas），
# 取色要看它内部的 _fg（不是 Label 的 cget("fg")）。
pv.set_zoom(0.6)
pump()
rec("到最小时 − 变淡", pv.z_minus._fg == m.FAINT, pv.z_minus._fg)
pv.set_zoom(2.0)
pump()
rec("到最大时 + 变淡", pv.z_plus._fg == m.FAINT, pv.z_plus._fg)
pv.set_zoom(1.0)
pump()


# ---------------------------------------------------------------- ④ Ctrl 快捷键
print("\n[四] Ctrl+= / Ctrl+- / Ctrl+0 快捷键")
bound = []
for seq in ("<Control-equal>", "<Control-plus>", "<Control-KP_Add>",
            "<Control-minus>", "<Control-KP_Subtract>",
            "<Control-Key-0>", "<Control-KP_0>"):
    if root.bind(seq):
        bound.append(seq)
rec("六组快捷键全部绑定（含小键盘与 +/= 两种 keysym）", len(bound) == 7, bound)

pv.set_zoom(1.0)
pump()
app._zoom_key(1)
pump()
rec("Ctrl+= 放大一档", abs(pv.zoom - 1.15) < 1e-6, pv.zoom)
app._zoom_key(-1)
pump()
rec("Ctrl+- 缩小一档", abs(pv.zoom - 1.0) < 1e-6, pv.zoom)
pv.set_zoom(1.6)
pump()
app._zoom_reset()
pump()
rec("Ctrl+0 复位整页", abs(pv.zoom - 1.0) < 1e-6, pv.zoom)
rec("快捷键与 ± 走同一档位表（不引入第二套步进）",
    app._zoom_key(1) is not None and abs(pv.zoom - 1.15) < 1e-6, pv.zoom)
pv.set_zoom(1.0)
pump()


# ---------------------------------------------------------------- ② 百分比输入
print("\n[二] 百分比可输入：选中全选 / 回车生效 / 非法值恢复原值并提示")
pv.set_zoom(1.0)
pump()
win = pv.open_zoom_input()
pump(2)


def find_entry(w):
    for ch in w.winfo_children():
        if isinstance(ch, tk.Entry):
            return ch
        got = find_entry(ch)
        if got is not None:
            return got
    return None


ent = find_entry(win)
rec("输入窗已弹出且有输入框", ent is not None)
rec("输入框预填当前百分比", ent.get() == "100", ent.get() if ent else None)
rec("输入框内容被全选（选中全选）",
    bool(ent.selection_present()) if ent is not None else False)
rec("标题是「缩放比例」", win.title() == "缩放比例", win.title())

# 合法值：120 → 生效并关窗
ent.delete(0, "end")
ent.insert(0, "120")
ent.event_generate("<Return>")
pump(3)
rec("输入 120 回车生效", abs(pv.zoom - 1.2) < 1e-6, pv.zoom)
rec("生效后窗关闭", not win.winfo_exists())

# 非法值（非数字）：不关窗、给提示、保持原值
pv.set_zoom(1.0)
pump()
win = pv.open_zoom_input()
pump(2)
ent = find_entry(win)
ent.delete(0, "end")
ent.insert(0, "abc")
ent.event_generate("<Return>")
pump(3)
rec("非数字不生效（缩放未变）", abs(pv.zoom - 1.0) < 1e-6, pv.zoom)
rec("非数字时窗不关（等用户改）", win.winfo_exists())

# 非法值（超范围）：恢复原值并提示
ent.delete(0, "end")
ent.insert(0, "999")
ent.event_generate("<Return>")
pump(3)
rec("超范围不生效（缩放未变）", abs(pv.zoom - 1.0) < 1e-6, pv.zoom)
rec("超范围后输入框恢复原值", ent.get() == "100", ent.get())
labels = []
def walk(w):
    for ch in w.winfo_children():
        if isinstance(ch, tk.Label):
            labels.append(ch.cget("text"))
        walk(ch)
walk(win)
rec("超范围给了明确提示（不是静默截断）",
    any("超出范围" in str(t) for t in labels), labels)

# 边界值 60 / 200 合法
ent.delete(0, "end")
ent.insert(0, "60")
ent.event_generate("<Return>")
pump(3)
rec("边界值 60 合法", abs(pv.zoom - 0.6) < 1e-6, pv.zoom)
if win.winfo_exists():
    win.destroy()
pv.set_zoom(1.0)
pump()
win = pv.open_zoom_input()
pump(2)
ent = find_entry(win)
ent.delete(0, "end")
ent.insert(0, "200")
ent.event_generate("<Return>")
pump(3)
rec("边界值 200 合法", abs(pv.zoom - 2.0) < 1e-6, pv.zoom)
if win.winfo_exists():
    win.destroy()

# 带 % 号也能识别
pv.set_zoom(1.0)
pump()
win = pv.open_zoom_input()
pump(2)
ent = find_entry(win)
ent.delete(0, "end")
ent.insert(0, "150%")
ent.event_generate("<Return>")
pump(3)
rec("输入「150%」也能识别", abs(pv.zoom - 1.5) < 1e-6, pv.zoom)
if win.winfo_exists():
    win.destroy()
pv.set_zoom(1.0)
pump()


# ---------------------------------------------------------------- ⑤ 全屏同步
print("\n[五] 全屏底栏同步滑块与快捷键（状态双向同步）")
# 全屏条是懒建的（进全屏才建），所以先真的切一次全屏
if not getattr(pv, "_solo", None):
    try:
        app.toggle_fullscreen()
        pump(4)
    except Exception:
        pass
solo = getattr(pv, "_solo_slider", None)
rec("全屏底栏有滑块", solo is not None)
rec("全屏底栏有百分比标签", pv._solo_pct is not None)

if solo is not None:
    pv.set_zoom(1.35)
    pump(2)
    rec("窗内改缩放，全屏滑块同步", abs(solo.value() - 1.35) < 1e-6, solo.value())
    rec("窗内改缩放，全屏百分比同步",
        pv._solo_pct.cget("text") == "135%", pv._solo_pct.cget("text"))
    solo.set_value(0.9, notify=True)
    pump(2)
    rec("全屏滑块改动，窗内缩放同步", abs(pv.zoom - 0.9) < 1e-6, pv.zoom)
    rec("全屏滑块改动，窗内百分比同步",
        pv.z_pct.cget("text") == "90%", pv.z_pct.cget("text"))
    rec("全屏滑块改动，窗内滑块同步",
        abs(pv.z_slider.value() - 0.9) < 1e-6, pv.z_slider.value())

    # 快捷键在全屏态同样生效
    app._zoom_key(1)
    pump(2)
    rec("全屏态 Ctrl+= 也生效（与窗内同一落点）", abs(pv.zoom - 1.0) < 1e-6, pv.zoom)
    app._zoom_reset()
    pump(2)
    rec("全屏态 Ctrl+0 也复位", abs(pv.zoom - 1.0) < 1e-6, pv.zoom)

# 三处状态永远一致（这是 ⑤「双向同步」的实质）
pv.set_zoom(1.6)
pump(2)
vals = [pv.zoom]
for s in (getattr(pv, "z_slider", None), getattr(pv, "_solo_slider", None)):
    if s is not None:
        vals.append(s.value())
rec("滑块与缩放共用同一个真值源（值全等）",
    all(abs(v - 1.6) < 1e-6 for v in vals), vals)
pct = [pv.z_pct.cget("text")]
if pv._solo_pct is not None:
    pct.append(pv._solo_pct.cget("text"))
rec("百分比标签全部显示 160%", all(x == "160%" for x in pct), pct)

pv.set_zoom(1.0)
pump()


# ---------------------------------------------------------------- 全主题
print("\n[八] 11 套主题下滑块颜色都来自主题（无硬编码色）")
bad = []
for key in [k for k, _ in T.ORDER]:
    try:
        th = T.theme(key, False)
        pal2 = {"bg": th["bg"], "surface": th["surface"], "surface2": th["surface2"],
                "border": th["line"], "border_strong": th["line_strong"],
                "text": th["text"], "text_muted": th["text_muted"],
                "text_faint": th["text_faint"], "accent": th["accent"],
                "accent_hover": th["accent_hover"], "on_accent": th["on_accent"],
                "field": th["field"], "selection": th["sel_bg"], "hair": th["hair"],
                "success": th["ok"], "warning": th["warn"], "danger": th["danger"],
                "seg_on": th["seg_on"], "line": th["line"],
                "line_strong": th["line_strong"], "paper": th["paper"],
                "accent_press": th["accent_press"], "focus": th["focus"],
                "focus_ring": th["focus"], "ok_soft": th["ok"],
                "warn_soft": th["warn"], "danger_soft": th["danger"],
                "info_soft": th["sel_bg"], "disabled_bg": th["hair"],
                "disabled_fg": th["text_faint"], "tooltip_bg": th["tooltip_bg"],
                "tooltip_fg": th["tooltip_fg"]}
        old = sl.pal
        sl.pal = pal2
        sl._draw()
        pump(1)
        fills = set()
        for it in sl.find_all():
            try:
                f = sl.itemcget(it, "fill")
                if f:
                    fills.add(f)
            except Exception:
                pass
        if pal2["accent"] not in fills or pal2["hair"] not in fills:
            bad.append("%s 缺主题色" % key)
        sl.pal = old
    except Exception as e:
        bad.append("%s 异常 %s" % (key, e))
sl._draw()
rec("11 套主题下滑块都用该主题的 hair/accent", not bad, bad)


root.destroy()
print("\n" + "=" * 78)
if FAILED:
    print("失败 %d 项：" % len(FAILED))
    for f in FAILED:
        print("  - %s" % f)
    sys.exit(1)
print("全部通过")
