# -*- coding: utf-8 -*-
"""给截图用的启动器：装订线开着、版记也开着，滚到版式页底部看「部件」那一节。

只为人眼看界面服务，不进产品：`工具\截图.ps1 -Launch 工具\演示-部件.py`
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))

import tkinter as tk          # noqa: E402
import main as M              # noqa: E402


def main():
    root = tk.Tk()
    app = M.App(root)
    app.gutter_on.set(True)
    app.gutter_dist.set("10")
    app.gutter_w.set("6")
    app.tail_on.set(True)
    app.tail_org.set("深圳市×××人民政府办公室")
    app.tail_date.set("2026年12月15日")
    app.switch_tab("format")          # v2.28：部件并进版式，滚到底就是它
    for p in ("回归/样稿/01-下行文.docx", "回归/样稿/12-方括号文号.docx"):
        full = os.path.join(ROOT, p)
        if os.path.exists(full):
            app.add_paths([full])
    root.after(900, lambda: app.tab_format.canvas.yview_moveto(1.0))
    root.after(120000, root.destroy)
    root.mainloop()


if __name__ == "__main__":
    main()
