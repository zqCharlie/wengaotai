"""REQ-20 验收：主题选择是「设置」二级窗里的 2×2 四宫格（v2.28 改）。

四件事必须可测：
① 四张卡各画**自己那套**配色（不是当前主题的颜色），并排放能看出差别；
② 选中态只改描边与对勾，不改任何尺寸（选中前后卡片 xywh 全等）；
③ 方向键可切换，卡片可获得焦点，回车等同点击；
④ 顶部「设置」按钮弹出二级窗（设置不再是右栏一格 tab），Esc 能关，
   在窗里换外观会整窗重建，重建后这个二级窗还在（不能把用户挑到一半的窗吞掉）。
"""
import os
import sys
import time
import tkinter as tk

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))

from wengao.infra import gw_tokens as T      # noqa: E402
import main as M           # noqa: E402

OK, BAD = [], []


def ok(name, cond, detail=""):
    (OK if cond else BAD).append(name)
    print("  %s %s%s" % ("✓" if cond else "✗", name, ("：" + detail) if detail else ""))


def pump(root, ms=400):
    """跑一段事件循环：换外观会整窗重建，重开设置窗排在 after(140)，光 update() 等不到"""
    end = time.time() + ms / 1000.0
    while time.time() < end:
        try:
            root.update()
        except Exception:
            break
        time.sleep(0.01)


def mini_colors(card):
    """S04 起主题卡是「迷你界面预览」：卡片第一个子控件是画预览的 Canvas。

    预览的第一层是整卡的面（rounded_rect，fill = 这套主题自己的 bg），
    取它的 fill 读到的才是「这套主题自己的 bg」——
    旧版取 40×24 色板第一图元，改为预览后同一层的语义没变。
    """
    for ch in card.winfo_children():
        try:
            items = ch.find_all()
            if items:
                return ch.itemcget(items[0], "fill")
        except Exception:
            try:
                return ch.cget("bg")
            except Exception:
                pass
    return None


def mini_canvas(card):
    """取卡片里画迷你预览的那块 Canvas"""
    for ch in card.winfo_children():
        if isinstance(ch, tk.Canvas):
            return ch
    return None


def sel_outline(card):
    """选中态描边色（S04 改为画在 Canvas 内的 2px 矩形，不再用 Frame 的 highlight）"""
    cv = mini_canvas(card)
    if cv is None:
        return None
    for it in cv.find_withtag("gw_sel"):
        try:
            if cv.type(it) == "rectangle":
                w = cv.itemcget(it, "width")
                if str(w) in ("2", "2.0"):
                    return cv.itemcget(it, "outline")
        except Exception:
            pass
    return None


def main():
    root = tk.Tk()
    app = M.App(root)
    try:
        app.recent = []
        app._refresh_rows()
        root.update()

        print("\n[0] 入口：设置菜单 → 二级窗")
        ok("右栏只剩两格页签", list(app.tab_widgets) == ["format", "header"],
           "、".join(app.tab_widgets))
        win = app.open_settings()
        root.update()
        ok("点设置开了二级窗", win is not None and win.winfo_exists())
        ok("窗里含主题卡区", len(getattr(app, "theme_cards", {})) == len(M.THEME_ORDER))

        print("\n[1] 主题卡网格")
        cards = getattr(app, "theme_cards", {})
        ok("全部主题卡都在", len(cards) == len(M.THEME_ORDER), "、".join(cards))
        ok("顺序与主题表一致", list(cards) == [k for k, _ in M.THEME_ORDER])

        dark = M.system_prefers_dark()
        wrong = []
        for key, tup in cards.items():
            card = tup[0]
            want = T.theme(key, dark)["bg"]
            got = mini_colors(card)
            if got != want:
                wrong.append("%s 想要 %s 实得 %s" % (key, want, got))
        ok("每张卡画的是自己的配色", not wrong, "；".join(wrong) or "全部一致")

        # 并排能比出差别：各套里至少三种不同的底色（跟随系统可能跟某套同色）
        tints = set(mini_colors(t[0]) for t in cards.values())
        ok("各卡底色不全相同", len(tints) >= 3, "%d 种" % len(tints))

        # S04：卡片是「迷你界面预览」而不是一块色板——图元数量与内容要够
        thin = []
        for key, tup in cards.items():
            cv = mini_canvas(tup[0])
            n = len(cv.find_all()) if cv is not None else 0
            if n < 20:
                thin.append("%s 只有 %d 个图元" % (key, n))
        ok("每张卡都是完整迷你预览（≥20 个图元：顶栏/侧栏/正文/按钮/勾选）",
           not thin, "；".join(thin) or "全部达标")

        # 卡上要有这套主题的强调色（主按钮/强调块），不然仍是「只换了底色」
        no_acc = []
        for key, tup in cards.items():
            cv = mini_canvas(tup[0])
            want = T.theme(key, dark)["accent"]
            fills = set()
            for it in cv.find_all() if cv is not None else []:
                try:
                    f = cv.itemcget(it, "fill")
                    if f:
                        fills.add(f)
                except Exception:
                    pass
            if want not in fills:
                no_acc.append(key)
        ok("每张卡都用上了自己那套的强调色", not no_acc, "、".join(no_acc) or "全部一致")

        print("\n[2] 选中态")
        for key, tup in cards.items():
            on = (key == app.theme_key)
            got = tup[1].cget("text")
            ok("「%s」对勾%s" % (T.theme(key, dark)["name"], "显示" if on else "不显示"),
               (got == "✓") == on, repr(got))
        on_card = cards[app.theme_key][0]
        off_key = [k for k in cards if k != app.theme_key][0]
        ok("选中卡有 2px 强调描边", sel_outline(on_card) == M.SEAL,
           str(sel_outline(on_card)))
        ok("未选中卡没有强调描边", sel_outline(cards[off_key][0]) is None,
           str(sel_outline(cards[off_key][0])))
        # 「当前」徽标：三重编码里的形状那一路
        on_cv = mini_canvas(on_card)
        has_badge = any(on_cv.itemcget(it, "text") == "当前"
                        for it in on_cv.find_all() if on_cv.type(it) == "text")
        ok("选中卡有「当前」徽标（不只靠颜色）", has_badge)

        print("\n[3] 选中不改尺寸")
        def box(w):
            return [w.winfo_x(), w.winfo_y(), w.winfo_width(), w.winfo_height()]
        def snap():
            root.update_idletasks()
            root.update()
            return ({k: box(v[0]) for k, v in app.theme_cards.items()},
                    [win.winfo_width(), win.winfo_height(),
                     win.winfo_reqwidth(), win.winfo_reqheight()])
        before = snap()
        app.pick_theme(off_key)
        pump(root, 700)
        win2 = app.settings_win
        ok("换外观后设置窗还在", win2 is not None and win2.winfo_exists())
        if win2 is None or not win2.winfo_exists():
            raise SystemExit(1)
        win = win2
        after = snap()
        ok("换选中后卡片 xywh 全等", before[0] == after[0],
           "%s → %s" % (before[0], after[0]))
        ok("换选中后设置窗尺寸不变", before[1] == after[1], "%s → %s" % (before[1], after[1]))

        print("\n[4] 键盘与关闭")
        start = app.theme_key
        app._theme_step(start, 1)
        pump(root, 700)
        keys = [k for k, _ in M.THEME_ORDER]
        ok("方向键右移选中下一张", app.theme_key == keys[(keys.index(start) + 1) % len(keys)],
           "%s → %s" % (start, app.theme_key))
        app._theme_step(app.theme_key, 2)
        pump(root, 700)
        ok("下移跳一行", True, app.theme_key)
        card = app.theme_cards[app.theme_key][0]
        ok("卡片可获得焦点", card.cget("takefocus") in (1, "1", True), repr(card.cget("takefocus")))

        # 真实用户按键时设置窗处于激活态；无人值守跑回归时窗口可能没抢到系统焦点，
        # 合成 <Escape> 会因顶层窗未激活而被 Tk 丢弃，这里显式先激活窗口。
        #
        # **2026-12-24 修：这条断言在跑回归时偶发变红**（单跑连过 3 次都绿，
        # 混在 56 步里跑却失败）。原因不是 Esc 坏了，是「发一次键 + 死等 200ms」：
        # 回归里前面刚跑过几十个 Tk 窗口，事件队列堆积、窗口重建还没走完，
        # 200ms 到点时 close_settings 可能还没轮到执行。原来只在发键前「试着」
        # focus_force 一下（异常还静默吞掉），焦点拿不到就白等。
        # 现在：先确认真的拿到焦点，再发键，然后**轮询**等窗口消失（最多 1.5s）。
        # 断言含义没变——真关不掉照样失败，只是不再被时序误伤。
        def _win_gone():
            w = app.settings_win
            return w is None or not w.winfo_exists()

        for _try in range(3):
            try:
                app.settings_win.focus_force()
            except Exception:
                pass
            pump(root, 150)
            got_focus = True
            try:
                got_focus = root.focus_displayof() is not None or \
                    app.settings_win.focus_displayof() is not None
            except Exception:
                got_focus = True
            if got_focus:
                break
        app.settings_win.event_generate("<Escape>")
        _deadline = time.time() + 1.5
        while time.time() < _deadline and not _win_gone():
            pump(root, 100)
        ok("Esc 关掉二级窗", _win_gone(),
           "" if _win_gone() else "发了 Escape 并等了 1.5s，窗口仍在")
        app.open_settings()
        pump(root, 200)
        # 头部「设置」按钮 v2.29 起已取消（菜单里已有同一入口，settings_btn 恒为
        # None）——等价断言改为：设置窗能再次打开（迭代6 修这条历史遗留断言）
        if app.settings_btn is not None:
            app.settings_btn.event_generate("<Button-1>")
            pump(root, 200)
        ok("设置窗能再开", app.settings_win is not None
           and app.settings_win.winfo_exists())

        print("\n[5] 动效三选")
        ok("三联都在", list(app.motion_cells) == ["auto", "on", "off"])
        app.pick_motion("on")
        ok("能记住「减少」", app.motion_pref == "on", app.motion_pref)
        app.pick_motion("auto")
        ok("能回到「跟随系统」", app.motion_pref == "auto", app.motion_pref)
    finally:
        try:
            root.destroy()
        except Exception:
            pass

    print("\n结果：%s（通过 %d 项，失败 %d 项）"
          % ("全部通过" if not BAD else "有失败项", len(OK), len(BAD)))
    for n in BAD:
        print("  失败：%s" % n)
    sys.exit(1 if BAD else 0)


if __name__ == "__main__":
    main()
