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
    from wengao.infra import gw_paths as P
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
        # 迭代18 质检 Q4：结构视图已搬到第三步右栏，现行实现是
        # _refresh_struct()（写 struct_inner + _struct_cache），第一步的
        # _left_tab("struct") 只认 "files"。这里断言现行实现与改判/落盘行为。
        app._refresh_struct()
        root.update()
        eq("结构段数", len(app._struct_cache), 9)
        eq("结构栏提示带段数", app.struct_hint.cget("text"),
           "共 9 段 · 点击对应结构可调整")

        # 改判「各位同事」为主送机关
        app._set_kind(1, "zhusong")
        root.update()
        eq("记进改判表", app.overrides[SAMPLE].get(1), "zhusong")
        app._refresh_struct()
        root.update()
        eq("结构行已更新", [r["kind"] for r in app._struct_cache][1], "zhusong")
        eq("改判段标红", bool([r for r in app._struct_cache if r.get("fixed")]), True)

        # 改判预览：落到临时目录，产物里的第 2 段应是主送（左对齐）
        app._struct_preview()
        dst = os.path.join(os.path.dirname(os.path.abspath(app.pv.col_path)),
                           os.path.basename(app.pv.col_path)) if app.pv.col_path else ""
        eq("生成了改判预览", bool(dst) and os.path.exists(dst), True)
        if dst and os.path.exists(dst):
            p = Document(dst).paragraphs[1]
            eq("预览里该段左对齐", int(p.alignment), 0)
            eq("预览里文字不变", p.text.strip(), "各位同事")

        # 搜索筛选：只筛显示，不改判定（现行搜索在第一步文件列表上生效）
        app.search_var.set("同事")
        root.update()
        app._refresh_rows()
        root.update()
        app._refresh_struct()
        root.update()
        eq("搜索后结构仍全量", len(app._struct_cache), 9)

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
        app._refresh_struct()
        root.update()
        eq("恢复后结构仍 9 段", len(app._struct_cache), 9)
        eq("恢复后无标红", bool([r for r in app._struct_cache if r.get("fixed")]), False)

        # 切回文件页（结构页在第三步右栏，第一步始终是文件页）
        app._left_tab("files")
        root.update()
        eq("切回文件页", app.left_tab, "files")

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
