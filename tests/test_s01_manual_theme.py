# -*- coding: utf-8 -*-
"""S01 / S08 手册主题化与目录滚动（质检报告第8章）。

S01：手册原来 8 个写死浅色常量 + 28 处十六进制色，深色主题下是一整块浅色窗口。
     改成从 App 的 pal 取色后，逐主题验证：正文底 == surface（不是白纸 paper）、
     h2 用 accent、cap 用 surface2、提示块用 S11 的 soft 令牌，且**源码里除兜底表外
     没有任何内联十六进制色**。
S08：左侧 14 章目录必须包在 Canvas + ThinBar 里（可纵向滚动），且高亮章能被滚进可视区。

跑法：py -3.12 tests/test_s01_manual_theme.py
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

import tkinter as tk                       # noqa: E402

from wengao.ui import gw_manual            # noqa: E402

_FAIL = []


def ok(name, cond, detail=""):
    if cond:
        print("  \u2713 %s" % name)
    else:
        print("  \u2717 %s  %s" % (name, detail))
        _FAIL.append(name)


def eq(name, got, want):
    ok(name, got == want, "期望 %r 实际 %r" % (want, got))


MANUAL_PY = os.path.join(_SRC, "wengao", "ui", "gw_manual.py")
HTML = os.path.join(_ROOT, "manual", "index.html")


print("\n一、源码层面：不再有内联十六进制色（S01 核心）")
src = open(MANUAL_PY, encoding="utf-8").read()
# _FALLBACK 那段之外的 hex 都不允许
lines = src.splitlines()
_fallback_start = None
_fallback_end = None
for i, ln in enumerate(lines):
    if ln.startswith("_FALLBACK = {"):
        _fallback_start = i
    elif _fallback_start is not None and _fallback_end is None and ln.startswith("}"):
        _fallback_end = i
inline = []
for i, ln in enumerate(lines):
    if _fallback_start is not None and _fallback_start <= i <= (_fallback_end or 0):
        continue
    if re.search(r'"#[0-9A-Fa-f]{6}"', ln):
        inline.append("%d: %s" % (i + 1, ln.strip()))
eq("除兜底表外无内联 hex", inline, [])
ok("不再 import 原生 Scrollbar 用色", "activebackground" not in src)
ok("用 ThinBar 替换原生滚动条", "UI.ThinBar" in src)
ok("正文背景取 pal['surface'] 而非白纸", 'PAPER, SIDE = pal["surface"]' in src)


print("\n二、解析：手册 14 章都能读出锚点")
items, chapters = gw_manual.parse(HTML)
ok("章节数 ≥ 14", len(chapters) >= 14, "实际 %d" % len(chapters))
ok("每章都有锚点", all(a for a, _t in chapters), str([a for a, _t in chapters if not a]))
ok("每章都有标题", all(t for _a, t in chapters), str([t for _a, t in chapters if not t]))
ok("正文有内容项", len(items) > 100, "%d 项" % len(items))


print("\n三、11 套主题下逐项验证取色（S01 验收）")
import main as M                            # noqa: E402

root = tk.Tk()
root.withdraw()
app = M.App(root)
_built = []
try:
    for key, _label in M.THEME_ORDER:
        M.apply_theme(key)
        pal = app._pal()
        win = tk.Toplevel(root)
        win.withdraw()
        gw_manual.build(app, win, HTML, None)
        root.update_idletasks()
        txt = win._manual_text

        eq("%s 正文底 = surface" % key,
           str(txt.cget("bg")).upper(), pal["surface"].upper())
        eq("%s h1 用 text" % key,
           str(txt.tag_cget("h1", "foreground")).upper(), pal["text"].upper())
        eq("%s h2 用 accent" % key,
           str(txt.tag_cget("h2", "foreground")).upper(), pal["accent"].upper())
        eq("%s 图注底 = surface2" % key,
           str(txt.tag_cget("cap", "background")).upper(),
           pal["surface2"].upper())
        eq("%s 提示块底 = info_soft" % key,
           str(txt.tag_cget("tip", "background")).upper(),
           pal["info_soft"].upper())
        eq("%s 注意块底 = warn_soft" % key,
           str(txt.tag_cget("warn", "background")).upper(),
           pal["warn_soft"].upper())
        eq("%s 正文色 = text" % key,
           str(txt.tag_cget("p", "foreground")).upper(), pal["text"].upper())
        # 深色主题必须真的是深色底（不是白）
        lum = M.T.relative_luminance(str(txt.cget("bg")))
        if key in ("dark", "nord", "dracula", "catppuccin", "one", "hc"):
            ok("%s 正文底是深色（亮度 <0.5）" % key, lum < 0.5, "%.3f" % lum)
        else:
            ok("%s 正文底是浅色（亮度 >0.5）" % key, lum > 0.5, "%.3f" % lum)
        _built.append(key)
        win.destroy()
finally:
    root.destroy()

eq("覆盖全部 11 套主题", len(_built), 11)


print("\n四、S08 目录滚动容器")
ok("目录列表放在 Canvas 内（create_window）", "_nav_win = nav_cv.create_window" in src)
ok("目录有 scrollregion 更新", "scrollregion=(0, 0, need" in src)
ok("目录配了 ThinBar", "nav_bar = UI.ThinBar" in src)
ok("高亮章会滚进可视区", "_nav_ensure_visible" in src)
ok("高亮字体加粗", '"bold") if on' in src)
ok("目录宽仍约 188 设计像素", "nav_w = p(188)" in src)


print("\n五、压力：14 章 + 长标题在最小窗高下最后一条可点可见")
root = tk.Tk()
root.withdraw()
app2 = M.App(root)
try:
    M.apply_theme("gbold")
    win = tk.Toplevel(root)
    win.geometry("760x560")
    gw_manual.build(app2, win, HTML, None)
    win.update_idletasks()
    root.update()
    rows = getattr(win, "_manual_chapters", [])
    # 只统计目录列表里的标签：头部「最大化 ⤢」也是 cursor="hand2" 的 Label，
    # 按 cursor 全树扫会多算一个。
    nav_list = None

    def find_nav(w):
        """目录列表是那个『父容器是 Canvas 内嵌窗』的 Frame。"""
        found = []
        for ch in w.winfo_children():
            if isinstance(ch, tk.Frame):
                try:
                    if ch.master.__class__.__name__ == "Canvas":
                        found.append(ch)
                except Exception:
                    pass
            found.extend(find_nav(ch))
        return found
    cands = find_nav(win)
    nav_labels = []
    if cands:
        nav_list = max(cands, key=lambda f: len(f.winfo_children()))
        for ch in nav_list.winfo_children():
            if isinstance(ch, tk.Label):
                nav_labels.append(ch)
    ok("找到目录内嵌 Frame", nav_list is not None, "%d 个候选" % len(cands))
    ok("目录标签数量 = 章节数", len(nav_labels) == len(rows),
       "%d vs %d" % (len(nav_labels), len(rows)))
    ok("最后一条目录存在于可视树", bool(nav_labels))
    if nav_labels:
        last = nav_labels[-1]
        # 用 bbox 思路验证：能滚到它
        cv = last.master.master      # nav_list -> nav_cv
        try:
            cv.update_idletasks()
            total = float(last.master.winfo_reqheight())
            view = float(cv.winfo_height())
            ok("目录内容高于可视区（确实需要滚动）", total > view,
               "内容 %.0f vs 可视 %.0f" % (total, view))
            cv.yview_moveto(1.0)
            cv.update_idletasks()
            y0 = float(last.winfo_rooty()) - float(cv.winfo_rooty())
            ok("滚到底后最后一条落在可视区内",
               0 <= y0 <= view, "y=%.0f view=%.0f" % (y0, view))
        except Exception as e:
            ok("目录滚动可用", False, repr(e))
    win.destroy()
finally:
    root.destroy()


print("\n" + "=" * 60)
if _FAIL:
    print("失败 %d 项：" % len(_FAIL))
    for n in _FAIL:
        print("  - %s" % n)
    sys.exit(1)
print("S01/S08 手册主题化与目录滚动：全部通过")
