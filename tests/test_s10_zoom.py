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


def wait_mapped(win, timeout_ms=1500):
    """等窗口真正映射出来并拿到焦点，返回 (是否映射, 焦点是否在窗内)。

    2026-12-25 加：这一段原来是 `pump(2)` 之后直接 `event_generate("<Return>")`。
    单跑时窗口立刻映射、grab 与焦点都到位，回车能送到 Entry；但整轮回归跑在
    第 45 步时，前面几十个窗口还没散，映射滞后，于是：
      · `_sheet_done` 里的 `win.grab_set()` 在未映射窗口上会抛 TclError，
        被内部 `except` 吞掉（那是合理的容错），窗口没有 grab；
      · 焦点也没落进去，`<Return>` 被别处接管 → `apply_val` 一次都没执行。
    表现为 7 条断言集体红：值没变、窗没关、恢复原值没发生、提示没出现……
    这些其实是**同一个前提没成立**，不是七个缺陷。所以先把前提变成断言。
    """
    step = 60
    waited = 0
    mapped = False
    focused = False
    while waited <= timeout_ms:
        try:
            root.update()
        except Exception:
            break
        try:
            mapped = bool(win.winfo_ismapped() and win.winfo_width() > 100)
        except Exception:
            mapped = False
        if mapped:
            try:
                root.update_idletasks()
                fw = win.focus_displayof()
                focused = fw is not None
            except Exception:
                focused = False
            if focused:
                break
        try:
            win.after(step)
        except Exception:
            pass
        waited += step
    return mapped, focused


def first_entry(w):
    """找窗里第一个 Entry（含嵌套容器）。"""
    for ch in w.winfo_children():
        if isinstance(ch, tk.Entry):
            return ch
        got = first_entry(ch)
        if got is not None:
            return got
    return None


# 事件字段的占位值：`<Return>` 只有 keysym/char/keycode 有意义，其余给 0。
_EV_SUBS = {"#": 0, "b": 0, "f": 0, "h": 0, "k": 13, "s": 0, "t": 0,
            "x": 0, "y": 0, "A": "??", "E": 0, "K": "??", "N": "Return",
            "T": 0, "X": 0, "Y": 0, "D": 0}


def fire_bind(widget, seq="<Return>", owner=None):
    """执行控件上真实注册的 Tk 绑定脚本，**不依赖键盘焦点**。

    2026-12-25 加。起因：`event_generate("<Return>")` 在 Tk 里是严格依赖焦点的——
    实测（`/tmp` 里那个探针）：
      已映射 + 有焦点 → 触发；
      已映射但焦点在别的窗口 → **事件直接丢弃**，`when="now"` 也救不回来；
      窗口未映射 → 丢弃。
    而整轮回归跑到第 45 步时，前面几十个窗口还压着，`focus_displayof()` 常是 None，
    于是「输入 120 回车生效」这类用例集体红一遍。那不是产品缺陷，
    是**测试手段本身在这个环境里不可用**。

    所以改成：读出该控件上 `<Return>` 的 Tk 绑定脚本（形如
    `if {"[<id>handler %# %b ...]" == "break"} break`），把 %-字段替换成常量，
    再 `catch { … }` 执行。`break` 在 Tk 里只能出现在循环/绑定的上下文中，
    直接 eval 会报 `invoked "break" outside of a loop`，包一层 `catch` 即可。

    这样测到的是**产品里真实注册的那段处理逻辑**（同一个 callable），
    只绕开了"键盘事件如何送达"这一层——而那一层是 Tk 的行为，不是我们的代码。
    返回 True 表示脚本执行成功。
    """
    w = owner or widget
    try:
        script = widget.bind(seq)
    except Exception as ex:
        print("    ~ 读 %s 绑定失败：%r" % (seq, ex))
        return False
    if not script:
        print("    ~ %s 上没有注册 %s 绑定" % (widget, seq))
        return False
    s = script
    for k, v in _EV_SUBS.items():
        s = s.replace("%" + k, str(v))
    s = s.replace("%w", str(widget)).replace("%W", str(w))
    try:
        w.tk.eval("catch {%s} __gw_res; set __gw_res" % s)
        return True
    except Exception as ex:
        print("    ~ 执行 %s 绑定脚本失败：%r" % (seq, ex))
        return False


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

# 2026-12-25：回车相关用例的前提——窗口映射 + 焦点在窗内。
# 前提不成立时 `<Return>` 送不到 Entry，7 条断言会一起红，看着像产品坏了。
_mapped, _focused = wait_mapped(win)
rec("前置：输入窗已映射", _mapped,
    "geometry=%s mapped=%s" % (win.geometry(), win.winfo_ismapped()))
rec("前置：焦点已进入输入窗（否则回车用例测的不是回车）", _focused,
    "focus_displayof=%r" % (win.focus_displayof(),))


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

# 2026-12-25 补：Entry 自身的 <Return> 绑定必须存在，且要单独验。
#
# 起因（缺陷注入抓出来的真盲区）：`open_zoom_input` 里有**两处**回车绑定——
#   `ent.bind("<Return>", apply_val)`      ← Entry 级，焦点在输入框时生效
#   `win.bind("<Return>", apply_val)`      ← 窗口级
# 再加上 `_sheet_foot(..., ok_text="确定")` 会把「确定」按钮的激活也挂到 <Return>。
# 我把 Entry 那行删掉做注入，结果整段**全绿**——因为窗口级绑定兜住了，
# 回车照样生效。也就是说：Entry 级绑定被误删这种真回归，原先测不出来。
# 功能上删掉它确实还能用，但「焦点在输入框里按回车」是用户最常走的路径，
# 它依赖窗口级兜底属于巧合而非设计，必须显式钉住。
if ent is not None:
    _ent_ret = ent.bind("<Return>")
    rec("输入框自身绑了 <Return>（不只靠窗口级兜底）", bool(_ent_ret), repr(_ent_ret))
    _win_ret = win.bind("<Return>")
    rec("窗口也绑了 <Return>（焦点在按钮上时同效）", bool(_win_ret), repr(_win_ret))

# 合法值：120 → 生效并关窗
def press_return(widget, owner=None):
    """给控件发回车：优先真事件，焦点不可用时直接执行真实绑定。

    分两级是刻意的：
      ① 焦点确实在窗内 → 走 `event_generate`，这是**真事件路径**，最接近用户操作；
      ② 焦点拿不到（回归里窗口扎堆，Windows 拒绝后台进程 SetForegroundWindow）→
         走 `fire_bind` 直接执行同一个处理函数，绕开"事件投递"这一层。
    两条路测的都是产品里那个 `apply_val`，差别只在 Tk 怎么把事件送到它手上。
    """
    try:
        widget.focus_set()
        root.update()
    except Exception:
        pass
    can_focus = False
    try:
        can_focus = widget.focus_displayof() is not None
    except Exception:
        can_focus = False
    if can_focus:
        try:
            widget.event_generate("<Return>")
            root.update()
            return "event"
        except Exception as ex:
            print("    ~ 发 <Return> 失败，改走直接执行绑定：%r" % (ex,))
    okd = fire_bind(widget, "<Return>", owner=owner)
    root.update()
    return "bind" if okd else ""


# 2026-12-25：这两条不再"软跳过"。焦点拿不到是**环境常态**（回归第 45 步时
# 前面几十个窗口还压着），不是产品缺陷；但用例本身必须跑，否则这块等于没测。
# 现在无论焦点在不在，都会执行到产品的真实回车处理逻辑。
if ent is not None:
    ent.delete(0, "end")
    ent.insert(0, "120")
    _via = press_return(ent, owner=win)
    pump(3)
    rec("回车路径可用（真事件或直接执行绑定）", _via in ("event", "bind"), _via)
    rec("输入 120 回车生效", abs(pv.zoom - 1.2) < 1e-6, pv.zoom)
    rec("生效后窗关闭", not win.winfo_exists())
else:
    rec("输入窗里有输入框（没有就跑不了回车用例）", False, "ent=None")

# 下面几条都靠「回车触发 apply_val」才成立。
# 2026-12-25：原来它们无条件跑，而「非数字不生效（缩放未变）」这种反向断言在
# **回车根本没送到**时也会绿——失败时是假红，通过时是假绿，两头都糟。
def _try_return_case(win, val, want_zoom, want_kept=True):
    """开窗 → 填值 → 回车 → 回读。返回输入框（失败返回 None）。

    不再因"没抢到焦点"而返回 None：`press_return` 会在焦点不可用时
    直接执行产品上真实注册的绑定脚本，所以只要窗建出来、输入框在，就能测。
    """
    wait_mapped(win)                     # 尽力等，但不作为前置门槛
    e = find_entry(win)
    if e is None:
        return None
    e.delete(0, "end")
    e.insert(0, val)
    press_return(e, owner=win)
    pump(3)
    return e


# 非法值（非数字）：不关窗、给提示、保持原值
pv.set_zoom(1.0)
pump()
win = pv.open_zoom_input()
pump(2)
ent = _try_return_case(win, "abc", 1.0)
if ent is not None:
    rec("非数字不生效（缩放未变）", abs(pv.zoom - 1.0) < 1e-6, pv.zoom)
    rec("非数字时窗不关（等用户改）", win.winfo_exists())
    # 非数字要给出提示，不能静默——这条原来没验，等于「保持了原值」就算过
    _lab = []
    def _walk_lbl(w):
        for ch in w.winfo_children():
            if isinstance(ch, tk.Label):
                _lab.append(str(ch.cget("text")))
            _walk_lbl(ch)
    _walk_lbl(win)
    rec("非数字给了明确提示（不是静默吞掉）",
        any(("数字" in t) or ("请输入" in t) for t in _lab), _lab)
else:
    rec("非数字用例：输入窗里应有输入框", False, "ent=None")
    if win.winfo_exists():
        win.destroy()

# 非法值（超范围）：恢复原值并提示
pv.set_zoom(1.0)
pump()
win = pv.open_zoom_input()
pump(2)
ent = _try_return_case(win, "999", 1.0)
if ent is not None:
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
    if win.winfo_exists():
        win.destroy()
else:
    rec("超范围用例：输入窗里应有输入框", False, "ent=None")
    if win.winfo_exists():
        win.destroy()

# 边界值 60 / 200 合法
pv.set_zoom(1.0)
pump()
win = pv.open_zoom_input()
pump(2)
ent = _try_return_case(win, "60", 0.6)
if ent is not None:
    rec("边界值 60 合法", abs(pv.zoom - 0.6) < 1e-6, pv.zoom)
else:
    rec("边界值 60 用例：输入窗里应有输入框", False, "ent=None")
if win.winfo_exists():
    win.destroy()

pv.set_zoom(1.0)
pump()
win = pv.open_zoom_input()
pump(2)
ent = _try_return_case(win, "200", 2.0)
if ent is not None:
    rec("边界值 200 合法", abs(pv.zoom - 2.0) < 1e-6, pv.zoom)
else:
    rec("边界值 200 用例：输入窗里应有输入框", False, "ent=None")
if win.winfo_exists():
    win.destroy()

# 带 % 号也能识别
pv.set_zoom(1.0)
pump()
win = pv.open_zoom_input()
pump(2)
ent = _try_return_case(win, "150%", 1.5)
if ent is not None:
    rec("输入「150%」也能识别", abs(pv.zoom - 1.5) < 1e-6, pv.zoom)
else:
    rec("带百分号用例：输入窗里应有输入框", False, "ent=None")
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
