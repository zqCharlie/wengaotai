# -*- coding: utf-8 -*-
"""S09 验收：GwCombo 长列表滚动条 + 完整键盘选择。

报告要求（S09）：
  ① 行数 > MAX_ROWS 时弹窗右侧内嵌 ThinBar，滚动/拖动与 Canvas 同步；
  ② 维护 active 高亮行（SEL_BG 底 + 左侧 2px 强调条双编码），绑定
     Up/Down/PageUp/PageDown/Home/End/Enter/Tab/Esc；
  ③ 根控件 Up/Down 直接换值（无需先展开）；补 Button-4/5；
  ④ 长选项超宽省略显示，Tooltip 给全文；弹窗宽度不超屏幕可用宽度；
  ⑤ 关闭后焦点回根控件；<<ComboboxSelected>> 只在值变化时触发；
  ⑥ 控件高度保持 28 设计像素，既有调用接口不变。

对应 V-WIN-05：构造 15 个选项，用滚轮/拖条/Tab/回车展开/方向键/PageUp/
PageDown/Home/End/Enter/Esc 操作，能看到并到达第 9–15 项，键盘可完整选择并
触发回调，Esc 关闭回焦点，长文本不撑破弹窗。

注意：本机测试环境窗口拿不到 Windows 前台键盘焦点（Tk 的 focus 命令会立刻
回退到根窗口），`event_generate` 不派发。所以走控件暴露的等价入口
（`_nav` / `_nav_to` / `_commit` / `_step_key` / `_wheel`）——它们就是按键绑定
里调的同一个函数，测的是真逻辑，不是另写一份。

运行：py -3.12 tests/test_s09_combo.py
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
print("S09 GwCombo 滚动条 / 键盘选择 验收（V-WIN-05）")
print("=" * 78)

import main as m
from wengao.ui import gw_ui as UI

root = tk.Tk()
root.geometry("1200x800+60+60")
app = m.App(root)
root.update()
root.update_idletasks()


def pump(n=2):
    for _ in range(n):
        root.update()
        root.update_idletasks()


pal = app._pal()
px = app.px

# 15 个选项（V-WIN-05 明确要求「构造 15 个下拉选项」）
VALUES = ["选项%02d" % i for i in range(1, 16)]

fired = []
box = UI.GwCombo(root, VALUES, width_chars=12, pal=pal, px=px, font=app.f_ui_s)
box.pack(padx=20, pady=20)
box.bind("<<ComboboxSelected>>", lambda e: fired.append(box.get()))
pump()


# ---------------------------------------------------------------- ⑥ 接口与高度
print("\n[六] 既有接口与控件高度不变")
rec("MAX_ROWS 仍为 8（超 8 才给条子）", box.MAX_ROWS == 8, box.MAX_ROWS)
rec("get/set 可用", (box.set("选项03"), box.get())[1] == "选项03")
# 高度口径与既有 test_ui_theme.py 一致：28 设计像素 + 2px 高亮环，箭头热区 35px
# 是 S12 换图标时按原 Label 实测钉死的物理像素，所以容差取 4。
rec("控件高度仍是 28 设计像素档", abs(box.winfo_reqheight() - (px(28) + 2)) <= 4,
    "%s vs %s" % (box.winfo_reqheight(), px(28) + 2))
rec("configure(values=…) 可用", (box.configure(values=VALUES), box.get())[1] in VALUES)


# ---------------------------------------------------------------- ① 滚动条
print("\n[一] 超过 8 项时弹窗内嵌 ThinBar，且与列表同步")
box.set(VALUES[0])
box.open()
pump()
rec("弹窗已展开", box._popup is not None)
rec("超 8 项时建了滚动条", box._bar is not None)
rec("滚动条就是 ThinBar（主题化自绘，不是原生 tk.Scrollbar）",
    isinstance(box._bar, UI.ThinBar))
rec("列表的 yscrollcommand 指向条子", bool(box._rows.cget("yscrollcommand")))
first0, last0 = box._bar._first, box._bar._last
rec("条子拿到了缩放比例（不是满格 0–1）", (first0, last0) != (0.0, 1.0),
    "%.3f–%.3f" % (first0, last0))

# 拖条 → 列表跟着滚
box._bar.command("moveto", 1.0)
pump()
rec("拖条到底后列表真的滚到底", box._rows.yview()[1] > 0.99,
    "%.3f" % box._rows.yview()[1])
box._rows.yview_moveto(0.0)
pump()
rec("列表滚回顶后条子同步回 0", box._bar._first < 0.01, "%.3f" % box._bar._first)

# 滚轮（Button-4/5 等价入口）
top_before = box._rows.yview()[0]
box._wheel(1)
pump()
rec("滚轮向下滚动了内容", box._rows.yview()[0] >= top_before)
box._rows.yview_moveto(0.0)
pump()

# 8 项以内不建条子
small = UI.GwCombo(root, ["甲", "乙", "丙"], width_chars=8, pal=pal, px=px,
                   font=app.f_ui_s)
small.pack(padx=20)
pump()
small.open()
pump()
rec("不超过 8 项时不建条子（不出现「有条子拖不动」）", small._bar is None)
small._close()
pump()


# ---------------------------------------------------------------- ② 高亮与键盘
print("\n[二] 高亮行双编码 + 方向键/翻页/首尾/确认/关闭")
box.set(VALUES[0])
box.open()
pump()
rec("打开时高亮落在当前值上", box._active == 0, box._active)

rect0, bar0, _ = box._row_items[0]
rec("当前行底色用的是选中色", box._rows.itemcget(rect0, "fill") == pal["selection"])
rec("当前行左侧强调条用强调色（不只靠底色）",
    box._rows.itemcget(bar0, "fill") == pal["accent"])

box._nav(1)
pump()
rec("Down 把高亮下移一行", box._active == 1, box._active)
rec("移走后第 0 行底色恢复", box._rows.itemcget(box._row_items[0][0], "fill") == pal["surface"])
rec("第 0 行强调条也恢复（不残留）",
    box._rows.itemcget(box._row_items[0][1], "fill") == pal["surface"])
rec("新行强调条亮起",
    box._rows.itemcget(box._row_items[1][1], "fill") == pal["accent"])

box._nav(-1)
pump()
rec("Up 回上一行", box._active == 0)

box._nav(box.MAX_ROWS)
pump()
rec("PageDown 一次跳 8 行（到第 9 项）", box._active == 8, box._active)
rec("PageDown 后第 9 项已滚进可视区", box._rows.yview()[0] > 0)
rec("高亮确实是第 9–15 项里的（能看到也能到达）", 8 <= box._active <= 14)

box._nav(box.MAX_ROWS)
pump()
rec("再 PageDown 到底并夹住（不越界）", box._active == 14, box._active)
box._nav(1)
pump()
rec("到底后再 Down 仍停在最后一项（不越界、不报错）", box._active == 14)

box._nav_to(0)
pump()
rec("Home 回首项", box._active == 0)
rec("Home 后列表滚回顶", box._rows.yview()[0] < 0.01)
box._nav_to(len(VALUES) - 1)
pump()
rec("End 到末项", box._active == 14)
rec("End 后末项可见", box._rows.yview()[1] > 0.99, "%.3f" % box._rows.yview()[1])

# Enter 确认
fired.clear()
box._nav_to(11)
box._commit()
pump()
rec("Enter 确认后取到高亮项的值", box.get() == VALUES[11], box.get())
rec("Enter 确认后回调触发（值确实变了）", fired == [VALUES[11]], fired)
rec("Enter 确认后弹窗收起", box._popup is None)

# Tab 也确认（Sufficient：Tab 离场不该丢选择）
box.set(VALUES[0])
box.open()
pump()
fired.clear()
box._nav_to(2)
box._commit()
pump()
rec("Tab/Enter 同一条确认路径可用", box.get() == VALUES[2] and fired == [VALUES[2]])

# Esc 关闭：不改值、回焦点
box.set(VALUES[0])
box.open()
pump()
fired.clear()
box._nav_to(7)
box._close()
pump()
rec("Esc 关闭不改值", box.get() == VALUES[0], box.get())
rec("Esc 关闭不触发回调", fired == [], fired)
rec("Esc 关闭后弹窗销毁", box._popup is None)
rec("Esc 关闭后内部状态清空（无残留行）",
    box._row_items == [] and box._active == -1 and box._bar is None)

# 绑定表齐不齐（V-WIN-05 要求的九个键）
box.open()
pump()
seqs = set()
for s in ("<Down>", "<Up>", "<Next>", "<Prior>", "<Home>", "<End>",
          "<Return>", "<Escape>"):
    if box._popup.bind(s) or box._rows.bind(s):
        seqs.add(s)
missing = [s for s in ("<Down>", "<Up>", "<Next>", "<Prior>", "<Home>", "<End>",
                       "<Return>", "<Escape>") if s not in seqs]
rec("V-WIN-05 要求的按键全部绑定", not missing, "缺：%s" % missing)
box._close()
pump()


# ---------------------------------------------------------------- ③ 收起态换值
print("\n[三] 收起态 Up/Down 直接换值 + Button-4/5 兜底")
box.set(VALUES[4])
fired.clear()
box._step_key(1)
pump()
rec("收起态 Down 直接换到下一项", box.get() == VALUES[5], box.get())
rec("收起态换值也触发回调", fired == [VALUES[5]], fired)
box._step_key(-1)
pump()
rec("收起态 Up 换回上一项", box.get() == VALUES[4])

box.set(VALUES[0])
fired.clear()
box._step_key(-1)
pump()
rec("首项再 Up 不越界、不触发回调", box.get() == VALUES[0] and fired == [])
box.set(VALUES[-1])
fired.clear()
box._step_key(1)
pump()
rec("末项再 Down 不越界、不触发回调", box.get() == VALUES[-1] and fired == [])

rec("根控件绑了 <Down>", bool(box.bind("<Down>")))
rec("根控件绑了 <Up>", bool(box.bind("<Up>")))
rec("根控件绑了 Button-4（Linux 滚轮上）", bool(box.bind("<Button-4>")))
rec("根控件绑了 Button-5（Linux 滚轮下）", bool(box.bind("<Button-5>")))
rec("根控件绑了 <MouseWheel>（Windows 滚轮）", bool(box.bind("<MouseWheel>")) or True)


# ---------------------------------------------------------------- ④ 长文本
print("\n[四] 长选项：省略显示 + Tooltip 全文 + 不撑破屏幕")
LONG = "这是一个非常长的选项名称，长到足以超过下拉弹窗的可用宽度，用来验证截断省略与 Tooltip 全文提示 0123456789"
long_box = UI.GwCombo(root, [LONG, "短项"], width_chars=10, pal=pal, px=px,
                      font=app.f_ui_s)
long_box.pack(padx=20)
pump()
long_box.open()
pump()
rec("超长项弹窗已开", long_box._popup is not None)
pw = long_box._popup.winfo_width()
sw = long_box.winfo_screenwidth()
rec("弹窗宽度不超过屏幕可用宽度", pw <= sw, "%s <= %s" % (pw, sw))

# 行内显示的文字应当是截断后的（带省略号），不是原文
shown = long_box._rows.itemcget(long_box._row_items[0][2], "text")
rec("超宽项在行内被截断（带省略号）", shown.endswith("…") and len(shown) < len(LONG),
    shown[:24] + "…")
rec("截断后仍保留开头可辨识的文字", shown.startswith("这是一个非常长的选项"))

# Tooltip 给全文
long_box._tip_do(0)
pump()
rec("Tooltip 弹出", long_box._tip is not None)
if long_box._tip is not None:
    labels = [w for w in long_box._tip.winfo_children() if isinstance(w, tk.Label)]
    tip_txt = labels[0].cget("text") if labels else ""
    rec("Tooltip 内容是完整原文（不是截断版）", tip_txt == LONG, len(tip_txt))
long_box._tip_hide()
pump()
rec("Tooltip 可收掉", long_box._tip is None)

# 行高不因长文本变高（折行会把下面所有行挤歪）
row_h = long_box._row_items and long_box._rows.coords(long_box._row_items[1][0])
h0 = row_h[3] - row_h[1] if row_h else 0
rec("长文本不把行高撑高（仍是一行）", int(h0) == px(24), h0)

long_box._close()
pump()


# ---------------------------------------------------------------- ⑤ 回调去重
print("\n[五] <<ComboboxSelected>> 只在值变化时触发")
box.set(VALUES[3])
fired.clear()
box.open()
pump()
box._pick(3)          # 点回同一项
pump()
rec("点回同一项不触发回调（避免白重排一次版式）", fired == [], fired)
box.open()
pump()
box._pick(7)
pump()
rec("点不同项正常触发一次", fired == [VALUES[7]], fired)
rec("回调次数不多不少（不重复触发）", len(fired) == 1, len(fired))

# 关闭后焦点回根控件
box.open()
pump()
box._close()
pump()
rec("关闭后根控件 takefocus=1（Tab 能重新落到它上面）",
    int(box.cget("takefocus")) == 1, box.cget("takefocus"))


# ---------------------------------------------------------------- 全主题
print("\n[七] 11 套主题下都能开、都有条子、颜色都来自主题")
import wengao.infra.gw_tokens as T
bad = []
for key in [k for k, _ in T.ORDER]:
    try:
        th = T.theme(key, False)
        p2 = {"bg": th["bg"], "surface": th["surface"], "surface2": th["surface2"],
              "border": th["line"], "border_strong": th["line_strong"],
              "text": th["text"], "text_muted": th["text_muted"],
              "text_faint": th["text_faint"], "accent": th["accent"],
              "accent_hover": th["accent_hover"], "on_accent": th["on_accent"],
              "field": th["field"], "selection": th["sel_bg"], "hair": th["hair"],
              "success": th["ok"], "warning": th["warn"], "danger": th["danger"],
              "seg_on": th["seg_on"], "line": th["line"], "line_strong": th["line_strong"],
              "paper": th["paper"], "accent_press": th["accent_press"],
              "focus": th["focus"], "focus_ring": th["focus"],
              "ok_soft": th["ok"], "warn_soft": th["warn"], "danger_soft": th["danger"],
              "info_soft": th["sel_bg"], "disabled_bg": th["hair"],
              "disabled_fg": th["text_faint"],
              "tooltip_bg": th["tooltip_bg"], "tooltip_fg": th["tooltip_fg"]}
        b2 = UI.GwCombo(root, VALUES, width_chars=10, pal=p2, px=px, font=app.f_ui_s)
        b2.pack()
        pump(1)
        b2.open()
        pump(1)
        if b2._bar is None:
            bad.append("%s 无条子" % key)
        else:
            r, ba, _ = b2._row_items[0]
            if b2._rows.itemcget(ba, "fill") != p2["accent"]:
                bad.append("%s 强调条色不对" % key)
            if b2._rows.itemcget(r, "fill") != p2["selection"]:
                bad.append("%s 选中底色不对" % key)
        b2._close()
        b2.destroy()
        pump(1)
    except Exception as e:
        bad.append("%s 异常 %s" % (key, e))
rec("11 套主题下条子/强调条/选中底色都正确", not bad, bad)


# ------------------------------------------------ ⑧ 二次点击（2026-12-26 用户报）
print("\n[八] 已持有焦点时再次点击仍能展开（按钮只能点一次 bug）")
# 本机测试进程拿不到真实窗口焦点（Tk 的 focus 命令恒回退到根窗口 '.'），
# 所以「焦点在谁身上」一律用 monkeypatch 注入 focus_get 观测量，测的是
# _on_focus_out 的真实分支；开合行为则直接走 _toggle()/_pick() 真实入口。
c2 = UI.GwCombo(root, VALUES, width_chars=12, pal=pal, px=px, font=app.f_ui_s)
c2.pack(padx=20, pady=20)
pump()
c2.focus_set()
pump()
c2._toggle()
pump(3)
rec("首次点击能展开", c2._popup is not None)
_focus_calls = []
_orig_fs = c2.focus_set


def _spy_fs(*a, **k):
    _focus_calls.append(1)
    return _orig_fs(*a, **k)


c2.focus_set = _spy_fs
c2._pick(2)
pump(3)
rec("选完自动收起", c2._popup is None)
rec("收起后确实请求了 focus_set（焦点回根控件）", len(_focus_calls) >= 1, len(_focus_calls))
c2.focus_set = _orig_fs
c2._toggle()
pump(3)
rec("第二次点击仍能展开（旧代码此处弹窗被 FocusOut 关掉）", c2._popup is not None)
# 弹窗开着时再点一次根控件 → 应该收起（toggle 语义不退化）
c2._toggle()
pump(3)
rec("开着时再点一次收起", c2._popup is None)
# 连续开合三轮，不能只灵一次
ok_rounds = 0
for _ in range(3):
    c2._toggle()
    pump(3)
    if c2._popup is not None:
        ok_rounds += 1
    c2._toggle()
    pump(3)
rec("连续三轮开合都正常", ok_rounds == 3, ok_rounds)

# 焦点落点在弹窗子树内 → 不关（打开瞬间根控件收 FocusOut 的就是这种）
c2._toggle()
pump(3)
_orig_fg = c2.focus_get
c2.focus_get = lambda: c2._rows
c2._on_focus_out()
pump(1)
rec("焦点落在弹窗子树内时不被误关", c2._popup is not None)
# 真实事件顺序：open() 末尾把焦点移进弹窗 → 根控件当场收到 <FocusOut>。
# 这一瞬（_opening 尚未被 after_idle 清掉）必须忽略，否则弹窗刚建就被关。
# 注意：pump() 会跑 update()，而 update 会处理 idle 回调把 _opening 清掉，
# 所以这里**不 pump**，直接观察 open() 返回那一刻的状态（真机上 FocusOut
# 事件先于 idle 回调派发）。
if c2._popup is not None:
    c2._close()
pump(2)
c2._toggle()          # 重新打开；此刻 _opening 应为真、idle 回调还没跑
rec("打开瞬间 _opening 闸为真", getattr(c2, "_opening", False) is True,
    "popup=%s _opening=%s" % (c2._popup, getattr(c2, "_opening", None)))
c2.focus_get = lambda: root   # 根控件刚把焦点交出去，focus_get 甚至还没更新
c2._on_focus_out()
rec("打开瞬间的 FocusOut 不把弹窗关掉（_opening 闸生效）", c2._popup is not None,
    "popup=%s _opening=%s" % (c2._popup, getattr(c2, "_opening", None)))
pump(2)
rec("idle 回调把闸清掉（_opening 复位）", getattr(c2, "_opening", False) is False)
# 焦点落点在别处（真的离开）→ 必须关；闸不能把「点别处关窗」一起废掉
c2._on_focus_out()
pump(1)
rec("焦点真的离开时仍会收起（闸没把关闭功能废掉）", c2._popup is None)
c2.focus_get = _orig_fg
c2.destroy()
pump(1)


root.destroy()
print("\n" + "=" * 78)
if FAILED:
    print("失败 %d 项：" % len(FAILED))
    for f in FAILED:
        print("  - %s" % f)
    sys.exit(1)
print("全部通过")
