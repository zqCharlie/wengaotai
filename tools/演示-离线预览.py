# -*- coding: utf-8 -*-
"""给截图用的启动器：切到「离线自绘」，把 示例-下行文 的整页预览画出来。

只为人眼看界面服务，不进产品：
`工具\截图.ps1 -Name "批次23-离线预览" -Launch 工具\演示-离线预览.py -Wait 9`
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))

import tkinter as tk          # noqa: E402
import main as M              # noqa: E402

SAMPLE = os.path.join(ROOT, "samples", "示例-下行文.docx")


def main():
    root = tk.Tk()
    app = M.App(root)
    # 预览用 = 离线自绘（不借 Office）
    for label, key in app.preview_choices:
        if key == "paint":
            app.preview_box.set(label)
            break
    app.set_preview_engine("paint")
    app.add_paths([SAMPLE])
    if app.files:
        app.select_file(0)

    tab = os.environ.get("GW_TAB")
    if tab:
        try:
            app.switch_tab(tab)          # format / header / tail / parts / out
        except Exception:
            pass

    def 翻到第二页():
        try:
            app.pv.page = 2
            app.pv._render()
        except Exception:
            pass

    root.after(3000, 翻到第二页) if os.environ.get("GW_PAGE2") == "1" else None
    root.after(120000, root.destroy)
    root.mainloop()


if __name__ == "__main__":
    main()
