# -*- coding: utf-8 -*-
"""滚轮派发测试：鼠标停在输入框 / 最近行 / 下拉框上也要能滚所在的那一页。

跑法：cd 回归 && python test_scroll.py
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


def ok(name, cond, note=""):
    print("  %s %s%s" % ("✓" if cond else "✗", name, ("（%s）" % note) if note else ""))
    if not cond:
        FAILS.append(name + ("（%s）" % note if note else ""))


class Ev(object):
    def __init__(self, widget, delta=-120):
        self.widget = widget
        self.delta = delta
        self.num = 0
        self.x_root = -1      # 屏幕外：走 event.widget 这条兜底链
        self.y_root = -1


def find(w, cls):
    """递归找第一个某类控件"""
    for c in w.winfo_children():
        if isinstance(c, cls):
            return c
        got = find(c, cls)
        if got is not None:
            return got
    return None


def main():
    backup = None
    if os.path.exists(settings_path()):
        backup = open(settings_path(), "rb").read()
    try:
        root = tk.Tk()
        app = M.App(root)
        root.update()

        # --- 替身：记录谁被滚了
        hits = []

        def fake_wheel(ev, tag):
            def run(_e):
                hits.append(tag)
            return run

        app.tab_format._wheel = fake_wheel(None, "format")
        app.tab_format.canvas._gw_handler = app.tab_format._wheel
        app._on_wheel = fake_wheel(None, "files")
        app.canvas._gw_handler = app._on_wheel

        # 1) 右栏里的输入框
        deep = find(app.tab_format.inner, tk.Entry)
        ok("右栏里找到输入框", deep is not None)
        app._wheel_router(Ev(deep))
        ok("输入框/标签上滚 → 滚所在页", hits == ["format"], str(hits))

        # 2) 自绘勾选框里的方框（Canvas）
        hits.clear()
        cb = find(app.tab_format.inner, tk.Canvas)
        ok("右栏里找到自绘勾选框", cb is not None)
        if cb is not None:
            app._wheel_router(Ev(cb))
            ok("勾选框上滚 → 滚所在页", hits == ["format"], str(hits))

        # 3) 左栏文件行里的标签：滚的是左栏
        hits.clear()
        app.add_paths([os.path.join(HERE, "样稿", "01-下行文.docx")])
        root.update()
        inner_lbl = find(app.inner, tk.Label)
        ok("左栏行里有标签", inner_lbl is not None)
        if inner_lbl is not None:
            app._wheel_router(Ev(inner_lbl))
            ok("文件行上滚 → 滚左栏", hits == ["files"], str(hits))

        # 4) 日志框不归滚轮派发管（自己滚自己）
        hits.clear()
        got = app._wheel_router(Ev(app.log))
        ok("日志框不拦截", got is None and hits == [], "%r %r" % (got, hits))

        # 5) 真的滚：临时塞一个超高块，滚一下 yview 要变
        app.tab_format._wheel = M.Scroll._wheel.__get__(app.tab_format)
        app.tab_format.canvas._gw_handler = app.tab_format._wheel
        tall = tk.Frame(app.tab_format.inner, bg=M.PANEL, height=app.px(1200))
        tall.pack(fill="x")
        root.update()
        app.switch_tab("format")
        root.update()
        before = app.tab_format.canvas.yview()
        app.tab_format._wheel(Ev(app.tab_format.inner))
        root.update()
        after = app.tab_format.canvas.yview()
        ok("内容超高时确实滚了", after[0] > before[0],
           "%r → %r" % (before, after))
        tall.destroy()

        root.destroy()
    finally:
        if backup is not None:
            with open(settings_path(), "wb") as f:
                f.write(backup)
    print("\n结果：%s" % ("全部通过" if not FAILS else
                        "失败 %d 项：\n  %s" % (len(FAILS), "\n  ".join(FAILS))))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
