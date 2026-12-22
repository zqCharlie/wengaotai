# -*- coding: utf-8 -*-
"""只为截图：起主界面后切到指定外观（GW_THEME，默认 dark），不写用户设置。

用法：GW_THEME=dark pythonw 工具\演示-深色.py
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))

import tkinter as tk      # noqa: E402
import main as M          # noqa: E402


def main():
    key = os.environ.get("GW_THEME") or "dark"
    root = tk.Tk()
    app = M.App(root)
    tab = os.environ.get("GW_TAB") or ""

    def go():
        try:
            saved = app.save_settings
            app.save_settings = lambda *a, **k: None      # 只看不存，别动用户的设置文件
            app.pick_theme(key)
            app.save_settings = saved
            if tab in ("format", "header"):
                app.switch_tab(tab)
        except Exception:
            pass

    root.after(600, go)
    root.after(120000, root.destroy)
    root.mainloop()


if __name__ == "__main__":
    main()
