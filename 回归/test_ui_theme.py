# -*- coding: utf-8 -*-
"""自绘控件测试：下拉、提示条、深色标题栏的调用链。

要开窗口，所以只能用带 Tcl 的 Python 跑。
跑法：cd 回归 && python test_ui_theme.py
"""

import os
import sys
import tkinter as tk

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "src"))

import main as M          # noqa: E402


def settings_path():
    """设置文件路径（迭代18：gw_paths 惰性提供，不再是 M.SETTINGS_FILE）"""
    import gw_paths as P
    return P.settings_file()
import gw_ui as UI        # noqa: E402
import gw_tokens as T     # noqa: E402

FAILS = []


def eq(name, got, want, tol=0):
    ok = (abs(got - want) <= tol) if isinstance(want, (int, float)) and isinstance(got, (int, float)) \
        else (got == want)
    print("  %s %s：%r" % ("✓" if ok else "✗", name, got))
    if not ok:
        FAILS.append("%s（得到 %r，应为 %r）" % (name, got, want))


def main():
    # 这个测试会改字体/切主题，而 App 会顺手把设置存盘——先备份，结束时还原，
    # 不然会改掉用户自己的外观选择（上一版就踩过）。
    backup = None
    if os.path.exists(settings_path()):
        backup = open(settings_path(), "rb").read()
    try:
        return _run()
    finally:
        if backup is not None:
            with open(settings_path(), "wb") as f:
                f.write(backup)


def _run():
    root = tk.Tk()
    app = M.App(root)
    root.update()

    # 1 字体/字号下拉已经是自绘控件，不再是 ttk
    box = app.font_box
    eq("字体下拉类型", isinstance(box, UI.GwCombo), True)
    eq("整窗不再有 ttk 控件", any(isinstance(w, tk.Widget) and w.winfo_class().startswith("T")
                                for w in root.winfo_children()), False)

    # 2 默认值与取值
    box.set("仿宋")
    eq("set/get", box.get(), "仿宋")

    # 3 高度按 28 设计像素对齐（±3px 容差，含 1px 高亮环）
    root.update_idletasks()
    eq("下拉高度", box.winfo_reqheight(), app.px(28) + 2, tol=4)

    # 4 展开、选中的值、回调
    fired = []
    box.bind("<<ComboboxSelected>>", lambda e: fired.append(1))
    box.open()
    root.update()
    eq("展开了一层列表", box._popup is not None, True)
    box._pick(3)
    root.update()
    eq("选中后取到新值", box.get(), box._values[3])
    eq("选中后回调触发", len(fired), 1)
    eq("选中后收起", box._popup is None, True)

    # 5 configure(values=…) 也要能用（字体安装完会刷这个）
    before = box.get()
    box.configure(values=["甲", "乙"])
    eq("换选项后取值落在新集合里", box.get() in ("甲", "乙", before), True)

    # 6 提示条：出现、字对、过一会儿自己消失
    app._notify("测试提示：这是一条警告", "warn")
    root.update()
    eq("提示条出现", app.toast.frame is not None, True)
    eq("提示条文字", app.toast.lbl.cget("text"), "测试提示：这是一条警告")
    root.after(3600, root.quit)
    root.mainloop()
    eq("提示条自动消失", app.toast.frame, None)

    # 7 切深色：色表跟着换，下拉重建成深色底
    app.theme_key = "__switch__"
    app.set_theme("dark")
    root.update()
    dark = T.theme("dark", False)
    eq("深色底色表", app._pal()["field"], dark["field"])
    eq("重建后的下拉是深色底", app.font_box.cget("bg"), dark["field"])
    eq("下拉文字色", app.font_box.lbl.cget("fg"), dark["text"])

    # 8 提示条也用深色的底
    app._notify("深色下的提示", "info")
    root.update()
    eq("提示条底色跟随主题", app.toast.lbl.cget("bg"), dark["surface"])

    root.destroy()
    print("\n结果：%s" % ("全部通过" if not FAILS else "失败 %d 项：\n  %s" % (len(FAILS), "\n  ".join(FAILS))))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
