# -*- coding: utf-8 -*-
"""批次 10 的界面测试：结构页与改判（要开窗口，用带 Tcl 的 Python 跑）。

跑法：cd 回归 && python test_struct_ui.py
"""
import os
import sys
import tkinter as tk

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))

import main as M              # noqa: E402


def settings_path():
    """设置文件路径（迭代18：gw_paths 惰性提供，不再是 M.SETTINGS_FILE）"""
    import gw_paths as P
    return P.settings_file()
from docx import Document     # noqa: E402

FAILS = []
SAMPLE = os.path.join(HERE, "样稿", "07-无结构纯文本.docx")


def eq(name, got, want):
    ok = got == want
    print("  %s %s：%r" % ("✓" if ok else "✗", name, got))
    if not ok:
        FAILS.append("%s（得到 %r，应为 %r）" % (name, got, want))


def main():
    backup = None
    if os.path.exists(settings_path()):
        backup = open(settings_path(), "rb").read()
    try:
        root = tk.Tk()
        app = M.App(root)
        app.add_paths([SAMPLE])
        app.select_file(0)
        root.update()

        eq("默认在文件页", app.left_tab, "files")
        app._left_tab("struct")
        root.update()
        eq("切到结构页", app.left_tab, "struct")
        eq("结构段数", len(app.struct_rows), 9)
        eq("结构页标题", app.count_label.cget("text"), "结构 9 段")
        eq("文件操作按钮收起", app.ops.winfo_ismapped(), 0)
        eq("结构页露出搜索框", app.search_row.winfo_ismapped(), 1)

        # 改判「各位同事」为主送机关
        app._set_kind(1, "zhusong")
        root.update()
        eq("记进改判表", app.overrides[SAMPLE].get(1), "zhusong")
        eq("标题显示改动处数", app.count_label.cget("text"), "结构 9 段，改 1 处")
        eq("结构行已更新", [r["kind"] for r in app.struct_rows][1], "zhusong")

        # 改判预览：落到临时目录，产物里的第 2 段应是主送（左对齐）
        app._struct_preview()
        dst = os.path.join(os.path.dirname(os.path.abspath(app.pv.col_path)),
                           os.path.basename(app.pv.col_path)) if app.pv.col_path else ""
        eq("生成了改判预览", bool(dst) and os.path.exists(dst), True)
        if dst and os.path.exists(dst):
            p = Document(dst).paragraphs[1]
            eq("预览里该段左对齐", int(p.alignment), 0)
            eq("预览里文字不变", p.text.strip(), "各位同事")

        # 搜索筛选：只筛显示，不改判定
        app.search_var.set("同事")
        root.update()
        app._refresh_rows()
        root.update()
        eq("搜索后只剩命中段", len(app.inner.winfo_children()), 1)
        eq("搜索计数带筛选数", "筛 1" in app.count_label.cget("text"), True)
        eq("搜索时不占提示位", app.hint_label.cget("text"), "")
        app.search_var.set("这串字一定不在稿子里")
        app._refresh_rows()
        root.update()
        eq("无命中时计数为 0", "筛 0" in app.count_label.cget("text"), True)
        eq("无命中给一句话", len(app.inner.winfo_children()), 1)
        app._clear_search()
        root.update()
        eq("清除后回到全量", len(app.inner.winfo_children()), 9)
        eq("清除后提示回来", app.hint_label.cget("text"), "点类型可改判")

        # 改判表落盘：指纹对得上就读回，文件改了就作废
        app._set_kind(1, "zhusong")
        root.update()
        app.save_settings()
        eq("设置里存了改判表", bool(app._ov_to_save().get(SAMPLE)), True)
        app2_overrides = M.App._ov_from_save(app, app._ov_to_save())
        eq("读回改判表", app2_overrides.get(SAMPLE, {}).get(1), "zhusong")
        rec = app._ov_to_save()
        rec[SAMPLE]["mt"] = rec[SAMPLE]["mt"] + 5        # 假装文件被改过
        eq("指纹不符就作废", M.App._ov_from_save(app, rec), {})

        # 恢复自动判定
        app._set_kind(1, None)
        root.update()
        eq("恢复后无改判", app.overrides[SAMPLE], {})
        eq("恢复后标题", app.count_label.cget("text"), "结构 9 段")

        # 切回文件页
        app._left_tab("files")
        root.update()
        eq("切回文件页", app.left_tab, "files")
        eq("文件操作按钮回来", app.ops.winfo_ismapped(), 1)
        eq("文件页收起搜索框", app.search_row.winfo_ismapped(), 0)

        root.destroy()
    finally:
        if backup is not None:
            with open(settings_path(), "wb") as f:
                f.write(backup)
    print("\n结果：%s" % ("全部通过" if not FAILS else
                        "失败 %d 项：\n  %s" % (len(FAILS), "\n  ".join(FAILS))))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
