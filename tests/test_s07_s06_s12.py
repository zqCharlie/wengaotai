# -*- coding: utf-8 -*-
"""S07 / S06 / S12 验收：标题栏按真实亮度覆盖全部窗口、二级窗分级、图标层。

三块各自的自检点：
  S07  深色判定不再认主题键名，改量实际背景亮度；高对比必深；所有顶层窗都染。
  S06  可调整工具窗统一规范：解 transient、头部一颗图标按钮、图标随状态切换、
       双击头部与 F11 都能切、最大化后还原回原位。
  S12  图标层：24 网格、三风格都能画、颜色全从 pal 来（无硬编码）、
       IconButton 三档热区固定、八状态改色不改尺寸。

运行：py -3.12 tests/test_s07_s06_s12.py
"""
import os
import re
import sys
import tkinter as tk

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(os.path.dirname(HERE), "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)

FAILED = []


def rec(name, ok, detail=""):
    mark = "PASS" if ok else "FAIL"
    if not ok:
        FAILED.append(name)
    print("  [%s] %s%s" % (mark, name, ("  " + str(detail)) if detail else ""))


def read(rel):
    with open(os.path.join(SRC, rel), encoding="utf-8") as f:
        return f.read()


def _raises(fn):
    """fn 抛异常即算通过（用于「未知图标名不能静默画空白」）"""
    try:
        fn()
    except Exception:
        return True
    return False


print("=" * 78)
print("S07 / S06 / S12 验收")
print("=" * 78)

# ---------------------------------------------------------------- 静态检查
main_src = read(os.path.join("main.py"))
icon_src = read(os.path.join("wengao", "ui", "gw_icons.py"))
token_src = read(os.path.join("wengao", "infra", "gw_tokens.py"))
manual_src = read(os.path.join("wengao", "ui", "gw_manual.py"))

def code_lines(src):
    """只留可执行代码行：去掉注释、docstring 与纯说明文字。

    判据必须落在代码上——注释里写「原来用的是 CURRENT_THEME == "dark"」
    是说明历史，不是还在用它。这两者混淆过一次，断言就变成永远失败。
    """
    out, in_doc = [], False
    for line in src.splitlines():
        stripped = line.strip()
        if not in_doc and (stripped.startswith('"""') or stripped.startswith("'''")):
            q = '"""' if stripped.startswith('"""') else "'''"
            # 同一行里出现两次才是单行 docstring；只有一次说明后面还有内容
            if stripped.count(q) >= 2:
                continue
            in_doc = True
            continue
        if in_doc:
            # 收尾引号可能独占一行，也可能跟代码同行（如 `... """`）
            for q in ('"""', "'''"):
                if q in stripped:
                    in_doc = False
                    break
            continue
        if stripped.startswith("#"):
            continue
        out.append(line)
    return "\n".join(out)


main_code = code_lines(main_src)
manual_code = code_lines(manual_src)

print("\n[一] S07 标题栏：按真实亮度判定，覆盖所有顶层窗")

rec("深色判定不再写死主题键",
    'CURRENT_THEME == "dark"' not in main_code,
    "旧写法仍在代码里" if 'CURRENT_THEME == "dark"' in main_code else "")
rec("深色判定改用 relative_luminance",
    "T.relative_luminance(PAPER)" in main_src)
rec("高对比强制走深色标题栏",
    "if HC_ON:" in main_src and "return True" in main_src)
rec("有面向任意顶层窗的染色入口",
    "def _tint_window_titlebar(self, win)" in main_src)
rec("有「刷一遍所有窗口」的入口",
    "def _tint_all_titlebars(self)" in main_src)
rec("主题切换后刷全部窗口（不只主窗）",
    "self.root.after(60, self._tint_all_titlebars)" in main_src)
rec("Win10 深色开关用属性 20/19",
    "for attr in (20, 19):" in main_src)
rec("Win11 底/字色用属性 35/36",
    "(35, bgr(PAPER))" in main_src and "(36, bgr(INK))" in main_src)
rec("失败时静默跳过且不影响显示",
    main_src.count("except Exception:\n            pass") > 0)

# ---------------------------------------------------------------- S06 分级
print("\n[二] S06 二级窗口分级：共享 helper 而非各写一套")

rec("有统一的工具窗规范 helper",
    "def _sheet_toolwin(self, win, head=None" in main_src)
rec("helper 负责解 transient",
    'win.transient("")' in main_src)
rec("helper 负责双击头部最大化",
    'head.bind("<Double-Button-1>", toggle' in main_src)
rec("helper 支持 F11",
    'win.bind("<F11>", toggle)' in main_src)
rec("规则窗接入统一 helper",
    "self.app._sheet_toolwin(self, head" in main_src)
rec("校验窗接入统一 helper",
    main_src.count("_sheet_toolwin(self, head") >= 2)
rec("设置窗接入统一 helper",
    "self._sheet_toolwin(win, win_head" in main_src)
rec("设置窗可调整大小且记忆几何",
    'resizable=True, remember="settings"' in main_src)
rec("设置窗默认 780×640、下限 680×520",
    'exact=True, minsize=(680, 520)' in main_src)
rec("规则/校验窗给了 exact 与 minsize",
    'exact=True, minsize=(660, 480)' in main_src
    and 'exact=True, minsize=(640, 480)' in main_src)
rec("_sheet 支持 exact（不被宽度阶梯吸附）",
    'if cfg.get("exact") and cfg["w"]' in main_src)
rec("记忆尺寸只在 normal 态记录（最大化不污染）",
    'if str(win.state()) == "normal":' in main_src)
rec("手册头部不再用「最大化 ⤢」文字标签",
    "最大化 ⤢" not in manual_code and "还原 ⤡" not in manual_code)
rec("手册窗内不再有最大化图标按钮（标题栏已有系统那颗）",
    'app.icon_btn(head, "maximize"' not in manual_src
    and "zoom_btn" not in manual_src and "_sync_max_btn" not in manual_src)
rec("main.py 不再造窗内最大化图标按钮（_zoom_btn 已移除）",
    "_zoom_btn" not in main_src)

# ---------------------------------------------------------------- S12 图标层
print("\n[三] S12 图标层：无硬编码色、24 网格、三风格")

hexes = re.findall(r"#[0-9A-Fa-f]{6}\b", icon_src)
rec("gw_icons 无硬编码色值", not hexes, "found=%s" % hexes[:5])
rec("图标网格与线宽取自令牌",
    "from wengao.infra.gw_tokens import ICON_GRID, ICON_STROKE" in icon_src)
rec("提供 line / fill / duotone 三风格",
    all(s in icon_src for s in ('"fill"', '"duotone"', '"line"')))
rec("IconButton 三档热区固定 24/28/36",
    'SIZES = {"s": 24, "m": 28, "l": 36}' in icon_src
    or "SIZES = {\"s\": 24, \"m\": 28, \"l\": 36}" in icon_src.replace("'", '"'))
rec("IconButton 声明几何身份为 Label（换实现不改路径）",
    'self.geom_class = "Label"' in icon_src)
rec("IconButton 支持键盘 Space/Return",
    '"<space>"' in icon_src and '"<Return>"' in icon_src)
rec("IconButton 有可访问名称",
    "accessible_name" in icon_src)
rec("主题有 icon_style 出口（line/fill/duotone）",
    "def icon_style(key)" in token_src)
rec("theme_style 同时给出 icon_style",
    'st["icon_style"] = st.get("icon", "line")' in token_src)
rec("高对比主题图标统一 fill",
    re.search(r'"hc":.*?icon": "fill"', token_src, re.S) is not None)

# ---------------------------------------------------------------- 运行时
print("\n[四] 运行时：真实窗口与真实绘制")

import main as m
from wengao.ui import gw_icons as ICON
from wengao.infra import gw_tokens as T

root = tk.Tk()
root.geometry("1200x800+80+60")
app = m.App(root)
root.update()
root.update_idletasks()


def pump(n=3):
    for _ in range(n):
        root.update()
        root.update_idletasks()


# S07：逐主题核对深色判定与内容底色是否同向
print("\n  -- S07 逐主题按亮度判深浅 --")
old_theme = m.CURRENT_THEME
for key, _label in m.THEME_ORDER:
    try:
        m.apply_theme(key)
        pump(1)
        lum = T.relative_luminance(m.PAPER)
        dark = app._titlebar_dark()
        want_dark = lum < 0.5
        # auto 走系统偏好，不强行比对
        if key == "auto":
            rec("主题 %-10s 判定可用" % key, isinstance(dark, bool), "dark=%s" % dark)
        else:
            rec("主题 %-10s 亮度 %.3f → 标题栏深=%s" % (key, lum, dark),
                dark == want_dark, "期望 %s" % want_dark)
    except Exception as exc:
        rec("主题 %-10s" % key, False, exc)

# 重点点名报告里被漏掉的五套
print("\n  -- 报告点名的五套深底主题 --")
for key in ("nord", "dracula", "catppuccin", "one", "hc"):
    try:
        m.apply_theme(key)
        pump(1)
        rec("%-11s 现在判为深色标题栏" % key, app._titlebar_dark() is True)
    except Exception as exc:
        rec("%-11s" % key, False, exc)

# 高对比：不管底色多亮都强制深
print("\n  -- 高对比强制深色 --")
saved_hc = m.HC_ON
try:
    m.apply_contrast(True)
    m.apply_theme("gbold")
    pump(1)
    rec("高对比下即使浅色底也判深色", app._titlebar_dark() is True,
        "lum=%.3f hc=%s" % (T.relative_luminance(m.PAPER), m.HC_ON))
finally:
    m.apply_contrast(saved_hc)
    m.apply_theme(old_theme)
    pump(1)

# S12：逐图标 × 逐风格真画一遍
print("\n  -- S12 图标真画（17 张 × 3 风格） --")
cv = tk.Canvas(root, width=60, height=60, bg=app._pal()["surface"],
               highlightthickness=0, bd=0)
cv.pack()
pal = app._pal()
bad = []
for name in ICON.names():
    for style in ("line", "fill", "duotone"):
        try:
            cv.delete("all")
            items = ICON.draw(cv, name, pal["text"], size=32, style=style)
            if not items:
                bad.append("%s/%s 无图元" % (name, style))
        except Exception as exc:
            bad.append("%s/%s %s" % (name, style, exc))
rec("17 张图标 × 3 风格全部画得出", not bad, bad[:3])
rec("未知图标名当场报错（不静默画空白）",
    _raises(lambda: ICON.draw(cv, "no_such_icon", pal["text"], 24)))

# IconButton 三档热区
print("\n  -- S12 IconButton 三档热区与状态 --")
sizes = {}
for tag, size in (("s", 24), ("m", 28), ("l", 36)):
    b = app.icon_btn(root, "maximize", None, size=tag, tip="测试")
    b.pack()
    pump(1)
    sizes[tag] = (b.winfo_reqwidth(), b.winfo_reqheight(), app.px(size))
rec("三档请求尺寸 = px(24/28/36)",
    all(sizes[t][0] == sizes[t][1] == sizes[t][2] for t in sizes),
    sizes)

b = app.icon_btn(root, "maximize", None, size="m", tip="最大化窗口")
b.pack()
pump(1)
req0 = (b.winfo_reqwidth(), b.winfo_reqheight())
b._hover = True
b._paint()
pump(1)
req1 = (b.winfo_reqwidth(), b.winfo_reqheight())
b._pressed = True
b._hover = False
b._paint()
pump(1)
req2 = (b.winfo_reqwidth(), b.winfo_reqheight())
b._pressed = False
b.set_enabled(False)
pump(1)
req3 = (b.winfo_reqwidth(), b.winfo_reqheight())
rec("悬停/按下/禁用都不改请求尺寸（几何零影响）",
    req0 == req1 == req2 == req3, "%s %s %s %s" % (req0, req1, req2, req3))
rec("禁用后移出 Tab 序列",
    int(b.cget("takefocus")) == 0)
b.set_enabled(True)
rec("重新启用后回到 Tab 序列", int(b.cget("takefocus")) == 1)
rec("图标可按状态替换（maximize ↔ restore）",
    (b.set_icon("restore", "还原") or b.icon()) == "restore")

# S06：真实开设置窗，验证分级落地
print("\n  -- S06 设置窗真开：可调整 / 记忆 / 图标 --")
sw = app.open_settings()
pump(4)
rec("设置窗已打开", sw is not None and sw.winfo_exists())
rec("设置窗可调整大小", tuple(int(x) for x in sw.resizable()) == (1, 1),
    sw.resizable())
rec("设置窗已解 transient（系统三颗按钮齐全）",
    str(sw.transient()).strip() == "", repr(str(sw.transient())))
rec("设置窗下限为 680×520 设计像素",
    tuple(sw.minsize()) == (680, 520), sw.minsize())
rec("设置窗宽度落在 780（不被阶梯吸附成 760）",
    sw.winfo_width() in (780, app.px(780)), sw.winfo_width())
zb = getattr(sw, "_zoom_btn", None)
rec("设置窗内不再有最大化图标按钮（2026-12-26 改）", zb is None)
rec("设置窗绑定了 F11", bool(sw.bind("<F11>")))
# 最大化 → 还原回原位（原来用 `_zoom_btn.invoke()` 触发还原；按钮已移除，
# 改走与按钮同一个 toggle：再按一次 F11 的绑定脚本）
before = (sw.winfo_width(), sw.winfo_height(), sw.winfo_x(), sw.winfo_y())
sw.state("zoomed")
pump(3)
rec("最大化后状态为 zoomed", sw.state() == "zoomed")
_f11 = sw.bind("<F11>")
_f11_ran = bool(_f11)
if _f11:
    try:
        # 绑定脚本里带 %# %b %w … 占位符，直接 eval 不会替换（回调拿错参数被 catch 吞掉）；
        # 必须像 test_taskui_shell.py 那样先替掉再 eval。
        _s = _f11
        for _k, _v in (("#", 0), ("b", 0), ("f", 0), ("h", 0), ("k", 65480),
                       ("s", 0), ("t", 0), ("x", 0), ("y", 0), ("A", "??"),
                       ("E", 0), ("K", "??"), ("N", "F11"), ("T", 0),
                       ("X", 0), ("Y", 0), ("D", 0)):
            _s = _s.replace("%" + _k, str(_v))
        _s = _s.replace("%w", str(sw)).replace("%W", str(sw))
        sw.tk.eval("catch {%s} __r; set __r" % _s)
    except Exception:
        _f11_ran = False
    pump(3)
rec("F11 能切回 normal（窗口状态回到非最大化）", _f11_ran and sw.state() != "zoomed",
    sw.state())
after = (sw.winfo_width(), sw.winfo_height(), sw.winfo_x(), sw.winfo_y())
rec("还原后回到原尺寸与位置", after == before, "%s → %s" % (before, after))
app.close_settings()
pump(2)

print("\n" + "=" * 78)
if FAILED:
    print("失败 %d 项：" % len(FAILED))
    for f in FAILED:
        print("  - " + f)
    sys.exit(1)
print("全部通过")
