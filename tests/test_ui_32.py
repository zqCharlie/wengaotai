# -*- coding: utf-8 -*-
"""批次 32（v2.30）验收：空列表、设置三页、说明文字与样式统一。

① 列表空着时：不跟着滚轮动、右侧不出现「滚动条槽」、点列表任何地方都能选文件；
   一旦有文件，这层「点哪都添加」必须摘掉，否则点列表空白会误开选择窗；
② 设置窗里撤掉「关闭」按钮（标题栏 × 与 Esc 仍能关）；
③ 「外观」「动效」并成一页「主题」：四宫格 + 动效三选都在同一页；
④ 新增「关于」页，能读到名字与版本；
⑤ 左上「公文排版」与「GB/T 9704-2012」同一款字、同一颜色、同一粗细；
⑥ 说明文字收短：右栏/设置页里的整句说明不超过 46 字。

跑法：cd 回归 && python test_ui_32.py
"""
import os
import sys
import time
import tkinter as tk

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))

import main as M       # noqa: E402

OK, BAD = [], []


def ok(name, cond, detail=""):
    (OK if cond else BAD).append(name)
    print("  %s %s%s" % ("✓" if cond else "✗", name, ("：" + detail) if detail else ""))


def pump(root, ms=200):
    end = time.time() + ms / 1000.0
    while time.time() < end:
        try:
            root.update()
        except Exception:
            break
        time.sleep(0.01)


def texts(widget, deep=99):
    out = []
    try:
        for ch in widget.winfo_children():
            t = ""
            try:
                t = str(ch.cget("text"))
            except Exception:
                pass
            if t:
                out.append(t)
            if deep > 1:
                out.extend(texts(ch, deep - 1))
    except Exception:
        pass
    return out


def labels(widget, deep=99):
    """只收 Label 身上的字（Frame/Canvas 上的文字不算说明）"""
    out = []
    try:
        for ch in widget.winfo_children():
            if ch.winfo_class() == "Label":
                try:
                    t = str(ch.cget("text"))
                except Exception:
                    t = ""
                if t:
                    out.append(ch)
            if deep > 1:
                out.extend(labels(ch, deep - 1))
    except Exception:
        pass
    return out


def main():
    root = tk.Tk()
    app = M.App(root)
    root.update()
    pump(root, 200)

    print("\n[1] 空列表：不滚、无滚动条槽、点哪都能选文件")
    bar = app.list_bar
    # 底色跟列表面板同一色（具体值随主题走，比「是不是同一个色」而不是钉死色值）
    list_bg = str(app.canvas.cget("bg") or getattr(M, "PANEL", ""))
    ok("滚动条底色与列表一致（不会留一条槽）",
       str(bar.cget("bg")) == list_bg or str(bar.cget("bg")) == str(M.PANEL),
       "%s vs %s" % (bar.cget("bg"), list_bg))
    v0 = app.canvas.yview()
    ev = type("E", (), {"delta": -120, "num": 0})()
    ret = app._on_wheel(ev)
    pump(root, 60)
    ok("空列表不接滚轮", ret == "break" and app.canvas.yview() == v0,
       "ret=%s yview %s→%s" % (ret, v0, app.canvas.yview()))
    hits = {"n": 0}
    real_add = app.add_files

    def fake_add():
        hits["n"] += 1
    app.add_files = fake_add
    try:
        app.inner.event_generate("<Button-1>", x=6, y=6)
        pump(root, 80)
        ok("空列表点击=添加文件", hits["n"] == 1, "触发 %d 次" % hits["n"])

        # 有文件之后：同样的点击不能再弹选择窗
        app.files = [{"path": os.path.join(HERE, "样稿", "01-下行文.docx"),
                      "status": "待排", "color": M.FAINT}]
        app._refresh_rows()
        pump(root, 120)
        before = hits["n"]
        app.inner.event_generate("<Button-1>", x=6, y=6)
        pump(root, 80)
        ok("有文件后不再「点哪都添加」", hits["n"] == before,
           "%d → %d" % (before, hits["n"]))
        ok("有文件时列表恢复可滚", app._on_wheel(ev) is None)
        app.files = []
        app._refresh_rows()
        pump(root, 120)
    finally:
        app.add_files = real_add

    print("\n[2] 设置窗：撤掉关闭按钮")
    win = app.open_settings()
    pump(root, 300)
    ok("设置窗打开了", win is not None and win.winfo_exists())
    head = win.winfo_children()[0]
    ok("标题行里没有「关闭」", "关闭" not in texts(head), "；".join(texts(head)))
    ok("Esc 仍能关", win.bind("<Escape>") != "")

    print("\n[3] 外观与动效并成「主题」一页")
    nav = getattr(app, "settings_nav", {})
    ok("左菜单是 主题/输出/诊断/关于", sorted(nav) == ["about", "diag", "output", "theme"], "、".join(sorted(nav)))
    names = [nav[k][2].cget("text") for k in ("theme", "output", "diag", "about")]
    ok("菜单名对得上（主题/导出/诊断/关于）",
       names == ["主题", "导出", "诊断", "关于"], "、".join(names))
    ok("没有单独的动效页", "motion" not in getattr(app, "settings_views", {}))
    ok("主题页有主题卡（≥4 套）", len(getattr(app, "theme_cards", {})) >= 4,
       str(len(getattr(app, "theme_cards", {}))))
    ok("主题页有动效三选", list(getattr(app, "motion_cells", {})) == ["auto", "on", "off"])
    theme_page = app.settings_views["theme"]
    ok("动效控件就在主题页里", str(app.motion_frame).startswith(str(theme_page)),
       str(app.motion_frame))

    print("\n[4] 新增「关于」页")
    app._settings_goto("about")
    pump(root, 150)
    about = app.settings_views["about"]
    ts = texts(about)
    ok("关于页能显示", about.winfo_ismapped())
    ok("写了软件名", any("文稿台" in t for t in ts), "；".join(ts[:3]))
    ok("写了版本号", any(M.VERSION in t for t in ts), "；".join(ts[:3]))
    ok("写了用途", any("GB/T 9704" in t for t in ts), "；".join(ts[:5]))
    app._settings_goto("theme")
    pump(root, 120)
    app.close_settings()
    pump(root, 150)

    print("\n[5] 头部两个标签同字同色")
    tag = None
    for ch in app.head.winfo_children():
        if any("公文排版" in t for t in texts(ch)):
            tag = ch
    ok("找到副标题块", tag is not None)
    if tag is not None:
        got = []
        for ch in tag.winfo_children():
            got.append((str(ch.cget("font")), str(ch.cget("fg"))))
        ok("两款字型一致", len(set(g[0] for g in got)) == 1, "；".join(g[0] for g in got))
        ok("两处颜色一致", len(set(g[1] for g in got)) == 1, "；".join(g[1] for g in got))

    print("\n[6] 说明文字收短（不留大段解释）")
    long_ones = []
    for holder in (app.tab_format.inner, app.tab_header.inner,
                   app.settings_views["theme"], app.settings_views["output"]):
        for lb in labels(holder):
            t = str(lb.cget("text")).replace("\n", "")
            if len(t) > 46:
                long_ones.append(t)
    ok("没有超过 46 字的说明", not long_ones, "；".join(t[:24] for t in long_ones[:3]))

    root.destroy()
    print("\n[结果] 通过 %d 项，失败 %d 项" % (len(OK), len(BAD)))
    if BAD:
        for b in BAD:
            print("  ✗", b)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
