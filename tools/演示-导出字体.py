# -*- coding: utf-8 -*-
"""给截图用的启动器：真跑一遍「同时导出 PDF」，把日志里的字体检查结论拍下来。

只为人眼看界面服务，不进产品：
`工具\截图.ps1 -Name "批次24-字体检查" -Launch 工具\演示-导出字体.py -Wait 26`
"""
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))

import tkinter as tk          # noqa: E402
import main as M              # noqa: E402

SAMPLE = os.path.join(ROOT, "samples", "示例-下行文.docx")


def main():
    root = tk.Tk()
    app = M.App(root)
    app.to_pdf.set(True)                     # 同时导出 PDF，才会跑字体回读
    app.use_custom_dir.set(True)             # 输出丢临时目录，别脏了示例目录
    out = tempfile.mkdtemp(prefix="gwshot_")
    app.out_dir = out
    try:
        app.dir_label.configure(text=out)
    except Exception:
        pass
    app.add_paths([SAMPLE])
    if app.files:
        app.select_file(0)
    root.after(1200, app.start)

    def 滚到字体检查(_=None):
        """日志抽屉默认只露最后几行，把「字体检查」那行滚进视野"""
        try:
            app._toggle_log()
            idx = app.log.search("字体检查", "1.0", "end")
            if idx:
                app.log.see("%s-3lines" % idx)
        except Exception:
            pass

    root.after(15000, 滚到字体检查)
    root.after(120000, root.destroy)
    root.mainloop()


if __name__ == "__main__":
    main()
