# -*- coding: utf-8 -*-
"""给截图用的通用启动器：停在指定页签，可选打开设置二级窗并停在指定页。

GW_TAB=format / header，GW_SETTINGS=1 时打开设置窗，
GW_SETTINGS_PAGE=theme / output / motion 指定设置窗停在哪一页，
GW_THEME 可临时指定外观键（只影响读设置时的默认值）。
只为人眼看界面服务，不进产品。
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))

import tkinter as tk      # noqa: E402
import main as M          # noqa: E402


def main():
    root = tk.Tk()
    app = M.App(root)
    tab = os.environ.get("GW_TAB", "format")
    want_set = os.environ.get("GW_SETTINGS") == "1"
    page = os.environ.get("GW_SETTINGS_PAGE", "theme")
    want_font = os.environ.get("GW_FONT") == "1"

    def go():
        try:
            if tab in ("format", "header"):
                app.switch_tab(tab)
            if want_set:
                app.settings_page = page
                win = app.open_settings()
                if win is not None:
                    win.lift()
            if want_font:
                app.open_font_panel()
        except Exception:
            pass

    root.after(600, go)
    root.after(120000, root.destroy)
    root.mainloop()


if __name__ == "__main__":
    main()
