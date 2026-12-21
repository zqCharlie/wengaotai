# -*- coding: utf-8 -*-
"""量一下版式页内容比可视区高多少（只读，不改界面）"""
import os
import sys
import tkinter as tk

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))

import main as M   # noqa: E402

root = tk.Tk()
app = M.App(root)
app.tail_on.set(True)
root.update()
inner = app.tab_format.inner
print("inner reqh", inner.winfo_reqheight())
print("scroll  h  ", app.tab_format.winfo_height())
for w in inner.winfo_children():
    print("  ", w.__class__.__name__, w.winfo_reqheight(), w.winfo_reqwidth())
root.destroy()
