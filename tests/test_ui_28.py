# -*- coding: utf-8 -*-
"""批次 30（v2.28）界面收口验收：六条改造各自一条可测的口径。

① 「打开输出文件夹」「重新开始」从独立按钮收进「更多」菜单（迭代18 起
   `app.open_out` / `app.redo` 为兼容占位 None，动作走 more_menu 命令）；
② 「设置」从右栏 tab 提到顶部按钮，点开是二级窗，主题卡与动效都在窗里；
③ 「部件」并进版式页，且长说明压成一行；
④ 「版记」并进红头页；
⑤ 预览默认「自动（WPS 优先）」，且老设置里的默认 paint 会被当没设过；
⑥ 左栏列表与右栏页内容都挂了自绘滚动条，且接上了 yscrollcommand。

跑法：cd 回归 && python test_ui_28.py
"""
import json
import os
import sys
import tempfile
import time
import tkinter as tk

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))

import main as M       # noqa: E402
from wengao.doc import gw_docx as DX   # noqa: E402
from wengao.infra import gw_paths as P   # noqa: E402

OK, BAD = [], []


def settings_path():
    """设置文件路径（迭代18：由 gw_paths 惰性提供，不再是 M.SETTINGS_FILE）"""
    return P.settings_file()


def ok(name, cond, detail=""):
    (OK if cond else BAD).append(name)
    print("  %s %s%s" % ("✓" if cond else "✗", name, ("：" + detail) if detail else ""))


def pump(root, ms=300):
    end = time.time() + ms / 1000.0
    while time.time() < end:
        try:
            root.update()
        except Exception:
            break
        time.sleep(0.01)


def in_page(app, key, widget):
    """控件是不是挂在某一页的滚动区里（v2.28 合并页签后靠这条认位置）"""
    sc = app.tab_scrolls.get(key)
    page = getattr(sc, "inner", None)
    if page is None:
        page = getattr(getattr(app, "tab_" + key, None), "inner", None)
    if page is None:
        return False
    w = widget
    while w is not None:
        if w is page:
            return True
        w = getattr(w, "master", None)
    return False


def texts(widget):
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
            out.extend(texts(ch))
    except Exception:
        pass
    return out


def main():
    backup = None
    _sf = settings_path()
    if os.path.exists(_sf):
        backup = open(_sf, "rb").read()
    try:
        root = tk.Tk()
        app = M.App(root)
        root.update()

        print("\n[1] 「打开输出文件夹」「重新开始」收进更多菜单")
        ok("open_out/redo 兼容占位为 None（入口已进更多菜单）",
           app.open_out is None and app.redo is None)
        labels = []
        try:
            mm = app.more_menu
            last = mm.index("end")
            if last is not None:
                for i in range(last + 1):
                    try:
                        if mm.type(i) == "separator":
                            continue
                        labels.append(str(mm.entrycget(i, "label")))
                    except Exception:
                        continue
        except Exception:
            pass
        ok("更多菜单有打开输出文件夹", "打开输出文件夹" in labels, "；".join(labels))
        ok("更多菜单有重新开始", "重新开始" in labels, "；".join(labels))
        ok("更多菜单有清空列表", "清空列表" in labels, "；".join(labels))
        ok("_open_out / reset_all 仍在", callable(getattr(app, "_open_out", None))
           and callable(getattr(app, "reset_all", None)))
        app.reset_all()
        root.update()

        print("\n[2] 设置提到顶部菜单、二级窗")
        ok("右栏只剩两格", list(app.tab_widgets) == ["format", "header"],
           "、".join(app.tab_widgets))
        ok("没有 set 页", "set" not in app.tab_scrolls)
        ok("头部不再挂设置按钮（菜单组「设置」是唯一入口）",
           app.settings_btn is None)
        win = app.open_settings()
        pump(root, 400)
        ok("二级窗打开了", win is not None and win.winfo_exists())
        ok("窗里有主题卡", len(getattr(app, "theme_cards", {})) >= 4,
           str(len(getattr(app, "theme_cards", {}))))
        ok("窗里有动效三选", list(getattr(app, "motion_cells", {})) == ["auto", "on", "off"])
        ok("设置按钮没有再跳页签", app.tab in ("format", "header"), app.tab)
        app.close_settings()
        pump(root, 200)
        ok("能关掉", app.settings_win is None)

        print("\n[3] 部件并进版式、说明压成一行")
        ok("装订线在版式页", in_page(app, "format", app.gutter_switch))
        ok("六角括号在版式页", in_page(app, "format", app.bracket_switch))
        ok("原来的部件状态行已撤", not hasattr(app, "parts_note"))
        notes = [t for t in texts(app.tab_format.inner) if "页眉" in t or "方括号" in t]
        ok("说明改成短句", notes and all(len(t) <= 40 for t in notes),
           "；".join(notes) or "没找到")

        print("\n[4] 版记并进红头")
        ok("版记开关在红头页", in_page(app, "header", app.tail_switch))
        ok("贴版心开关在红头页", in_page(app, "header", app.tail_pin_switch))
        ok("版记预览在红头页", in_page(app, "header", app.tail_preview))
        ok("版记一节有标题", "版记" in texts(app.tab_header.inner))

        print("\n[5] 预览默认自动（WPS 优先）")
        labels = dict((k, n) for n, k in app.preview_choices)
        ok("下拉里写的是 WPS 优先", labels.get("auto") == "自动（WPS 优先）",
           labels.get("auto"))
        has_w, has_p = DX.word_available(), DX.wps_available()
        got = DX.office_engine("auto")
        want = "wps" if has_p else ("word" if has_w else "")
        ok("自动先挑 WPS", got == want, "%s（Word %s / WPS %s）" % (got, has_w, has_p))
        # 老设置：只写了默认值 paint、没有手动标记 → 按新默认 auto
        old_sf = M._settings_file
        tmpd = tempfile.mkdtemp(prefix="gw28_")
        tmp = os.path.join(tmpd, "settings.json")
        try:
            # O20 第 5 条之后，读取入口走「启动时读一次」的快照，
            # 所以这里换文件、改路径之后必须显式让快照失效，否则读到的
            # 是 App 启动那一刻的旧内容——那测的就不是「这个函数怎么读文件」了。
            def _reload():
                app._settings_snapshot = None

            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"preview_engine": "paint"}, f)
            M._settings_file = lambda: tmp
            _reload()
            ok("旧默认 paint 当没设过", app._peek_engine() == "auto", app._peek_engine())
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"preview_engine": "paint", "preview_engine_user": True}, f)
            _reload()
            ok("手动选过 paint 仍保留", app._peek_engine() == "paint", app._peek_engine())
            M._settings_file = lambda: os.path.join(tmpd, "没有这个文件.json")
            _reload()
            ok("头一次跑（无设置文件）也是自动", app._peek_engine() == "auto",
               app._peek_engine())
        finally:
            M._settings_file = old_sf
            app._settings_snapshot = None

        print("\n[6] 滚动条")
        ok("左栏有滚动条", isinstance(app.list_bar, M.UI.ThinBar))
        ok("右栏页有滚动条", isinstance(app.tab_format.bar, M.UI.ThinBar))
        ok("左栏滚动条接了画布",
           str(app.canvas.cget("yscrollcommand")).endswith("set"),
           str(app.canvas.cget("yscrollcommand")))
        ok("右栏滚动条接了画布",
           str(app.tab_format.canvas.cget("yscrollcommand")).endswith("set"),
           str(app.tab_format.canvas.cget("yscrollcommand")))
        # 右栏内容是否本来就高于可视区取决于窗口尺寸（迭代18 后说明压成一行，
        # 窗口够高时色块可以是全长）；真正可测的是「塞高内容后色块变短」
        app.switch_tab("format")
        pump(root, 300)
        bar = app.tab_format.bar
        tall = tk.Frame(app.tab_format.inner, bg=M.PANEL, height=app.px(900))
        tall.pack(fill="x")
        pump(root, 300)
        ok("塞高内容后色块短于全长", bar._last - bar._first < 0.99,
           "%.2f~%.2f" % (bar._first, bar._last))
        tall.destroy()
        pump(root, 200)
    finally:
        if backup is not None:
            with open(settings_path(), "wb") as f:
                f.write(backup)

    print("\n结果：%s（通过 %d 项，失败 %d 项）"
          % ("全部通过" if not BAD else "有失败项", len(OK), len(BAD)))
    for n in BAD:
        print("  失败：%s" % n)
    return 0 if not BAD else 1


if __name__ == "__main__":
    sys.exit(main())
