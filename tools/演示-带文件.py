# -*- coding: utf-8 -*-
"""给截图用的启动器：打开界面并塞进几份样稿，好让文件卡片露出来。

只为人眼看界面服务，不进产品：`工具\截图.ps1 -Launch 工具\演示-带文件.py`
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))

import tkinter as tk          # noqa: E402
import main as M              # noqa: E402

SAMPLES = [
    "samples/示例-附注与附件.docx",
    "tests/样稿/01-下行文.docx",
    "tests/样稿/02-上行文.docx",
    "tests/样稿/04-超长标题.docx",
]


def main():
    root = tk.Tk()
    app = M.App(root)
    paths = [os.path.join(ROOT, p) for p in SAMPLES]
    paths = [p for p in paths if os.path.exists(p)]
    app.add_paths(paths)
    if app.files:
        app.select_file(0)
    root.after(120000, root.destroy)
    root.mainloop()


if __name__ == "__main__":
    main()
