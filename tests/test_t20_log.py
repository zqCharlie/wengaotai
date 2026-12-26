# -*- coding: utf-8 -*-
"""T20 / T21 / T22 主日志与字体安装日志布局的验收。

对应报告 6.6.4 L-01–L-05：
- L-01 单行超长（1000 字纯中文 / 500 字无空格路径）→ 自动折行或可横滚，右侧不被硬裁；
- L-02 大量日志（1000 行）→ 环形裁剪到 1000 行内、滚动条可见、默认定位末尾、可回看；
- L-03 开关与快捷键 → 「日志 ▸/日志 ▾」切换、高度 3/4 行、不挤压底栏 CTA；
- L-04 字体安装日志 → 4 行 + 滚动条，能回看；
- L-05 复制 / 清空 → 复制内容与界面一致；清空只清界面，不删 data/logs。

跑法：py -3.12 tests\\test_t20_log.py
"""
import os
import sys
import tempfile
import tkinter as tk

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "src"))

import main as M                                # noqa: E402
from wengao.ui import gw_ui as UI               # noqa: E402

_TMP = tempfile.mkdtemp(prefix="t20-")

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


def lines(txt):
    return int(txt.index("end-1c").split(".")[0])


def settle(root, widget, want=None, tries=15):
    """反复 update 直到滚动位置稳定（或达到 want），返回最终的 yview。

    ── 为什么需要它（2026-12-25：全量回归里红过、单跑永远绿）───────────────
    `yview_moveto(0.0)` 之后只做**一次** `root.update()` 不够：Text 内容有
    1000 行时，Tk 要经过多轮事件循环才把滚动位置真正落到 0.0。单跑时机器空闲、
    一轮就到位；全量回归里前面几十个用例刚跑完、负载高，一轮只滚到 **0.996**，
    于是 `yview()[0] < 0.05` 假红——**这不是产品缺陷，是断言等得不够**。

    做法：连续 update，直到相邻两次读数不再变化；给了 `want` 时，连续 2 次
    达标就提前返回（快机器不白等）。最多 `tries` 轮，慢机器也不会无限拖。

    **坑 1**：`want` 没达标时，绝对不能因为"读数没变"就提前退出。
    第一版就是那样写的，结果滚动停在 0.996 时连着两轮读数相同 →
    第 2 轮就 return 了，等于没等。读数是 0.996 而不是 0.0，本身就说明
    **还没稳定完**；"没变化"只在达标之后才意味着"稳住了"。

    **坑 2（更要命）**：判"到末尾"不能用 `yview()[1] > 0.9`。1000 行内容的
    可视窗口只占约 **0.004**，渲染完成后 `yview()` 是 `(0.0, 0.004)` 这种
    形式，`[1]` 永远到不了 0.9。最初 `_slide_log(True)` 之后读到
    `(0.996, 1.0)` 是**尚未渲染完成的暂态值**——原断言 `yv[1] > 0.9` 其实是
    被这个假值喂绿的，一旦老老实实等渲染完成反而变红（本次就撞上了）。
    正确判据是"窗口底边贴到内容底边"：`yview()[1] >= 0.999`。
    """
    last = None
    hit = 0
    for _ in range(tries):
        root.update()
        yv = widget.yview()
        if want is not None:
            good = (want == "top" and yv[0] <= 0.001) or \
                   (want == "end" and yv[1] >= 0.999)
            hit = hit + 1 if good else 0
            if hit >= 2:
                return yv
            last = yv
            continue            # 未达标：直接等下一轮，不看"有没有变化"
        if yv == last:
            return yv
        last = yv
    return last if last is not None else widget.yview()


def main():
    # 隔离设置与日志目录，别写进用户的 data/
    M._settings_file = lambda: os.path.join(_TMP, "settings.json")
    M._settings_dir = lambda: _TMP
    with open(os.path.join(_TMP, "settings.json"), "w", encoding="utf-8") as f:
        f.write("{}")

    root = tk.Tk()
    app = M.App(root)
    root.update()

    # ---------------------------------------------------------------- L-01 折行
    print("[1] L-01 单行超长（1000 字中文 / 500 字无空格路径）")
    ok("Text 用 wrap=word", app.log.cget("wrap") == "word", app.log.cget("wrap"))

    cn = "汉" * 1000
    app._log(cn)
    root.update()
    ok("1000 字中文整行保留", cn in app.log.get("1.0", "end-1c"), "内容被截")
    vis = int(app.log.count("1.0", "end", "displaylines")[0])
    ok("长行被折成多视觉行", vis > 1, "displaylines=%d" % vis)

    long_path = "C:\\" + ("a" * 500) + ".docx"
    app.log.configure(state="normal")
    app.log.delete("1.0", "end")
    app.log.configure(state="disabled")
    app._log(long_path)
    root.update()
    ok("无空格长路径整行保留", long_path in app.log.get("1.0", "end-1c"), "被截")
    ok("不出现横向溢出（无 xview 需求）",
       app.log.xview()[1] >= 0.99, str(app.log.xview()))

    # ---------------------------------------------------------------- L-02 环形裁剪
    print("[2] L-02 大量日志（1000 行）与环形裁剪")
    app.log.configure(state="normal")
    app.log.delete("1.0", "end")
    app.log.configure(state="disabled")
    for i in range(1, 1201):
        app._log("第 %d 条日志" % i)
    root.update()
    n = lines(app.log)
    ok("裁剪到上限内", n <= app.LOG_MAX_LINES + 1,
       "%d 行 > 上限 %d" % (n, app.LOG_MAX_LINES))
    body = app.log.get("1.0", "end-1c")
    ok("保留的是最新的（1200 在，1 已删）",
       "第 1200 条" in body and "第 1 条日志" not in body,
       "头部/尾部裁剪方向反了")
    ok("末行是最新一条", "第 1200 条" in body.splitlines()[-1],
       body.splitlines()[-1][:40] if body.splitlines() else "")
    ok("滑动条已挂上", isinstance(app.log_bar, UI.ThinBar), type(app.log_bar))

    # 默认定位末尾。判据是"窗口底边贴到内容底边"（yview[1] 到 1.0），
    # **不是** yview[1] > 0.9——1000 行内容窗口只占 0.004，见 settle 的坑 2。
    app._slide_log(True)
    yv = settle(root, app.log, want="end")
    ok("展开后默认定位末尾", yv[1] >= 0.999, str(yv))
    ok("（防呆）可视窗口占比很小，说明确实是长内容",
       (yv[1] - yv[0]) < 0.5, "窗口占 %r" % (yv[1] - yv[0],))
    # 能回看（等滚动真正落到 0.0）
    app.log.yview_moveto(0.0)
    yv = settle(root, app.log, want="top")
    ok("能向上滚回开头", yv[0] <= 0.001, str(yv))

    # ---------------------------------------------------------------- L-03 开关与高度
    print("[3] L-03 开关与高度")
    eq("展开时文案「日志 ▾」", app.log_btn.cget("text"), "日志 ▾")
    ok("抽屉高度 = _log_rows()",
       int(app.log.cget("height")) == app._log_rows(),
       "%s vs %s" % (app.log.cget("height"), app._log_rows()))
    app._slide_log(False)
    root.update()
    eq("收起时文案「日志 ▸」", app.log_btn.cget("text"), "日志 ▸")
    ok("收起后抽屉不显示", not app.drawer.winfo_ismapped(), "仍显示")
    # 底栏 CTA 未被挤出
    app._slide_log(True)
    root.update()
    ok("展开后底栏 CTA 仍可见", app.cta.winfo_ismapped(), "CTA 被挤出")
    ok("CTA 高度正常", app.cta.winfo_height() > 20, str(app.cta.winfo_height()))

    # ---------------------------------------------------------------- L-05 复制/清空
    print("[4] L-05 复制与清空（右键菜单）")
    app._log("可复制的内容 ABC")
    root.update()
    app._log_copy()
    root.update()
    try:
        clip = root.clipboard_get()
    except Exception as ex:
        clip = "<%s>" % ex
    ok("剪贴板含界面日志", "可复制的内容 ABC" in clip, clip[:60])

    # 造一个假的落盘日志，验证清空不动它
    logdir = os.path.join(_TMP, "logs")
    os.makedirs(logdir, exist_ok=True)
    fake = os.path.join(logdir, "app.log")
    with open(fake, "w", encoding="utf-8") as f:
        f.write("磁盘日志\n")
    app._log_clear_ui()
    root.update()
    body = app.log.get("1.0", "end-1c")
    ok("清空后只剩提示行", "可复制的内容 ABC" not in body, body[:60])
    ok("清空只清界面：磁盘日志还在", os.path.isfile(fake), "文件被删了")

    # ---------------------------------------------------------------- L-04 字体日志
    print("[5] L-04 字体安装日志（4 行 + 滚动条）")
    fd = M.FontDialog(app)
    root.update()
    eq("日志 4 行", int(fd.log.cget("height")), 4)
    ok("挂上滚动条", isinstance(fd.log_bar, UI.ThinBar), type(fd.log_bar))
    ok("初始不占位", not fd.log_shell.winfo_manager(), "一开窗就占了位置")
    for i in range(1, 30):
        fd._show("下载第 %d 款字体…" % i, None)
    root.update()
    ok("有动作后才显示", bool(fd.log_shell.winfo_manager()), "仍隐藏")
    ok("内容全保留", "下载第 29 款" in fd.log.get("1.0", "end-1c"), "内容被吞")
    ok("可滚动回看", fd.log.yview()[0] < 0.99, "无法回滚")
    fd.destroy()
    root.update()

    root.destroy()

    print()
    if FAILS:
        print("结果：失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        return 1
    print("全部通过（%d 项）" % OKS)
    return 0


if __name__ == "__main__":
    sys.exit(main())
