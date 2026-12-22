# -*- coding: utf-8 -*-
"""给截图用的启动器：直接打开「格式校验」窗，露出几何那几条（纸面/版心/行距/页码）。

只为人眼看界面服务，不进产品：`工具\截图.ps1 -Launch 工具\演示-校验.py`
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))

import tkinter as tk          # noqa: E402
from wengao.check import gw_check as C          # noqa: E402
from wengao.doc import gw_engine as E         # noqa: E402
import main as M              # noqa: E402


def main():
    docx = os.environ.get("GW_DOC") or os.path.join(ROOT, "samples", "示例-上行文.docx")
    root = tk.Tk()
    app = M.App(root)
    if os.environ.get("GW_FORMAT"):
        # 先用界面当前规则排一遍再校验，否则「原稿 vs 当前预设」的行距字号必然对不上
        import tempfile
        out = os.path.join(tempfile.gettempdir(), "gw_demo_fmt")
        os.makedirs(out, exist_ok=True)
        dst = os.path.join(out, os.path.basename(docx))
        E.format_docx(docx, dst, app.collect_cfg(), fonts=E.installed_fonts(),
                      log=lambda *a: None)
        docx = dst
    rep = C.check_docx(docx, cfg=app.collect_cfg(), preset_key=app.preset_key,
                       pdf=C.sibling_pdf(docx))
    dlg = M.CheckDialog(app, rep, docx)
    dlg.geometry("+%d+%d" % (root.winfo_rootx() + 120, root.winfo_rooty() + 40))
    if os.environ.get("GW_ALL"):
        dlg._set_filter(False)                  # 全部条目（几何里的「通过」也看得见）
    frac = float(os.environ.get("GW_SCROLL") or 1.0)
    dlg.after(700, lambda: dlg.scroll.canvas.yview_moveto(frac))
    root.after(120000, root.destroy)
    root.mainloop()


if __name__ == "__main__":
    main()
