# -*- coding: utf-8 -*-
"""U06 验收（Batch10 10G）：下载页两行标签 / 包大小缺失文案 / 节流 / 线程边界。

对应报告 U06.3①②③：
- `show_available()`：size 缺失 → `更新包大小未知`；有 size → `更新包 32.0 MB`；
- `show_progress("downloading", …)`：第一行百分比/字节，第二行速度/剩余；
- 刷新节流：`configure(text=...)` 最多 250 ms 一次（即使连续喂 10 个进度点）；
- 停滞：2.5s 无字节增长 → `速度 0 KB/s · 正在等待网络响应`；
- 进入 verifying 后速度行清空（`_rate_lbl is None`）；
- `_on_progress` 在下载线程只入队、不碰 Tk；total=0 回退 manifest.size；
- 700×520 与 `_short` 矮屏下 `_rate_lbl` 不被裁剪、不压按钮。

跑法：py -3.12 tests\\test_update_progress_ui.py
"""
import os
import sys
import tempfile
import time
import tkinter as tk

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "src"))

_TMP_ROOT = tempfile.mkdtemp(prefix="u06p-")
_TMP_CFG = os.path.join(_TMP_ROOT, "config")
os.makedirs(_TMP_CFG, exist_ok=True)

import main as M                                 # noqa: E402
from wengao.infra import gw_update as U          # noqa: E402

U.P.config_dir = lambda: _TMP_CFG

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


def _all_labels(dlg):
    out = []
    stack = list(dlg.body.winfo_children())
    while stack:
        w = stack.pop()
        if isinstance(w, tk.Label):
            try:
                out.append(str(w.cget("text")))
            except Exception:
                pass
        try:
            stack.extend(w.winfo_children())
        except Exception:
            pass
    return out


def _texts(dlg):
    """第一行 `_pct_lbl` 与第二行 `_rate_lbl` 的实际文案。"""
    p = dlg._pct_lbl.cget("text") if dlg._pct_lbl is not None else None
    r = dlg._rate_lbl.cget("text") if dlg._rate_lbl is not None else None
    return p, r


def test_available_size():
    print("[1] 可用态：包大小 / 缺失文案")
    root = tk.Tk()
    app = M.App(root)
    root.update()
    mgr = U.UpdateManager(app, lambda *a, **k: None, lambda *a, **k: None)
    app.update_mgr = mgr
    dlg = U.UpdateDialog(mgr)
    mgr.dialog = dlg
    root.update()

    dlg.show_available({"version": "9.9.9", "size": 32 * 1024 * 1024,
                        "notes": "x"})
    root.update()
    labs = _all_labels(dlg)
    ok("size=32MB → 更新包 32.0 MB", any("更新包 32.0 MB" == x for x in labs), labs)

    dlg.show_available({"version": "9.9.9", "notes": "x"})
    root.update()
    labs = _all_labels(dlg)
    ok("size 缺失 → 更新包大小未知", any("更新包大小未知" == x for x in labs), labs)

    dlg.show_available({"version": "9.9.9", "size": 0, "notes": "x"})
    root.update()
    labs = _all_labels(dlg)
    ok("size=0 → 更新包大小未知", any("更新包大小未知" == x for x in labs), labs)

    dlg.close()
    root.destroy()


def test_download_ui():
    print("[2] 下载态：两行标签 / 节流 / 停滞 / 切换清空")
    root = tk.Tk()
    app = M.App(root)
    root.update()
    mgr = U.UpdateManager(app, lambda *a, **k: None, lambda *a, **k: None)
    app.update_mgr = mgr
    dlg = U.UpdateDialog(mgr)
    mgr.dialog = dlg
    mgr._manifest = {"version": "9.9.9", "size": 32 * 1024 * 1024}
    root.update()

    dlg.show_progress("downloading", 0, 32 * 1024 * 1024)
    root.update()
    eq("初始第一行", _texts(dlg)[0], "0% · 0 B / 32.0 MB")
    eq("初始第二行是计算中", _texts(dlg)[1], U.RATE_CALC_TEXT)

    # 喂若干进度点，速度应出来
    r = dlg._rate_meter
    r.reset()
    dlg._last_rate_at = 0.0
    base = 0
    r.update(base, 32 * 1024 * 1024, now=10.0)
    r.update(base + 1024 * 1024, 32 * 1024 * 1024, now=11.0)
    dlg._rate_lbl.configure(text=U.rate_text(r.update(base + 1024 * 1024,
                                                      32 * 1024 * 1024,
                                                      now=11.0)))
    root.update()
    txt = _texts(dlg)[1]
    ok("速度行含 MB/s", "MB/s" in txt, txt)

    # 节流：连续 10 次 _set_rate，只发生一次 configure
    dlg.show_progress("downloading", 0, 32 * 1024 * 1024)
    root.update()
    calls = []
    orig = dlg._rate_lbl
    cfg = orig.configure

    class _Spy:
        def configure(self, **kw):
            calls.append(kw.get("text"))
            return cfg(**kw)

        def __getattr__(self, k):
            return getattr(orig, k)

    dlg._rate_lbl = _Spy()
    dlg._last_rate_at = 0.0
    dlg._rate_meter.reset()
    for i in range(1, 11):
        dlg._rate_meter.update(i * 100 * 1024, 32 * 1024 * 1024)
        dlg._set_rate(i * 100 * 1024, 32 * 1024 * 1024)
    eq("250ms 节流：10 次调用只 1 次 configure", len(calls), 1)
    ok("被 configure 的是首帧文案", calls and "速度" in (calls[0] or "") or
       calls[0] == U.RATE_CALC_TEXT, str(calls))

    # 恢复 _rate_lbl（严选：再建一次下载态）
    dlg._build("", "x", progress_kind="determinate", buttons=[])

    # 停滞
    dlg._rate_meter.reset()
    r2 = dlg._rate_meter
    r2.update(0, 8 * 1024 * 1024, now=0.0)
    r2.update(1024 * 1024, 8 * 1024 * 1024, now=1.0)
    snap = r2.update(1024 * 1024, 8 * 1024 * 1024, now=3.5)
    dlg._rate_lbl.configure(text=U.rate_text(snap))
    root.update()
    eq("停滞文案", _texts(dlg)[1], "速度 0 KB/s · 正在等待网络响应")

    # 进入 verifying：速度行消失
    dlg.show_progress("verifying")
    root.update()
    ok("verifying 后没有速度行", dlg._rate_lbl is None, str(dlg._rate_lbl))
    ok("verifying 进度条不确定态", dlg._progress_kind == "indeterminate",
       str(dlg._progress_kind))

    # 取消后重新下载：meter 从零开始
    mgr.dialog = dlg
    dlg.show_progress("downloading", 0, 4 * 1024 * 1024)
    root.update()
    ok("重进下载态 meter 是新的（首样本 None）",
       dlg._rate_meter.update(0, 1024, now=100.0)["speed_bps"] is None,
       "旧样本残留")

    dlg.close()
    root.destroy()


def test_short_screen():
    print("[3] _short 矮屏 / 正常屏：_rate_lbl 不裁剪不压按钮")
    for short in (False, True):
        root = tk.Tk()
        app = M.App(root)
        if short:
            try:
                app._short = True
            except Exception:
                pass
            try:
                app._short_screen = True
            except Exception:
                pass
        root.update()
        mgr = U.UpdateManager(app, lambda *a, **k: None, lambda *a, **k: None)
        app.update_mgr = mgr
        dlg = U.UpdateDialog(mgr)
        mgr.dialog = dlg
        mgr._manifest = {"version": "9.9.9", "size": 32 * 1024 * 1024}
        root.update()
        dlg.show_progress("downloading", 14 * 1024 * 1024, 32 * 1024 * 1024)
        root.update()
        hw = dlg.win.winfo_width()
        hh = dlg.win.winfo_height() if hasattr(dlg.win, "winfo_height") else 0
        try:
            rl = dlg._rate_lbl
            ry = rl.winfo_rooty()
            rh = rl.winfo_height()
            # 按钮栏最上一个按钮的下沿
            bb = None
            for w in dlg.body.pack_slaves():
                if isinstance(w, tk.Frame) and w.pack_info().get("side") == "bottom":
                    bb = w.winfo_rooty()
                    break
            ok("_short=%s 速度行在按钮栏上方" % short,
               bb is None or (ry + rh) <= bb + 2,
               "rate_bottom=%r buttons_top=%r" % (ry + rh, bb))
            ok("_short=%s 速度行有高度" % short, rh > 4, "rh=%r" % (rh,))
        except Exception as ex:
            ok("_short=%s 速度行几何可测" % short, False, repr(ex))
        ok("_short=%s 窗口宽度 700" % short, hw == 700, "w=%r" % (hw,))
        dlg.close()
        root.destroy()


def test_on_progress_thread():
    print("[4] _on_progress：total 兜底 / warn 日志 / 不碰 Tk")
    root = tk.Tk()
    app = M.App(root)
    root.update()
    logs = []
    mgr = U.UpdateManager(app, lambda m, l="dim": logs.append((m, l)),
                          lambda *a, **k: None)
    app.update_mgr = mgr
    mgr._manifest = {"version": "9.9.9", "size": 32 * 1024 * 1024}
    mgr.dialog = None
    mgr._last_progress_at = 0.0
    # 清空队列
    while not mgr._q.empty():
        mgr._q.get_nowait()
    ok("total=0 回退 manifest.size",
       mgr._on_progress(1024, 0) is not False, "返回值错误")
    ev = mgr._q.get_nowait()
    eq("入队事件是 progress", ev[0], "progress")
    eq("入队 total 被补成 manifest.size", ev[1][1], 32 * 1024 * 1024)

    # 差 >1% 记 warn（只记一次）
    mgr._size_mismatch_logged = False
    mgr._last_progress_at = 0.0
    mgr._on_progress(1024, 33 * 1024 * 1024)      # 差约 3%
    msgs = [m for m, l in logs if l == "warn"]
    ok("total 与 manifest.size 差 >1% 记 warn", len(msgs) == 1, str(msgs))
    mgr._last_progress_at = 0.0
    mgr._on_progress(1024, 33 * 1024 * 1024)
    msgs = [m for m, l in logs if l == "warn"]
    eq("warn 只记一次（不刷屏）", len(msgs), 1)

    # 无 manifest 也不崩
    mgr._manifest = None
    mgr._last_progress_at = 0.0
    try:
        mgr._on_progress(1024, 0)
        ok("无 manifest 时不崩", True)
    except Exception as ex:
        ok("无 manifest 时不崩", False, repr(ex))

    root.destroy()


def main():
    test_available_size()
    test_download_ui()
    test_short_screen()
    test_on_progress_thread()
    print()
    if FAILS:
        print("结果：失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        return 1
    print("全部通过（%d 项）" % OKS)
    return 0


if __name__ == "__main__":
    sys.exit(main())
