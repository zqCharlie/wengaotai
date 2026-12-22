# -*- coding: utf-8 -*-
"""给截图用：把样稿另存成 .doc，加进来切到结构页，证明 .doc 也能列结构。

跑法：pwsh -File 工具\截图.ps1 -Name "批次15-结构页doc" -Launch 工具\演示-结构doc.py
"""
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))

import tkinter as tk          # noqa: E402
import main as M              # noqa: E402


def make_doc():
    src = os.path.join(ROOT, "tests", "样稿", "01-下行文.docx")
    dst = os.path.join(tempfile.mkdtemp(prefix="gwdemo_"), "某单位关于格式自查的通知.doc")
    import win32com.client as W
    word = W.DispatchEx("Word.Application")
    word.Visible = False
    word.DisplayAlerts = 0
    try:
        d = word.Documents.Open(src, ReadOnly=True, AddToRecentFiles=False)
        try:
            d.SaveAs2(dst, FileFormat=0)
        finally:
            d.Close(False)
    finally:
        try:
            word.Quit()
        except Exception:
            pass
    return dst


def main():
    root = tk.Tk()
    app = M.App(root)
    p = make_doc()
    app.add_paths([p])
    app.select_file(0)
    app._left_tab("struct")
    root.after(120000, root.destroy)
    root.mainloop()


if __name__ == "__main__":
    main()
