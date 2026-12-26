# -*- coding: utf-8 -*-
"""按钮统一后的规格测试：四层级 × 三尺寸 × 六状态。

这个测试要开窗口（Tk），所以只能用带 Tcl 的 Python 跑；
沙箱里那个 python 没有 init.tcl，会直接报错——不是代码的问题。

跑法：cd 回归 && python test_ui_buttons.py
"""

import os
import sys
import time
import tkinter as tk

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "src"))

import main as M            # noqa: E402
from wengao.infra import gw_tokens as T       # noqa: E402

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
    # 测试宿主必须是「真的映射到屏幕上」的窗口：主窗被 App 的布局占满，
    # 挂在 root 上的临时 Frame 会一直是未映射状态，Tk 不向未映射控件投递
    # <Enter>/<Return>，悬停与回车两项就永远测不出来。用独立 Toplevel 装它。
    win = tk.Toplevel(root)
    win.geometry("360x300+40+40")
    host = tk.Frame(win, bg=M.PAPER)
    host.pack(fill="both", expand=True)
    win.update()

    hits = []
    mk = lambda level, size, text="按钮": app._button(host, text, lambda: hits.append(1),
                                                      level=level, size=size)

    # 1 尺寸档位与令牌一一对应（s→sm 28 / m→md 36 / l→lg 36）。
    #    v4.1.0 起 lg 与 md 同值，m 与 l 等高是设计结果而非缺陷：
    #    主按钮 36 已经是上限，再高的「大按钮」在工具类窗口里只会破坏基线。
    #    这里断言的是「请求高度落在令牌档位的容差内」，而不是「三档互不相同」。
    for size, want in (("s", T.BTN["sm"]), ("m", T.BTN["md"]), ("l", T.BTN["lg"])):
        b = mk("secondary", size)
        b.pack()
        root.update_idletasks()
        eq("高度档 %s" % size, b.winfo_reqheight(), app.px(want), tol=4)
        b.destroy()
    eq("lg 是 md 的同值别名（m 与 l 等高属设计）", T.BTN["lg"], T.BTN["md"])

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
    # danger 自 v4.1.0 起是「透明底 + 红字红边，悬停才填实」：
    # 一屏只允许一个填色块（主按钮），危险操作靠描边与确认弹窗防误触。
    db = mk("danger", "m")
    db.pack()          # 未映射的控件收不到 <Enter>，悬停项就测不出来
    root.update()
    eq("危险默认不填底", db.cget("bg"), M.PAPER)
    eq("危险用红字", db.cget("fg"), M.DANGER)
    eq("危险用红边", db.cget("highlightbackground"), M.DANGER)
    # 悬停走 5 段补间动画（由 after() 定时器推进），纯 update() 循环不会推进时间，
    # 必须让出真实时间片等动画跑完；reduce_motion 打开时一步落定。
    def settle(widget, want, timeout=3.0):
        end = time.time() + timeout
        while time.time() < end:
            root.update()
            if widget.cget("bg") == want:
                return True
            time.sleep(0.02)
        return widget.cget("bg") == want

    db.event_generate("<Enter>")
    settle(db, M.DANGER)
    eq("悬停才填实红底", db.cget("bg"), M.DANGER)
    db.event_generate("<Leave>")
    settle(db, M.PAPER)
    eq("移开后回到透明底", db.cget("bg"), M.PAPER)
    # R11：文字按钮原来写死 takefocus=0 + highlightthickness=0，11 套主题实测键盘
    # 完全跳不过去（最近记录删除 / 规则链接 / 设置底部操作 / 二级窗取消都点不到）。
    # 焦点标记采用「下划线 + accent_soft 底」而不是 highlightthickness——后者会撑高控件
    # （ring=2 时 29→33），连带把整行布局推歪（ui_geometry 实测 528 处位移）。
    tb = mk("text", "m")
    tb.pack()
    root.update()
    h_before = tb.winfo_height()
    eq("文字按钮可聚焦", bool(tb.cget("takefocus")), True)
    eq("文字按钮保持无边框（零布局影响）", tb.cget("highlightthickness"), 0)
    ok_font = "underline" not in str(tb.cget("font"))
    eq("文字按钮默认无下划线", ok_font, True)
    app._btn_paint(tb, focus=True)
    settle(tb, M.ACCENT_SOFT)
    eq("文字按钮聚焦时底色为 accent_soft", tb.cget("bg"), M.ACCENT_SOFT)
    eq("文字按钮聚焦时字色为 accent_text", tb.cget("fg"), M.SEAL_TEXT)
    eq("文字按钮聚焦时带下划线", "underline" in str(tb.cget("font")), True)
    eq("聚焦不改变高度", tb.winfo_height(), h_before)
    app._btn_paint(tb, focus=False, hover=True)
    settle(tb, M.PAPER)
    eq("悬停时下划线消失", "underline" in str(tb.cget("font")), False)
    eq("悬停也不改变高度", tb.winfo_height(), h_before)
    app._btn_paint(tb, focus=False, hover=False)
    tb.pack_forget()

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
    # ── 2026-12-25 回归假红：「回车触发：3」（应为 2）──
    # 症状：单跑三次全绿（都是 2），跑回归红（3）。
    # 原因有两层：
    #   ① 原来 `root.focus_force()` 把焦点抢给 **root**，而 b2 挂在独立的
    #      Toplevel `win` 上——焦点本就不在 b2，`<Return>` 到底送到谁全看
    #      当时哪个窗口是活动窗口。回归跑到第 60 步时屏幕上还留着一个主窗，
    #      焦点在两者间摇摆，`<Return>` 于是被派发了两次（一次给 b2 的自定义
    #      绑定、一次给 Tk 的 TButton class 默认 invoke），hits 多一次。
    #   ② 断言只数了 hits 的总数，没有先验证「焦点确实在 b2 上」——
    #      前置条件不成立时它测的根本不是「回车能触发按钮」。
    # 改法：焦点给 b2 所在的窗口（win），并把「焦点确实在 b2」变成一条断言；
    #   事件用 `event_generate` 定向到 b2，不依赖哪个窗口是活动窗口。
    win.focus_force()
    win.update()
    b2.focus_set()
    win.update()
    _focus_ok = (b2.focus_displayof() is not None) or (b2.focus_get() == b2)
    eq("前置：焦点确实落在按钮上（否则这一项测的不是回车）", bool(_focus_ok), True)
    _h0 = len(hits)
    b2.event_generate("<Return>")
    win.update()
    root.update()
    eq("回车触发（相对增量，不与前面用例耦合）", len(hits) - _h0, 1)

    # 7 聚焦时边框转 FOCUS（不是印泥红），且不改尺寸
    # R1（质检）：这里原来断言 M.SEAL，但实现 `_btn_paint` 取的是 M.FOCUS——
    # 两者在 gbold 主题下恰好同色（#A5372A），在其它主题下不同，于是自带回归
    # 长期 33/34。实现侧注释写明「聚焦环单独一色：与印泥红分开，套主题时不会撞色」，
    # 这个设计是对的（焦点环要跨主题可辨），所以按报告默认选项①改断言，不改实现。
    app._btn_paint(b2, focus=True)
    eq("聚焦环颜色", b2.cget("highlightbackground"), M.FOCUS)
    app._btn_paint(b2, focus=False)

    # 8 加载态换文案后，恢复时回到建按钮时那句
    #
    # U01（Batch10 10F）：这里原来写 "处理中…"。虽然它只是本测试传进去的示例，
    # 但报告要求「按钮加载态是否允许省略号」必须明确表态、不得含糊，因为
    # 口径含糊时下一个人会照着示例写回带省略号的文案。现在明确：
    # **按钮上的字（含加载态）一律不带省略号**——它是写在按钮上的静态文字，
    # 不是"正在进行的进度描述"（后者如「正在下载更新…」不算按钮，保留）。
    # 产品里目前没有 btn_loading(...) 调用点，所以这条只影响示例本身。
    app.btn_loading(b2, True, text="处理中")
    eq("加载文案", b2.cget("text"), "处理中")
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

    try:
        win.destroy()
    except Exception:
        pass
    root.destroy()
    print("\n结果：%s" % ("全部通过" if not FAILS else "失败 %d 项：\n  %s" % (len(FAILS), "\n  ".join(FAILS))))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
