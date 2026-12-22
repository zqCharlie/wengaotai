# -*- coding: utf-8 -*-
"""给截图用：打开界面、载入会议纪要样稿、切到「结构」页，看名单/分送被认成什么。

跑法：pwsh -File 工具\截图.ps1 -Name "批次22-纪要结构" -Launch 工具\演示-纪要.py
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
    p = os.environ.get("GW_DOC") or os.path.join(ROOT, "tests", "样稿", "15-纪要.docx")
    if os.path.exists(p):
        app.add_paths([p])
        app.select_file(0)
    app._left_tab("struct")
    root.after(120000, root.destroy)
    root.mainloop()


if __name__ == "__main__":
    main()
