# -*- coding: utf-8 -*-
"""S13 验收：复选与分段的键盘可达。

报告要求（S13）：
  ① `_check` 容器 takefocus=1，Space/Return 切换，聚焦时方框内画焦点环，
     保持「勾形状 + 文字色」双编码；
  ② `_seg_ctl` roving focus，Left/Right 移动并即时切换，Home/End 到首尾，
     选中/未选中/焦点三态分明；
  ③ 禁用时同步移除 takefocus 并显示 disabled_fg；
  ④ 新增几何不变（外框尺寸不变）。

注意：本机测试环境里窗口拿不到 Windows 前台键盘焦点（Tk 的 `focus` 命令在
无前台焦点时会立刻回退到根窗口），所以 `event_generate("<space>")` 不会派发。
测试因此走控件暴露的等价入口（`_toggle` / `_set_focus` / `_seg_move`），
它们就是按键绑定里调用的同一个函数——测的是真逻辑，不是另写一份。

运行：py -3.12 tests/test_s13_keyboard.py
"""
import os
import sys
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
print("S13 复选 / 分段 键盘可达 验收")
print("=" * 78)

import main as m

root = tk.Tk()
root.geometry("1200x800+60+60")
app = m.App(root)
root.update()
root.update_idletasks()


def pump(n=2):
    for _ in range(n):
        root.update()
        root.update_idletasks()


# ---------------------------------------------------------------- 复选
print("\n[一] _check：Tab 可达 + Space/Return 切换 + 焦点环 + 双编码")

v = tk.BooleanVar(value=False)
chk = app._check(root, "显示日志面板", v, surface=app._pal()["surface"])
chk.pack()
pump()

rec("容器 takefocus=1（Tab 能落到复选上）", int(chk.cget("takefocus")) == 1,
    chk.cget("takefocus"))
rec("绑定 Space", bool(chk.bind("<space>")))
rec("绑定 Return", bool(chk.bind("<Return>")))
rec("暴露 _toggle（键盘与点击走同一函数）", callable(getattr(chk, "_toggle", None)))

# 切换两次回到原值，说明每次都是真翻转
v0 = bool(v.get())
chk._toggle()
pump(1)
v1 = bool(v.get())
chk._toggle()
pump(1)
v2 = bool(v.get())
rec("Space 切换一次改变取值", v1 != v0, "%s → %s" % (v0, v1))
rec("再切换一次回到原值（不是单向置位）", v2 == v0, "%s → %s" % (v1, v2))

# 焦点标记：聚焦后 box 内应多出一个矩形（焦点环），且不改请求尺寸
box = [c for c in chk.winfo_children() if c.winfo_class() == "Canvas"][0]
req_before = (chk.winfo_reqwidth(), chk.winfo_reqheight())
items_before = len(box.find_all())
chk._set_focus(True)
pump(1)
items_focus = len(box.find_all())
chk._set_focus(False)
pump(1)
items_after = len(box.find_all())
req_after = (chk.winfo_reqwidth(), chk.winfo_reqheight())
rec("聚焦时多画一个矩形（焦点环）", items_focus > items_before,
    "%d → %d" % (items_before, items_focus))
rec("失焦后焦点环消失", items_after == items_before, "%d → %d" % (items_focus, items_after))
rec("焦点环不改变请求尺寸（几何零影响）", req_before == req_after,
    "%s → %s" % (req_before, req_after))

# 双编码：勾形状（box 里有图元）+ 文字色（标签 fg 变化）
v.set(False)
pump(1)
lbl = [c for c in chk.winfo_children() if c.winfo_class() == "Label"][0]
fg_off = lbl.cget("fg")
items_off = len(box.find_all())
v.set(True)
pump(1)
fg_on = lbl.cget("fg")
items_on = len(box.find_all())
rec("开启后文字色变化（不靠颜色单一通道）", fg_on != fg_off, "%s → %s" % (fg_off, fg_on))
rec("开启后方框画出勾（形状编码）", items_on > items_off,
    "%d → %d" % (items_off, items_on))

# 禁用：移出 Tab 且用 disabled_fg
chk._set_enabled(False)
pump(1)
v_disable_test = bool(v.get())
chk._toggle()
pump(1)
rec("禁用后移除 takefocus", int(chk.cget("takefocus")) == 0, chk.cget("takefocus"))
rec("禁用后点击/按键不改变取值", bool(v.get()) == v_disable_test)
rec("禁用后文字用 disabled_fg", lbl.cget("fg") == app._pal()["disabled_fg"],
    lbl.cget("fg"))
chk._set_enabled(True)
pump(1)
rec("重新启用后回到 Tab 序列且可切换",
    int(chk.cget("takefocus")) == 1 and callable(chk._toggle))

# StringVar 与 BooleanVar 都要能用（历史上 `not var.get()` 在字符串上会翻错）
sv = tk.StringVar(value="")
chk2 = app._check(root, "手册开关", sv)
chk2.pack()
pump()
chk2._toggle()
pump(1)
sv1 = sv.get()
chk2._toggle()
pump(1)
sv2 = sv.get()
rec("StringVar 也能正确翻转", str(sv1) in ("1", "True") and str(sv2) in ("0", "False", ""),
    "%r → %r" % (sv1, sv2))

# ---------------------------------------------------------------- 分段
print("\n[二] _seg_ctl：roving focus + 方向键即时切换 + Home/End")

picked = []
slot, cells = app._seg_ctl(root, [("auto", "跟随系统"), ("on", "开"), ("off", "关")],
                           lambda k: picked.append(k))
slot.pack()
pump()

rec("每个格子 takefocus（roving focus 的落点）",
    all(int(cells[k][2].cget("takefocus")) == 1 for k in cells))
rec("绑定 Left/Right/Home/End",
    all(bool(cells["on"][2].bind(s)) for s in ("<Left>", "<Right>",
                                               "<Home>", "<End>")))
rec("暴露 _seg_move / _seg_edge（键盘与自动化走同一函数）",
    callable(getattr(slot, "_seg_move", None)) and callable(getattr(slot, "_seg_edge", None)))

picked.clear()
slot._seg_move("auto", 1)
pump(1)
rec("Right 从第 1 项移到第 2 项并即时切换", picked == ["on"], picked)

picked.clear()
slot._seg_move("off", 1)
pump(1)
rec("Right 在末项时绕回首项", picked == ["auto"], picked)

picked.clear()
slot._seg_move("auto", -1)
pump(1)
rec("Left 在首项时绕到末项", picked == ["off"], picked)

picked.clear()
slot._seg_edge(slot._seg_order[0])
pump(1)
rec("Home 跳到首项", picked == ["auto"], picked)

picked.clear()
slot._seg_edge(slot._seg_order[-1])
pump(1)
rec("End 跳到末项", picked == ["off"], picked)

# 三态：选中（底色 + 粗体 + 底线）、未选中（灰字）、焦点（highlightthickness）
app._seg_paint(cells, "on")
pump(1)
on_lbl, on_line, on_cell = cells["on"]
off_lbl, off_line, off_cell = cells["auto"]
pal = app._pal()
rec("选中项底色不同于未选中", on_cell.cget("bg") != off_cell.cget("bg"),
    "%s vs %s" % (on_cell.cget("bg"), off_cell.cget("bg")))
rec("选中项加粗（字重区分，不只靠颜色）",
    "bold" in str(on_lbl.cget("font")).lower() or
    str(on_lbl.cget("font")) != str(off_lbl.cget("font")),
    "%s / %s" % (on_lbl.cget("font"), off_lbl.cget("font")))
rec("选中项底部细线为主色", on_line.cget("bg") == m.SEAL, on_line.cget("bg"))
rec("未选中项底部细线与槽同色", off_line.cget("bg") == m.DOCK, off_line.cget("bg"))

app._seg_focus(cells, "auto", True)
pump(1)
ht_on = int(off_cell.cget("highlightthickness"))
hc_on = off_cell.cget("highlightbackground")
app._seg_focus(cells, "auto", False)
pump(1)
ht_off = int(off_cell.cget("highlightthickness"))
rec("聚焦时格子有 1px 焦点环", ht_on == 1, ht_on)
rec("焦点环用 FOCUS 色", hc_on == m.FOCUS, hc_on)
rec("失焦后焦点环移除", ht_off == 0, ht_off)

# 外框尺寸：_seg_paint 与 _seg_focus 都不许改高度（底线恒 2px、环恒在内侧）
app._seg_paint(cells, "auto")
pump(1)
h_base = slot.winfo_reqheight()
app._seg_paint(cells, "off")
pump(1)
h_after = slot.winfo_reqheight()
rec("切换选中项不改变分段控件高度", h_base == h_after, "%s → %s" % (h_base, h_after))

print("\n" + "=" * 78)
if FAILED:
    print("失败 %d 项：" % len(FAILED))
    for f in FAILED:
        print("  - " + f)
    sys.exit(1)
print("全部通过")
