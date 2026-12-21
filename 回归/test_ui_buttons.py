# -*- coding: utf-8 -*-
"""按钮统一后的规格测试：四层级 × 三尺寸 × 六状态。

这个测试要开窗口（Tk），所以只能用带 Tcl 的 Python 跑；
沙箱里那个 python 没有 init.tcl，会直接报错——不是代码的问题。

跑法：cd 回归 && python test_ui_buttons.py
"""

import os
import sys
import tkinter as tk

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "src"))

import main as M            # noqa: E402
import gw_tokens as T       # noqa: E402

FAILS = []


def eq(name, got, want, tol=0):
    ok = (abs(got - want) <= tol) if isinstance(want, (int, float)) and isinstance(got, (int, float)) \
        else (got == want)
    print("  %s %s：%r" % ("✓" if ok else "✗", name, got))
    if not ok:
        FAILS.append("%s（得到 %r，应为 %r）" % (name, got, want))


def main():
    root = tk.Tk()
    app = M.App(root)
    root.update()          # 键事件要送到有焦点的真窗口，所以这里不隐藏（跑起来会在屏幕上闪一下）
    host = tk.Frame(root, bg=M.PAPER)
    host.pack()

    hits = []
    mk = lambda level, size, text="按钮": app._button(host, text, lambda: hits.append(1),
                                                      level=level, size=size)

    # 1 三尺寸真的分三档高度
    for size, want in (("s", T.BTN["xs"]), ("m", T.BTN["md"]), ("l", T.BTN["lg"])):
        b = mk("secondary", size)
        b.pack()
        root.update_idletasks()
        eq("高度档 %s" % size, b.winfo_reqheight(), app.px(want), tol=3)
        b.destroy()

    # 2 同档不同层级等高（只靠底色分主次，不靠变大）
    hs = {}
    for level in ("primary", "secondary", "danger"):
        b = mk(level, "m")
        b.pack()
        root.update_idletasks()
        hs[level] = b.winfo_reqheight()
        b.destroy()
    eq("同档等高", len(set(hs.values())), 1)

    # 3 六状态都不改尺寸
    b = mk("secondary", "m")
    b.pack()
    root.update_idletasks()
    base = (b.winfo_reqwidth(), b.winfo_reqheight())
    for kw in ({"hover": True}, {"press": True}, {"focus": True}):
        app._btn_paint(b, **kw)
        root.update_idletasks()
    app.btn_enable(b, False)
    root.update_idletasks()
    app.btn_loading(b, True)
    root.update_idletasks()
    eq("状态不改宽高", (b.winfo_reqwidth(), b.winfo_reqheight()), base)
    app.btn_reset(b)

    # 4 各层级的默认观感（取色令牌，不写死色值）
    eq("主操作为实底", b.master.children and mk("primary", "m").cget("bg"), M.SEAL)
    eq("次操作为细边", mk("secondary", "m").cget("bg"), M.PAPER)
    eq("危险为浅红底", mk("danger", "m").cget("bg"), M.SOFT_ERR)
    eq("文字按钮无边框", mk("text", "m").cget("highlightthickness"), 0)

    # 5 禁用与加载都不响，启用后正常响
    hits.clear()
    b2 = mk("secondary", "m")
    b2.pack()
    app.btn_enable(b2, False)
    app._btn_activate(b2)
    eq("禁用不触发", len(hits), 0)
    app.btn_enable(b2, True)
    app._btn_activate(b2)
    eq("启用后触发", len(hits), 1)
    app.btn_loading(b2, True)
    app._btn_activate(b2)
    eq("加载中不触发", len(hits), 1)
    app.btn_reset(b2)

    # 6 键盘可达：Tab 焦点 + 回车触发
    eq("可拿焦点", bool(b2.cget("takefocus")), True)
    root.focus_force()
    b2.focus_set()
    root.update()
    b2.event_generate("<Return>")
    root.update()
    eq("回车触发", len(hits), 2)

    # 7 聚焦时边框转印泥红，且不改尺寸
    app._btn_paint(b2, focus=True)
    eq("聚焦环颜色", b2.cget("highlightbackground"), M.SEAL)
    app._btn_paint(b2, focus=False)

    # 8 加载态换文案后，恢复时回到建按钮时那句
    app.btn_loading(b2, True, text="处理中…")
    eq("加载文案", b2.cget("text"), "处理中…")
    app.btn_reset(b2)
    eq("回原文案", b2.cget("text"), "按钮")

    # 9 整窗只能有一个主操作（同屏主操作 ≤1）
    primaries = []
    for w in host.winfo_children():
        g = getattr(w, "_gw", None)
        if g and g["level"] == "primary":
            primaries.append(w.cget("text"))
    print("  · 临时区主操作：%s" % (primaries or "无"))

    def walk(w, out):
        g = getattr(w, "_gw", None)
        if g and g["level"] == "primary":
            out.append(w.cget("text"))
        for c in w.winfo_children():
            walk(c, out)
    allprim = []
    walk(root, allprim)
    eq("整窗主操作数", len(allprim), 1)

    # 10 实现只有一份：四个老名字都得转调 _button，不许各写一套
    src = open(os.path.join(os.path.dirname(HERE), "src", "main.py"), encoding="utf-8").read()
    eq("_button 只有一处实现", src.count("def _button("), 1)
    for fam in ("_ghost_button", "_plain_button", "_solid_button", "_link_button"):
        body_start = src.find("def %s(" % fam)
        body = src[body_start:body_start + 400]
        eq("%s 转调统一实现" % fam, "self._button(" in body, True)

    root.destroy()
    print("\n结果：%s" % ("全部通过" if not FAILS else "失败 %d 项：\n  %s" % (len(FAILS), "\n  ".join(FAILS))))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
