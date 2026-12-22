"""截图用：启动主界面并打开「设置」二级窗（外观四宫格 + 动效）。

v2.28 起设置不再是右栏 tab，而是顶部「设置」按钮弹出的二级窗；
GW_TAB 仍可指定主界面停在哪个 tab（format / header / out），GW_THEME 指定初始主题键。
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

import main as M  # noqa: E402


def main():
    root = M.tk.Tk()
    app = M.App(root)
    tab = os.environ.get("GW_TAB", "format")
    key = os.environ.get("GW_THEME", "")

    def go():
        try:
            if key and key != app.theme_key:
                app.settings_focus = key
                app.pick_theme(key)
            if tab in ("format", "header", "out"):
                app.switch_tab(tab)
            win = app.open_settings()
            if win is not None:
                win.lift()
                card = app.theme_cards.get(app.theme_key, (None,))[0]
                if card is not None:
                    card.focus_set()
        except Exception:
            pass

    root.after(700, go)
    root.mainloop()


if __name__ == "__main__":
    main()
