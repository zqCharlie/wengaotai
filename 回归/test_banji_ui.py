# -*- coding: utf-8 -*-
"""批次 11 的界面测试：版记入口与「最近」记录（要开窗口，用带 Tcl 的 Python 跑）。

跑法：cd 回归 && python test_banji_ui.py
"""
import os
import sys
import tempfile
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
SAMPLE = os.path.join(HERE, "样稿", "11-带附注与附件正文.docx")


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
        root.update()

        # --- 默认：不出厂就开版记
        eq("版记默认关", app.tail_on.get(), False)
        cfg = app.collect_cfg()
        eq("cfg 带版记块", isinstance(cfg.get("版记"), dict), True)
        eq("cfg 版记启用", cfg["版记"].get("启用"), False)
        eq("版记字号沿用规则", cfg["版记"].get("字号_磅"), 14)
        eq("版记线粗沿用规则", cfg["版记"].get("线粗_八分之一磅"), 6)
        eq("关时输入框禁用", str(app.tail_cc_entry.cget("state")), "disabled")
        eq("提示行显示未启用", app.tail_hint.cget("text"), "未启用")

        # --- 打开并填内容
        app.tail_on.set(True)
        root.update()
        eq("开时输入框可用", str(app.tail_cc_entry.cget("state")), "normal")
        eq("提示行跟着贴版心开关走", app.tail_hint.cget("text"), "贴在版心下边缘")
        app.tail_pin.set(False)
        root.update()
        eq("关掉贴版心后提示改口", app.tail_hint.cget("text"), "排在末页")
        app.tail_pin.set(True)
        root.update()
        app.tail_cc.set("市发展改革委，市财政局。")
        app.tail_org.set("深圳市×××人民政府办公室")
        app.tail_date.set("2026年12月15日")
        cfg = app.collect_cfg()
        eq("cfg 版记启用", cfg["版记"]["启用"], True)
        eq("cfg 抄送", cfg["版记"]["抄送"], "市发展改革委，市财政局。")
        eq("cfg 印发机关", cfg["版记"]["印发机关"], "深圳市×××人民政府办公室")
        eq("cfg 印发日期", cfg["版记"]["印发日期"], "2026年12月15日")
        eq("cfg 贴版心", cfg["版记"]["贴版心"], True)

        # --- 真的排出来（这一趟不调 Word 量高，留给 test_pin_tail 单独测）
        app.tail_pin.set(False)
        cfg = app.collect_cfg()

        # --- 真的排出来
        out = tempfile.mkdtemp(prefix="gw_banji_")
        fonts = M.E.installed_fonts()
        dst, _ = M.E.process_file(SAMPLE, out, cfg, fonts, False, lambda m: None)
        texts = [p.text.strip() for p in Document(dst).paragraphs]
        eq("产物有抄送", any(t.startswith("抄送：") for t in texts), True)
        eq("产物有印发机关", any("深圳市×××人民政府办公室" in t for t in texts
                                if t != "深圳市×××人民政府办公室"), True)

        # --- 切标准会把版记输入改回该标准的默认值（与字号、行距等一致）
        app.apply_preset("enterprise", quiet=True)
        root.update()
        eq("换标准后版记关闭", app.tail_on.get(), False)
        eq("换标准后抄送清空", app.tail_cc.get(), "")

        # --- 最近记录：去重、置顶、可删
        app.add_paths([SAMPLE])
        root.update()
        eq("记进最近", app.recent, [os.path.abspath(SAMPLE)])
        app.clear_files()
        app.add_paths([SAMPLE])
        root.update()
        eq("同文件不重复记", len(app.recent), 1)
        app.add_paths([os.path.dirname(SAMPLE)])
        root.update()
        eq("目录记一条", len(app.recent), 2)
        eq("最新在最前", app.recent[0] if False else os.path.basename(app.recent[0]),
           "样稿")

        # --- 空列表页有「最近」入口
        app.clear_files()
        root.update()
        btns = [w for w in app.inner.winfo_children()]
        eq("空状态已重建", len(btns), 1)

        # --- 文件不在了也列出来，点了才移除
        ghost = os.path.join(tempfile.gettempdir(), "ghost-不存在.docx")
        if os.path.exists(ghost):
            os.remove(ghost)
        app.recent = [ghost, os.path.abspath(SAMPLE)]
        app._refresh_rows()
        root.update()
        eq("缺失文件仍列出", len(app.recent), 2)
        app._open_recent(ghost)
        root.update()
        eq("点缺失文件后移除", app.recent, [os.path.abspath(SAMPLE)])
        app.recent = [os.path.abspath(SAMPLE), os.path.dirname(SAMPLE)]

        # --- 存盘 / 读回
        app.tail_on.set(True)
        app.tail_cc.set("存档抄送")
        app.tail_org.set("存档机关")
        app.tail_date.set("2026年12月1日")
        app.tail_pin.set(False)
        app.save_settings()
        root.destroy()

        root2 = tk.Tk()
        app2 = M.App(root2)
        root2.update()
        eq("读回版记开关", app2.tail_on.get(), True)
        eq("读回抄送", app2.tail_cc.get(), "存档抄送")
        eq("读回印发机关", app2.tail_org.get(), "存档机关")
        eq("读回印发日期", app2.tail_date.get(), "2026年12月1日")
        eq("读回贴版心开关", app2.tail_pin.get(), False)
        eq("读回最近", len(app2.recent), 2)
        root2.destroy()
    finally:
        if backup is not None:
            with open(settings_path(), "wb") as f:
                f.write(backup)
    print("\n结果：%s" % ("全部通过" if not FAILS else
                        "失败 %d 项：\n  %s" % (len(FAILS), "\n  ".join(FAILS))))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
