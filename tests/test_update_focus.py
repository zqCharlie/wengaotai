# -*- coding: utf-8 -*-
"""U04 验收：检查更新弹窗的初始焦点与默认 Enter 动作（Batch10 10F）。

背景（`_中间产物/Batch10整改执行报告.md` U04）：
更新弹窗（`gw_update.UpdateDialog` / `_sheet("软件更新", ...)`）全文件
无 `focus_set`、无 `<Return>` 绑定。`_sheet_done` 只在窗口有 `_ok_btn` 时
自动聚焦，更新弹窗没设 `_ok_btn`，于是焦点停在 Toplevel 自身
（实测 `focus_get()` 是 `.!toplevel`），键盘用户必须手动 Tab。

整改：
  · 每个状态渲染完（`_build` 末尾）把焦点设到该态的**主按钮**（level=primary）；
  · 窗口级绑 `<Return>`，等同点主按钮，带防重入（连按两次只触发一次）；
  · 没有主按钮的态（下载/解压/安装中）解绑，回车不该有副作用；
  · Esc 语义保持原样（走 `_on_close`，强制态不放人）。

本文件验证：
  1. 可用态（发现新版本）焦点落在「立即更新」上，不是 Toplevel；
  2. 窗口级 <Return> 已绑定，且触发的是主按钮的命令、**恰好一次**；
  3. 连按两次回车只触发一次（防重入有效）；
  4. 失败态焦点落在该态主按钮上，且切换状态后焦点跟着换；
  5. 无主按钮的态（进度中）焦点不留在已销毁控件上、<Return> 无副作用；
  6. 强制态下 Esc 不关窗（语义未被 U04 改动破坏）。

跑法：py -3.12 tests\\test_update_focus.py
"""
import os
import sys
import tempfile
import tkinter as tk

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "src"))

_TMP_ROOT = tempfile.mkdtemp(prefix="upd-focus-")
os.makedirs(os.path.join(_TMP_ROOT, "config"), exist_ok=True)

import main as M                                       # noqa: E402
from wengao.infra import gw_update as U                # noqa: E402

_PASS = [0]
_FAIL = []


def rec(name, cond, detail=""):
    if cond:
        _PASS[0] += 1
        print("  [PASS] %s%s" % (name, ("  " + str(detail)) if detail != "" else ""))
    else:
        _FAIL.append(name)
        print("  [FAIL] %s%s" % (name, ("  " + str(detail)) if detail != "" else ""))
    return bool(cond)


def pump(root, n=3):
    for _ in range(n):
        try:
            root.update_idletasks()
            root.update()
        except Exception:
            return


class _FakeMgr(object):
    """最小 UpdateManager 替身：只提供弹窗需要的状态查询，不联网。"""

    def __init__(self, app, mandatory=False, states=None):
        self.app = app
        self.root = app.root
        self.state = "idle"
        self.dialog = None
        self.busy = False
        self._manifest = None
        self._mandatory = mandatory
        self.calls = []
        self.states = states or {}

    # --- 弹窗会用到的那几个 ---
    def is_mandatory(self):
        return bool(self._mandatory)

    def required_min_version(self):
        return "4.1.0" if self._mandatory else ""

    def new_version(self):
        """`show_progress` 会用到（进度标题里的目标版本）。"""
        return str((self._manifest or {}).get("version") or "")

    def log(self, *a, **k):
        pass

    def notify(self, *a, **k):
        pass

    # --- 动作：只记录调用 ---
    def install(self):
        self.calls.append("install")

    def retry(self):
        self.calls.append("retry")

    def quit_app(self):
        self.calls.append("quit_app")

    def cancel_download(self):
        self.calls.append("cancel_download")

    def defer_update_for_export(self):
        self.calls.append("defer_export")


class _FakeApp(object):
    """只借用真实 App 的按钮工厂与调色板，其余自给。"""

    def __init__(self, real_app):
        self._real = real_app
        self.root = real_app.root
        self.ui_family = real_app.ui_family

    def __getattr__(self, name):
        return getattr(self._real, name)


def _find_buttons(win):
    """收集窗口里所有用 `_button` 造出来的控件（带 `_gw` 标记）。"""
    out = []

    def walk(w):
        for ch in w.winfo_children():
            if getattr(ch, "_gw", None):
                out.append(ch)
            walk(ch)
    walk(win)
    return out


def _primary_of(win):
    for b in _find_buttons(win):
        if (b._gw or {}).get("level") == "primary":
            return b
    return None


def _focus_of(win):
    """该窗口内"记住的焦点"控件路径（字符串），查不到返回 ""。

    ⚠ 2026-12-25：**不要**用 `win.focus_get()` 做判据。它查的是"当前键盘焦点"，
    而那是**全应用级**的状态：应用不是系统前台窗口时它返回 None。
    我同一份注入态连跑两次，一次 focus_get() 给到 Label、一次给 None，
    断言跟着时绿时红——一条会自己飘的判据等于没有判据。
    `focus -lastfor <win>` 查的是"这个 Toplevel 自己记住的焦点"，
    由 `focus_set()` 写入，跟应用是否在前台无关，同一个注入态结果恒定。
    """
    try:
        return str(win.tk.call("focus", "-lastfor", str(win)) or "")
    except Exception:
        return ""


def _widget_path(w):
    try:
        return str(w)
    except Exception:
        return ""


def main():
    print("=" * 78)
    print("U04 检查更新弹窗初始焦点与默认回车（Batch10 10F）")
    print("=" * 78)

    root = tk.Tk()
    root.geometry("1100x760+60+60")
    app = M.App(root)
    pump(root)
    fake_app = _FakeApp(app)

    # ------------------------------------------------------ [1] 可用态焦点
    print("\n[1] 可用态：焦点落在「立即更新」而不是 Toplevel")
    mgr = _FakeMgr(fake_app)
    dlg = U.UpdateDialog(mgr)
    mgr.dialog = dlg
    pump(root, 4)
    mgr._manifest = {
        "version": "4.1.11", "notes": "· 修了点东西", "size": 33596352,
        "url": "https://example.invalid/pkg.zip", "sha256": "0" * 64,
    }
    try:
        dlg.show_available(mgr._manifest)
    except Exception as ex:
        rec("show_available 可执行", False, "%s: %s" % (type(ex).__name__, ex))
        dlg.close()
        root.destroy()
        print("\n结果：失败 %d 项" % len(_FAIL))
        return 1
    pump(root, 4)

    _pb = _primary_of(dlg.win)
    rec("找到该态主按钮（level=primary）", _pb is not None,
        _pb.cget("text") if _pb is not None else None)
    rec("主按钮是「立即更新」", _pb is not None and str(_pb.cget("text")) == "立即更新",
        _pb.cget("text") if _pb is not None else None)
    # 核心断言：焦点必须在按钮上，而不是 Toplevel。
    # 用 `_focus_of()`（focus -lastfor）而不是 `focus_get()`，理由见函数注释。
    _fg = _focus_of(dlg.win)
    _pb_path = _widget_path(_pb) if _pb is not None else ""
    rec("初始焦点不在 Toplevel 自身（U04 的原缺陷）",
        bool(_fg) and _fg != str(dlg.win), "焦点=%r" % (_fg,))
    rec("初始焦点就是主按钮",
        bool(_pb_path) and _fg == _pb_path, "焦点=%r 主按钮=%r" % (_fg, _pb_path))

    # ------------------------------------------------------ [2] 窗口级回车
    print("\n[2] 窗口级 <Return> 绑定，触发主按钮命令恰好一次")
    rec("窗口绑了 <Return>", bool(dlg.win.bind("<Return>")),
        repr(dlg.win.bind("<Return>"))[:70])
    mgr.calls[:] = []
    # 直接执行窗口级绑定脚本（不依赖真实键盘焦点，同 N05 的 fire 做法）。
    # 2026-12-25 修：第一版我手写 `_s.replace("%w", ...)` 一串替换，漏了 `%#`，
    # Tk 报 `expected integer but got "%#"`。改用完整的 %-字段表一次替完
    # （与 tests/test_taskui_keyboard.py 的 `_EV` 同一张表）。
    _EV = {"#": 0, "b": 0, "f": 0, "h": 0, "k": 13, "s": 0, "t": 0,
           "x": 0, "y": 0, "A": "??", "E": 0, "K": "??", "N": "Return",
           "T": 0, "X": 0, "Y": 0, "D": 0}
    try:
        _script = dlg.win.bind("<Return>")
        _s = _script
        for _k, _v in _EV.items():
            _s = _s.replace("%" + _k, str(_v))
        _s = _s.replace("%w", str(dlg.win)).replace("%W", str(dlg.win))
        dlg.win.tk.eval("catch {%s} __r; set __r" % _s)
        pump(root, 2)
        _fired = list(mgr.calls)
    except Exception as ex:
        _fired = ["执行失败:%r" % (ex,)]
    rec("窗口级回车触发了主按钮（install）",
        _fired == ["install"], _fired)
    rec("恰好触发一次（不是两次）", len(_fired) == 1, "%d 次" % len(_fired))

    # ------------------------------------------------------ [3] 防重入
    print("\n[3] 连按两次回车只触发一次（防重入）")
    mgr2 = _FakeMgr(fake_app)
    dlg2 = U.UpdateDialog(mgr2)
    mgr2.dialog = dlg2
    pump(root, 3)
    mgr2._manifest = dict(mgr._manifest)
    dlg2.show_available(mgr2._manifest)
    pump(root, 3)
    mgr2.calls[:] = []
    try:
        # 连调两次（不 pump 中间），模拟同一轮里的两次按键
        dlg2._on_return()
        dlg2._on_return()
        _two = list(mgr2.calls)
        pump(root, 2)          # 让 after_idle 把锁解开
        dlg2._on_return()
        _three = list(mgr2.calls)
    except Exception as ex:
        _two, _three = ["异常:%r" % (ex,)], []
    rec("同一轮连按两次只触发一次", len(_two) == 1, _two)
    rec("解锁后再按一次能触发（锁不会永久卡死）", len(_three) == 2, _three)

    # ------------------------------------------------------ [4] 切换状态
    print("\n[4] 切到失败态后焦点跟着换到新的主按钮")
    mgr2.calls[:] = []
    try:
        dlg2.show_failed("下载校验失败：签名不匹配。", retry=True)
        pump(root, 3)
    except Exception as ex:
        print("    ~ show_failed 异常：%r" % (ex,))
    _pb2 = _primary_of(dlg2.win)
    rec("失败态也有主按钮", _pb2 is not None,
        _pb2.cget("text") if _pb2 is not None else None)
    _fg2 = _focus_of(dlg2.win)
    _pb2_path = _widget_path(_pb2) if _pb2 is not None else ""
    rec("失败态焦点在新主按钮上（不是上一态那颗已销毁的）",
        bool(_pb2_path) and _fg2 == _pb2_path,
        "焦点=%r 主按钮=%r" % (_fg2, _pb2_path))
    rec("失败态焦点不在 Toplevel 自身",
        bool(_fg2) and _fg2 != str(dlg2.win), "焦点=%r" % (_fg2,))

    # ------------------------------------------------------ [5] 无主按钮态
    print("\n[5] 无主按钮的态（下载中）：回车无副作用、不留悬空引用")
    mgr3 = _FakeMgr(fake_app)
    dlg3 = U.UpdateDialog(mgr3)
    mgr3.dialog = dlg3
    pump(root, 3)
    # ⚠ 2026-12-25：**必须先进入一个"有主按钮"的态**，再切到下载中。
    # 第一版我直接对一个新建窗口调 show_progress，于是窗口上从来就没绑过
    # <Return>，「切到无主按钮态时该解绑」这条注入根本无法被观测到
    # （不解绑的注入也报全绿）。要让"解绑"成为可观测行为，必须先绑上。
    try:
        mgr3._manifest = dict(mgr._manifest)
        dlg3.show_available(mgr3._manifest)
        pump(root, 3)
    except Exception as ex:
        print("    ~ 预备态 show_available 异常：%r" % (ex,))
    _bound_before = bool(dlg3.win.bind("<Return>"))
    rec("预备：有主按钮时窗口确实绑了 <Return>（否则下面的解绑没意义）",
        _bound_before, "bound=%s" % _bound_before)
    try:
        dlg3.show_progress("downloading", 1024, 4096)
        pump(root, 3)
    except Exception as ex:
        print("    ~ show_progress 异常：%r" % (ex,))
    _pb3 = _primary_of(dlg3.win)
    rec("下载中没有 primary 按钮（该态 buttons 为空/只有取消）",
        _pb3 is None, _pb3.cget("text") if _pb3 is not None else "无")
    mgr3.calls[:] = []
    try:
        dlg3._on_return()
        pump(root, 2)
        _ret = list(mgr3.calls)
    except Exception as ex:
        _ret = ["异常:%r" % (ex,)]
    # 允许 cancel_download 被显式调用（那是用户点取消），但《回车》不该触发它
    rec("无主按钮时回车不触发任何动作", _ret == [], _ret)
    rec("_primary_btn 为 None（不指向已销毁控件）",
        getattr(dlg3, "_primary_btn", "缺失") is None,
        getattr(dlg3, "_primary_btn", "缺失"))
    # `_on_return` 里的 `if b is None: return "break"` 已经兜住了行为，
    # 所以上面那条"不触发动作"在**不解绑**的注入下也照样绿（实测踩到）。
    # 这里把「无主按钮时就该把绑定摘掉」本身也钉住——它是可观测的状态，
    # 不摘掉意味着窗口一直攥着一个指向已销毁按钮的回调，将来改判据就可能重新触发。
    _ret_bound = ""
    try:
        _ret_bound = str(dlg3.win.bind("<Return>") or "")
    except Exception:
        pass
    rec("无主按钮的态已把窗口级 <Return> 解绑", not _ret_bound,
        repr(_ret_bound)[:60])

    # ------------------------------------------------------ [6] Esc 语义
    print("\n[6] 强制态下 Esc 不关窗（U04 未破坏 F0 语义）")
    mgr4 = _FakeMgr(fake_app, mandatory=True)
    dlg4 = U.UpdateDialog(mgr4)
    mgr4.dialog = dlg4
    pump(root, 3)
    mgr4._manifest = dict(mgr._manifest)
    try:
        dlg4.show_available(mgr4._manifest)
        pump(root, 3)
    except Exception as ex:
        print("    ~ 强制态 show_available 异常：%r" % (ex,))
    _exists_before = dlg4.exists()
    try:
        dlg4._on_close()
        pump(root, 2)
    except Exception as ex:
        print("    ~ _on_close 异常：%r" % (ex,))
    rec("强制态 _on_close 不销毁窗口（F0：不放人）",
        _exists_before and dlg4.exists(),
        "before=%s after=%s" % (_exists_before, dlg4.exists()))
    # 强制态主按钮焦点也应在
    _pb4 = _primary_of(dlg4.win)
    rec("强制态主按钮是「立即更新」",
        _pb4 is not None and str(_pb4.cget("text")) == "立即更新",
        _pb4.cget("text") if _pb4 is not None else None)

    for d in (dlg, dlg2, dlg3, dlg4):
        try:
            d.close()
        except Exception:
            pass
    try:
        root.destroy()
    except Exception:
        pass

    print("\n" + "=" * 78)
    if _FAIL:
        print("结果：失败 %d 项：%s" % (len(_FAIL), "；".join(_FAIL)))
        return 1
    print("全部通过（%d 项）" % _PASS[0])
    return 0


if __name__ == "__main__":
    sys.exit(main())
