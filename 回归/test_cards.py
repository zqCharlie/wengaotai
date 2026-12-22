# -*- coding: utf-8 -*-
"""文件卡片与文字入口的测试（要开窗口，用带 Tcl 的 Python 跑）。

跑法：cd 回归 && python test_cards.py
"""

import os
import sys
import tkinter as tk

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))

import main as M      # noqa: E402


def settings_path():
    """设置文件路径（迭代18：gw_paths 惰性提供，不再是 M.SETTINGS_FILE）"""
    import gw_paths as P
    return P.settings_file()

FAILS = []


def eq(name, got, want, tol=0):
    ok = (abs(got - want) <= tol) if isinstance(want, (int, float)) and isinstance(got, (int, float)) \
        else (got == want)
    print("  %s %s：%r" % ("✓" if ok else "✗", name, got))
    if not ok:
        FAILS.append("%s（得到 %r，应为 %r）" % (name, got, want))


def main():
    backup = None
    if os.path.exists(settings_path()):
        backup = open(settings_path(), "rb").read()
    try:
        return _run()
    finally:
        if backup is not None:
            with open(settings_path(), "wb") as f:
                f.write(backup)


def _run():
    root = tk.Tk()
    app = M.App(root)
    root.update()

    samples = [os.path.join(ROOT, "回归", "样稿", n) for n in
               ("01-下行文.docx", "02-上行文.docx", "03-格式混乱.docx")]
    samples = [p for p in samples if os.path.exists(p)]
    eq("有样稿可用", len(samples) >= 2, True)
    app.add_paths(samples)
    root.update()
    eq("卡片数量", len(app.files), len(samples))

    rows = app.inner.winfo_children()
    eq("行容器数", len(rows) >= len(samples), True)

    # 选中态：左侧竖条 3px、印泥红；未选中行竖条与底色同色
    app.select_file(0)
    root.update()

    def bar_of(idx):
        line = app.inner.winfo_children()[idx].winfo_children()[1]   # [0]=顶部分隔线
        bar = line.winfo_children()[0]
        return bar.winfo_width(), bar.cget("bg")

    w0, c0 = bar_of(0)
    eq("选中行竖条宽", w0, app.px(3), tol=1)
    eq("选中行竖条色", c0, M.SEAL)
    w1, c1 = bar_of(1)
    eq("未选中行竖条隐形", c1, M.PANEL)

    # 悬停未选中行：竖条转为 HAIR，整行底色转 DOCK
    row1 = app.inner.winfo_children()[1]
    line1 = row1.winfo_children()[1]
    body1 = line1.winfo_children()[1]
    body1.event_generate("<Enter>")
    root.update()
    eq("悬停后竖条可见", bar_of(1)[1], M.HAIR)
    eq("悬停后行底色", body1.cget("bg"), M.DOCK)
    body1.event_generate("<Leave>")
    root.update()
    eq("移开后还原", bar_of(1)[1], M.PANEL)

    # 文字入口：字体提示行是可点的统一按钮；齐备时自动禁用（本机缺字体就是可点的）
    fs = app.font_state
    g = getattr(fs, "_gw", None)
    eq("字体提示是统一按钮", g is not None, True)
    bad = [r for r in getattr(app, "_font_rows", []) if r["state"] in ("miss", "near")]
    eq("缺字体时可点 / 齐备时禁用", g["enabled"], bool(bad))
    app.btn_enable(fs, True)
    hits = []
    app.font_state._gw["cmd"] = lambda: hits.append(1)
    app._btn_activate(fs)
    eq("启用后可点", len(hits), 1)

    # 迭代18：输出结果两入口收进「更多」菜单，独立按钮为兼容占位 None
    eq("open_out/redo 兼容占位为 None",
       (app.open_out, app.redo) == (None, None), True)

    root.destroy()
    print("\n结果：%s" % ("全部通过" if not FAILS else "失败 %d 项：\n  %s" % (len(FAILS), "\n  ".join(FAILS))))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
