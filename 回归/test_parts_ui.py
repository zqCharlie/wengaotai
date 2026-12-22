# -*- coding: utf-8 -*-
"""批次 12 的界面测试：部件页（要开窗口，用带 Tcl 的 Python 跑）。

跑法：cd 回归 && python test_parts_ui.py
"""
import os
import sys
import tkinter as tk

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))

import main as M      # noqa: E402


def settings_path():
    """设置文件路径（迭代18：gw_paths 惰性提供，不再是 M.SETTINGS_FILE）"""
    import gw_paths as P
    return P.settings_file()

FAILS = []


def eq(name, got, want):
    ok = got == want
    print("  %s %s：%r" % ("✓" if ok else "✗", name, got))
    if not ok:
        FAILS.append("%s（得到 %r，应为 %r）" % (name, got, want))


def ok(name, cond, note=""):
    print("  %s %s%s" % ("✓" if cond else "✗", name, ("（%s）" % note) if note else ""))
    if not cond:
        FAILS.append(name + ("（%s）" % note if note else ""))


def in_page(app, key, widget):
    """控件是不是挂在某一页的滚动区里（v2.28 合并页签后靠这条认位置）"""
    sc = app.tab_scrolls.get(key)
    page = getattr(sc, "inner", None)
    if page is None:
        page = getattr(getattr(app, "tab_" + key, None), "inner", None)
    if page is None:
        return False
    w = widget
    while w is not None:
        if w is page:
            return True
        w = getattr(w, "master", None)
    return False


def main():
    backup = None
    if os.path.exists(settings_path()):
        backup = open(settings_path(), "rb").read()
    try:
        root = tk.Tk()
        app = M.App(root)
        root.update()

        eq("两个页签", sorted(app.tab_scrolls.keys()), ["format", "header"])
        # v2.28：部件并进版式——控件必须挂在版式页的滚动区里，不是另开一页
        ok("装订线在版式页里", in_page(app, "format", app.gutter_switch))
        ok("六角括号在版式页里", in_page(app, "format", app.bracket_switch))
        eq("装订线默认关", app.gutter_on.get(), False)
        eq("六角括号默认开", app.bracket_on.get(), True)
        eq("关时位置框禁用", str(app.gutter_dist_entry.cget("state")), "disabled")
        eq("距左默认取规则", app.gutter_dist.get(), "10")
        eq("线粗默认取规则", app.gutter_w.get(), "6")

        cfg = app.collect_cfg()
        eq("cfg 带部件块", isinstance(cfg.get("部件"), dict), True)
        eq("cfg 装订线关", cfg["部件"]["装订线"]["启用"], False)
        eq("cfg 六角括号开", cfg["部件"]["六角括号"]["启用"], True)
        eq("cfg 保留规则里的线粗", cfg["部件"]["装订线"]["线粗_八分之一磅"], 6)

        # --- 打开并改数值
        app.gutter_on.set(True)
        root.update()
        eq("开时位置框可用", str(app.gutter_dist_entry.cget("state")), "normal")
        app.gutter_dist.set("20")
        app.gutter_w.set("8")
        app.bracket_on.set(False)
        cfg = app.collect_cfg()
        eq("cfg 距左 20", cfg["部件"]["装订线"]["距左_mm"], 20.0)
        eq("cfg 线粗 8", cfg["部件"]["装订线"]["线粗_八分之一磅"], 8.0)
        eq("cfg 六角括号关", cfg["部件"]["六角括号"]["启用"], False)

        # --- 乱填不炸，沿用规则默认
        app.gutter_dist.set("二十")
        cfg = app.collect_cfg()
        eq("非数字沿用规则默认", cfg["部件"]["装订线"]["距左_mm"], 10)

        # --- 部件并入版式后不再另设状态行（v2.28）：改成看开关与输入框联动
        app.switch_tab("format")
        root.update()
        app.gutter_on.set(False)
        root.update()
        eq("版式页里关装订线后位置框禁用",
           str(app.gutter_dist_entry.cget("state")), "disabled")
        app.gutter_on.set(True)
        root.update()
        eq("再开回来可用", str(app.gutter_dist_entry.cget("state")), "normal")

        # --- 换标准同步
        app.apply_preset("enterprise", quiet=True)
        root.update()
        eq("换标准后装订线关", app.gutter_on.get(), False)
        eq("换标准后位置回默认", app.gutter_dist.get(), "10")
        eq("换标准后六角括号开", app.bracket_on.get(), True)

        # --- 存盘 / 读回
        app.gutter_on.set(True)
        app.gutter_dist.set("18")
        app.gutter_w.set("10")
        app.bracket_on.set(True)
        app.save_settings()
        root.destroy()

        root2 = tk.Tk()
        app2 = M.App(root2)
        root2.update()
        eq("读回装订线开关", app2.gutter_on.get(), True)
        eq("读回距左", app2.gutter_dist.get(), "18")
        eq("读回线粗", app2.gutter_w.get(), "10")
        eq("读回六角括号", app2.bracket_on.get(), True)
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
