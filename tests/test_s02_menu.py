# -*- coding: utf-8 -*-
"""S02 菜单统一工厂（质检报告第8章 S02）。

守的是「全应用只有一套菜单外观」：
  1. `main.py` 里除工厂内部那一处 `tk.Menu(` 外，不许再直接建菜单；
  2. 主菜单栏 + 所有级联子菜单 + 右键菜单 + 「更多」菜单，10 个外观参数完全一致；
  3. 每套主题下菜单底色/字色都等于该主题的 surface/text（不残留系统浅色）；
  4. 禁用项前景与底色的对比度 ≥3.0（禁用态 WCAG 豁免，但深底上不能糊成一片）。

已知限制（不在本测试范围）：Windows 顶层菜单栏那条由系统绘制，颜色参数可能不生效。
下拉子菜单是 Tk 自绘的，能主题化。

跑法：py -3.12 tests/test_s02_menu.py
"""
import os
import re
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
_SRC = os.path.join(_ROOT, "src")
for p in (_SRC,):
    if p not in sys.path:
        sys.path.insert(0, p)

import tkinter as tk                        # noqa: E402

import main as M                            # noqa: E402

_FAIL = []


def ok(name, cond, detail=""):
    if cond:
        print("  \u2713 %s" % name)
    else:
        print("  \u2717 %s  %s" % (name, detail))
        _FAIL.append(name)


def eq(name, got, want):
    ok(name, got == want, "期望 %r 实际 %r" % (want, got))


MAIN_PY = os.path.join(_SRC, "main.py")


print("\n一、源码：菜单创建只剩工厂一处")
src = open(MAIN_PY, encoding="utf-8").read()
# 真代码行 = 含 `tk.Menu(` 且不是注释、也不是 docstring 里的说明文字。
# 判据用「行首缩进后是标识符/赋值」，比单纯排 `#` 稳——docstring 里的
# `tk.Menu(...)` 是在反引号包着的散文里，不构成创建。
code_lines = []
for ln in src.splitlines():
    s = ln.strip()
    if "tk.Menu(" not in s:
        continue
    if s.startswith("#") or s.startswith("`"):
        continue
    if "=" not in s and not s.startswith("return "):
        continue
    code_lines.append(ln)
eq("tk.Menu( 只剩 1 处（工厂内）", len(code_lines), 1)
ok("工厂内那处带完整参数",
   any("**kw" in ln for ln in code_lines), str(code_lines))
ok("不再有 activebackground=HAIR 的菜单写法",
   not re.search(r"tk\.Menu\([^)]*activebackground=HAIR", src, re.S))
ok("工厂设了 disabledforeground", "disabledforeground" in src)
ok("工厂设了 selectcolor", "selectcolor" in src)
ok("工厂设了 activeborderwidth", "activeborderwidth" in src)


print("\n二、实例：所有菜单 10 个外观参数一致")
root = tk.Tk()
app = M.App(root)
root.update()

menus = []
bar = root.nametowidget(root.cget("menu"))
menus.append(bar)


def collect(m):
    try:
        last = m.index("end")
    except Exception:
        return
    if last is None:
        return
    for i in range(int(last) + 1):
        try:
            if m.type(i) == "cascade":
                sub = m.nametowidget(m.entrycget(i, "menu"))
                menus.append(sub)
                collect(sub)
        except Exception:
            pass


collect(bar)
for name in ("more_menu", "log_menu"):
    mm = getattr(app, name, None)
    if mm is not None:
        menus.append(mm)

ok("至少收到 5 个菜单", len(menus) >= 5, "%d 个" % len(menus))

EXPECT = {"background": "PANEL", "foreground": "INK",
          "activebackground": "SEL_BG", "activeforeground": "INK",
          "disabledforeground": "FAINT", "selectcolor": "PANEL"}
for k, tok in EXPECT.items():
    want = str(globals_lookup := getattr(M, tok))
    diff = []
    for m in menus:
        try:
            got = str(m.cget(k))
        except Exception:
            continue
        if got.upper() != want.upper():
            diff.append("%s=%s(期望 %s)" % (str(m), got, want))
    eq("全部菜单 %s 一致" % k, diff, [])

for k, want in (("borderwidth", "0"), ("activeborderwidth", "0"),
                ("relief", "flat"), ("tearoff", "0")):
    diff = []
    for m in menus:
        try:
            got = str(m.cget(k))
        except Exception:
            continue
        if got != want:
            diff.append("%s=%s" % (str(m), got))
    eq("全部菜单 %s = %s" % (k, want), diff, [])


print("\n三、逐主题：菜单颜色跟着主题走，且禁用项可辨")
_bad = []
for key, _label in M.THEME_ORDER:
    M.apply_theme(key)
    app._rebuild_menus() if hasattr(app, "_rebuild_menus") else None
    # 直接调工厂造一个新菜单，验证它在当前主题下的取值
    m = app._menu()
    pal = app._pal()
    bg = str(m.cget("background")).upper()
    fg = str(m.cget("foreground")).upper()
    dis = str(m.cget("disabledforeground")).upper()
    act = str(m.cget("activebackground")).upper()
    eq("%s 菜单底 = surface" % key, bg, pal["surface"].upper())
    eq("%s 菜单字 = text" % key, fg, pal["text"].upper())
    eq("%s 悬停底 = selection" % key, act, pal["selection"].upper())
    # 禁用项对比度（对菜单底）
    r = M.T.contrast_ratio(dis, bg)
    ok("%s 禁用项对比度 ≥3.0" % key, r >= 3.0, "实测 %.2f (%s on %s)" % (r, dis, bg))
    if r < 3.0:
        _bad.append(key)
    m.destroy()

eq("没有对比度不达标的主题", _bad, [])
root.destroy()


print("\n" + "=" * 60)
if _FAIL:
    print("失败 %d 项：" % len(_FAIL))
    for n in _FAIL:
        print("  - %s" % n)
    sys.exit(1)
print("S02 菜单统一工厂：全部通过")
