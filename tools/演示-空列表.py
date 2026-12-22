# -*- coding: utf-8 -*-
"""给截图用的启动器：列表空着、右侧版式页，好看空列表页的「最近」入口。

只为人眼看界面服务，不进产品：`工具\截图.ps1 -Launch 工具\演示-空列表.py`
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))

import tkinter as tk          # noqa: E402
import main as M              # noqa: E402

RECENT = [
    "回归/样稿/01-下行文.docx",
    "回归/样稿/11-带附注与附件正文.docx",
    "回归/样稿",
]


def main():
    root = tk.Tk()
    app = M.App(root)
    app.files.clear()
    app.recent = [os.path.join(ROOT, p) for p in RECENT
                  if os.path.exists(os.path.join(ROOT, p))]
    app._refresh_rows()
    root.after(120000, root.destroy)
    root.mainloop()


if __name__ == "__main__":
    main()
