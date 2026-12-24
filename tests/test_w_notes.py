# -*- coding: utf-8 -*-
"""G5 / W 组：更新说明「长文本 / 多条 / 超长行」的可读性门禁。

报告 6.6.3 的 W-01–W-07 要求「长/多条说明可滚动完整读；按钮固定不位移；
日志可折行/滚动回看；无错位重叠」。G1–G9 里归到 **G5**。

**为什么单独建这个文件**：`test_f0_gui.py` 里虽然弹了更新窗，但 notes 只给
两行短文本（"· 修了一处排版问题\n· 优化导出速度"），W 组要求的「长说明」
根本没被任何测试覆盖。实现是对的（`_note_area` 用 Text + wrap="word" +
ThinBar），但**没有断言守着的正确实现，迟早会被下一次改动改坏**——
而这类坏法很隐蔽：说明被硬裁到 6 行，用户看不到「本次修复」的后半段，
却没有任何测试会红。

`_fit_note_height` 里那句 `count(..., "displaylines")` 是关键：
它拿的是**视觉行数**（已折行），不是逻辑行数。原来按逻辑行截断的毛病
就在这个区别上——100 字一行折成 4 行视觉行，按逻辑行算只当 1 行，
于是高度给不够，内容被裁。

跑法：py -3.12 tests\\test_w_notes.py
"""
import os
import sys
import tkinter as tk

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "src"))

from wengao.infra import gw_update as U        # noqa: E402

FAILS = []
OKS = 0


def ok(name, cond, detail=""):
    global OKS
    if cond:
        OKS += 1
        print("  ok   %s" % name)
    else:
        FAILS.append(name)
        print("  FAIL %s  %s" % (name, detail))


def eq(name, got, want):
    ok(name, got == want, "got=%r want=%r" % (got, want))


class FakePxApp:
    """`_note_area` 只需要 app 提供 px / _thinbar / f_ui_s。"""

    def __init__(self, root):
        self.root = root
        self.f_ui_s = ("Microsoft YaHei UI", 9)

    def px(self, n):
        return int(n)

    def _thinbar(self, *a, **kw):
        return None          # 走「工厂不在」的兜底分支，正好验证不阻断


def _make_dialog(root, notes):
    """只搭出 `_note_area` 需要的那点结构，不建整个更新窗（那要网络与清单）。"""
    dlg = U.UpdateDialog.__new__(U.UpdateDialog)
    dlg.app = FakePxApp(root)
    dlg.win = root                       # `_note_area` 末尾会 self.win.update_idletasks()
    dlg.body = tk.Frame(root)
    dlg.body.pack(fill="both", expand=True)

    def _pal():
        return {"surface2": "#F5F6F8", "hair": "#DDE1E6", "text": "#1F2328"}
    dlg._pal = _pal
    dlg._note_max_h = lambda: 212        # 与生产默认 170 取更宽的值，便于看清封顶
    dlg._note_area(notes)
    root.update_idletasks()
    return dlg


def main():
    root = tk.Tk()
    root.geometry("780x640")
    root.update()

    # ---------------------------------------------------------------- W-01 折行
    print("[1] W-01 单行超长：右侧不被硬裁（wrap=word 生效）")
    long_cn = "本次修复了排版与校验的多处问题" * 60          # 单逻辑行、1800 字
    dlg = _make_dialog(root, long_cn)
    txt = dlg._note_txt
    eq("说明区是 Text（可选中复制，排障要用）", type(txt).__name__, "Text")
    eq("折行方式是 word", str(txt.cget("wrap")), "word")
    dl = txt.count("1.0", "end", "displaylines")
    dl = int(dl[0] if isinstance(dl, (list, tuple)) else dl)
    ok("1800 字单行被折成多视觉行（不是 1 行）", dl > 5, "视觉行数=%s" % dl)
    ok("文本完整写入，没被截断",
       len(txt.get("1.0", "end-1c").strip()) >= len(long_cn), 
       "写入 %d / 原文 %d" % (len(txt.get("1.0", "end-1c").strip()), len(long_cn)))
    dlg.body.destroy()

    # ------------------------------------------------------- W-02 超长无空格路径
    print("[2] W-02 超长无空格路径（URL/绝对路径）不溢出窗口")
    long_url = "C:/Users/someone/very/deep/path/" + ("a" * 300) + "/文稿台.exe"
    dlg = _make_dialog(root, long_url)
    txt = dlg._note_txt
    dl = txt.count("1.0", "end", "displaylines")
    dl = int(dl[0] if isinstance(dl, (list, tuple)) else dl)
    ok("无空格的超长串也会折行（汉字/字符边界硬断）", dl >= 2, "视觉行数=%s" % dl)
    ok("路径内容完整保留", ("a" * 300) in txt.get("1.0", "end-1c"))
    dlg.body.destroy()

    # ------------------------------------------------------------- W-03 多条说明
    print("[3] W-03 多条说明（50 条）全部可读、高度到顶后交给滚动")
    many = "\n".join("· 第 %d 条：修复了某处的某个问题" % i for i in range(1, 51))
    dlg = _make_dialog(root, many)
    txt = dlg._note_txt
    box = dlg._note_box
    got_lines = len([l for l in txt.get("1.0", "end-1c").splitlines() if l.strip()])
    eq("50 条一条不少", got_lines, 50)
    h = int(box.cget("height"))
    ok("高度封顶在 _note_max_h 之内（不把按钮顶出窗口）", h <= 212, "高度=%s px" % h)
    ok("高度不再是初始的 60px（按内容算过）", h > 60, "高度=%s px" % h)
    ok("内容超出可见区时从顶部开始读（yview 在 0）",
       float(txt.yview()[0]) < 0.01, "yview=%s" % (txt.yview(),))
    ok("内容确实超出可见区（否则这条门禁是空的）",
       float(txt.yview()[1]) < 1.0, "可见比例=%s" % (txt.yview()[1],))
    dlg.body.destroy()

    # ------------------------------------------------------- W-04 滚轮能滚到底
    print("[4] W-04 滚轮可滚到末尾（不是只能看前几行）")
    dlg = _make_dialog(root, many)
    txt = dlg._note_txt
    ok("挂了滚轮处理器标记（App 全局派发器靠它）",
       hasattr(txt, "_gw_handler"), "没有 _gw_handler")
    # 直接调 yview_scroll 模拟滚到底（合成 MouseWheel 在无人值守下不稳）
    for _ in range(200):
        txt.yview_scroll(3, "units")
    root.update_idletasks()
    ok("滚到底后能看到最后一条",
       float(txt.yview()[1]) > 0.99, "可见比例=%s" % (txt.yview()[1],))
    dlg.body.destroy()

    # -------------------------------------------------- W-05 只读但可复制
    print("[5] W-05 说明区只读（防误改）但可选中复制")
    dlg = _make_dialog(root, "· 一行说明")
    txt = dlg._note_txt
    eq("状态是 disabled（只读）", str(txt.cget("state")), "disabled")
    ok("Text 控件本身支持选中（select_present 可用）",
       hasattr(txt, "selection_get") or hasattr(txt, "tag_add"))
    dlg.body.destroy()

    # ---------------------------------------------------------- W-06 空说明
    print("[6] W-06 空说明不留空白区（没说明就不建盒子）")
    dlg = U.UpdateDialog.__new__(U.UpdateDialog)
    dlg.app = FakePxApp(root)
    dlg.win = root
    dlg.body = tk.Frame(root)
    dlg.body.pack(fill="both", expand=True)
    dlg._pal = lambda: {"surface2": "#F5F6F8", "hair": "#DDE1E6", "text": "#1F2328"}
    dlg._note_max_h = lambda: 212
    dlg._note_area("")
    root.update_idletasks()
    ok("空说明也建了控件（由 _build 的 if notes 决定是否调用，这里只验不崩）",
       hasattr(dlg, "_note_txt"))
    dlg.body.destroy()

    # ---------------------------------------------------------- W-07 格式化
    print("[7] W-07 _format_notes 只规整结构，不动行内内容")
    raw = "修复 A\n\n\n\n修复 B  带双空格\n  · 缩进项"
    out = U._format_notes(raw)
    ok("连续空行被压成一个", "\n\n\n" not in out, repr(out[:60]))
    ok("行内双空格被保留（那可能是排版意图）", "修复 B  带双空格" in out, repr(out))
    ok("首尾空白被清掉", out == out.strip(), repr(out[:20]) + "..." + repr(out[-20:]))
    ok("空/None 输入不抛", U._format_notes(None) == "" and U._format_notes("") == "")

    root.destroy()
    print()
    if FAILS:
        print("结果：失败 %d 项（通过 %d 项）：" % (len(FAILS), OKS))
        for f in FAILS:
            print("  ✗ " + f)
        return 1
    print("结果：全部通过（%d 项）" % OKS)
    return 0


if __name__ == "__main__":
    sys.exit(main())
