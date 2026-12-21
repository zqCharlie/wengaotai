# -*- coding: utf-8 -*-
"""给截图用的启动器：红头页末尾那一节「版记」开着并填好抄送与印发。

v2.28 起版记并进红头页，所以切的是 header，再滚到底。
只为人眼看界面服务，不进产品：`工具\截图.ps1 -Launch 工具\演示-版记.py`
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
    app.tail_on.set(True)
    app.tail_cc.set("市发展改革委，市教育局，市财政局。")
    app.tail_org.set("深圳市×××人民政府办公室")
    app.tail_date.set("2026年12月15日")
    app.switch_tab("header")
    for p in ("回归/样稿/01-下行文.docx", "回归/样稿/02-上行文.docx"):
        full = os.path.join(ROOT, p)
        if os.path.exists(full):
            app.add_paths([full])
    root.after(900, lambda: app.tab_header.canvas.yview_moveto(1.0))
    root.after(120000, root.destroy)
    root.mainloop()


if __name__ == "__main__":
    main()
