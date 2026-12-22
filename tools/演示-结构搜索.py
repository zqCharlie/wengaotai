# -*- coding: utf-8 -*-
"""给截图用：结构页搜索框填个词，看筛选后的样子。

跑法：pwsh -File 工具\截图.ps1 -Name "批次15-结构搜索" -Launch 工具\演示-结构搜索.py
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
    p = os.path.join(ROOT, "tests", "样稿", "07-无结构纯文本.docx")
    if os.path.exists(p):
        app.add_paths([p])
        app.select_file(0)
    app._left_tab("struct")
    app.search_var.set(os.environ.get("GW_SEARCH", "单位"))
    root.after(120000, root.destroy)
    root.mainloop()


if __name__ == "__main__":
    main()
