# -*- coding: utf-8 -*-
"""2026-12-26 界面整改 ③：规则窗单项编辑弹窗关闭后要能回到「排版规则」窗。

症状（用户原话）：「排版规则点击编辑，跳到具体规则编辑界面，保存或者取消
回不到排版规则界面了」。

根因（实测）：
  · 排版规则窗 `RulesDialog` 是 `tk.Toplevel(app.root)`，`_sheet_done(self)`
    给了它 `grab_set()`（模态）。
  · 点行打开「改 · 纸宽」小窗时，`_sheet()` 用 `tk.Toplevel(self.root)` 建窗，
    **父窗口是主窗，不是规则窗**；`_sheet_done(dlg)` 又 `grab_set()` 把规则窗
    的 grab 顶掉。小窗销毁后 Tk 直接清空全局 grab（不会还给规则窗），Windows
    把激活还给 owner `root` → 主窗盖住规则窗。`WindowFromPoint` 实测：小窗开着
    时命中的是「改 · 纸宽」，关掉后命中的是「文稿台 · 公文排版」而不是规则窗。

修法（两层，缺一不可）：
  1. `_sheet(..., parent=self)`：让弹窗以规则窗为 owner（`transient` 也挂它），
     z-order 天然跟着规则窗走；
  2. `app._child_guard(self, dlg)`：弹窗销毁（保存/恢复国标/取消/Esc/× 五条路）
     后把 grab + 焦点 + 置顶还给规则窗。

同样修了 `_confirm(...)` 的 parent（「直接改配置文件」「恢复出厂」两个确认框）。

本文件验证：
  1. 编辑小窗的 master / transient 是规则窗（不是 root）；
  2. 五条关闭路径（保存 / 恢复国标 / Esc / × / 直接 destroy）之后：
     `WindowFromPoint(规则窗中心)` 命中的标题仍是「排版规则」，grab 回到规则窗；
  3. 确认框同样挂在规则窗下，取消/确定后仍回到规则窗；
  4. 静态闸门：`_sheet(` 带 `parent=`、`_confirm(` 带 `parent=self`、
     `_edit` 里 `_child_guard`。

跑法：py -3.12 tests\\test_rules_edit_return.py
"""
import ctypes
import os
import sys
import tkinter as tk
from ctypes import wintypes

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "src"))

import main as M                              # noqa: E402

FAILED = []


def rec(name, ok, detail=""):
    if not ok:
        FAILED.append(name)
    print("  [%s] %s%s" % ("PASS" if ok else "FAIL", name,
                           ("  " + str(detail)) if detail else ""))


def pump(root, n=5):
    for _ in range(n):
        root.update()
        root.update_idletasks()


_USER32 = ctypes.windll.user32 if os.name == "nt" else None


class _POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


def _find_toplevel(root, title_prefix, skip=()):
    """按标题找弹窗——**不依赖它挂在谁下面**：父窗口改回 root 时也找得到，
    这样 z-order 断言才是真的在测 z-order，而不是「找不到弹窗」。</summary>"""
    out = []

    def walk(w):
        for c in w.winfo_children():
            if isinstance(c, tk.Toplevel) and c not in skip:
                try:
                    if str(c.title()).startswith(title_prefix):
                        out.append(c)
                except Exception:
                    pass
            walk(c)
    walk(root)
    return out


def _title_at(x, y):
    """屏幕坐标点命中的顶层窗标题（非 Windows 返回 None，断言跳过）。"""
    if _USER32 is None:
        return None
    hwnd = _USER32.WindowFromPoint(_POINT(int(x), int(y)))
    if not hwnd:
        return ""
    root_hwnd = _USER32.GetAncestor(hwnd, 2)      # GA_ROOT
    buf = ctypes.create_unicode_buffer(512)
    _USER32.GetWindowTextW(root_hwnd, buf, 512)
    return buf.value


def main():
    print("=" * 78)
    print("规则窗单项编辑：关闭后回到「排版规则」（2026-12-26）")
    print("=" * 78)

    # ------------------------------------------------------------ 静态闸门
    print("\n[1] 源码闸门")
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(here, "src", "main.py"), "r", encoding="utf-8") as f:
        src = f.read()
    rec("_sheet 支持 parent 参数", "def _sheet(self, title, w=None, h=None, resizable=False, remember=None,"
        in src and "parent=None):" in src)
    rec("_sheet 用 parent 当父窗口（不是写死 self.root）",
        "tk.Toplevel(parent or self.root" in src
        and "win.transient(parent or self.root)" in src)
    rec("_confirm 支持 parent", "def _confirm(self, title, body, ok_text=\"确定\", danger=False, on_ok=None, note=\"\","
        in src and "parent=None):" in src)
    rec("_edit 的弹窗以规则窗为父", '_sheet("改 · " + label, w=400, parent=self)' in src)
    rec("_edit 挂了销毁回收（_child_guard）", "self.app._child_guard(self, dlg)" in src)
    rec("两个确认框都传了 parent=self",
        src.count("on_ok=self._edit_config_file, parent=self)") == 1
        and src.count('note="规则文件会重建；已改过的数值不可撤销。", parent=self)') == 1)
    rec("_child_guard 在销毁时恢复 grab + 焦点 + 置顶",
        'dlg.bind("<Destroy>", lambda e: _restore() if e.widget is dlg else None'
        in src and "parent.grab_set()" in src and "parent.lift()" in src)

    # ------------------------------------------------------------ 运行时
    print("\n[2] 运行时：五条关闭路径都回到规则窗")
    root = tk.Tk()
    root.geometry("1200x800+40+40")
    app = M.App(root)
    pump(root, 3)
    rd = M.RulesDialog(app)
    pump(root, 6)
    rec("规则窗已打开", rd.winfo_exists() and rd.title() == "排版规则",
        rd.title())
    cx = rd.winfo_rootx() + rd.winfo_width() // 2
    cy = rd.winfo_rooty() + rd.winfo_height() // 2
    if _USER32 is not None:
        rec("初始命中规则窗", _title_at(cx, cy) == "排版规则", _title_at(cx, cy))

    _path_ok = True
    for mode in ("save", "std", "esc", "x", "destroy"):
        rd._edit("纸宽", "标准.gb9704.paper_w_mm", "mm", 100, 500, "num")
        pump(root, 5)
        _kids = _find_toplevel(root, "改 · ", skip=(rd,))
        dlg = _kids[0] if _kids else None
        if dlg is None:
            rec("路径 %s：编辑弹窗已建出" % mode, False)
            _path_ok = False
            continue
        if mode == "save":
            app._btn_activate(dlg._ok_btn)
        elif mode == "std":
            dlg._extra_btn._gw["cmd"]()
        elif mode == "esc":
            try:
                dlg.focus_force()
                pump(root, 2)
                dlg.event_generate("<Escape>")
            except Exception:
                dlg.destroy()
        elif mode == "x":
            dlg.destroy()
        else:
            dlg.destroy()
        pump(root, 6)
        _t = _title_at(cx, cy)
        _g = root.grab_current()
        _ok = (dlg.winfo_exists() == 0
               and (_USER32 is None or _t == "排版规则")
               and (_g is rd or _USER32 is None))
        if not _ok:
            _path_ok = False
        rec("路径 %-6s 关闭后命中规则窗且 grab 回到规则窗" % mode, _ok,
            "顶层=%r grab=%r dlg存在=%s" % (_t, _g, dlg.winfo_exists()))
    if _USER32 is not None:
        rec("五条路径全部回到「排版规则」（WindowFromPoint）", _path_ok)

    # 确认框（直接改配置文件）挂在规则窗下、取消后仍回到规则窗
    print("\n[3] 确认框也挂在规则窗下")
    rd._open_file()
    pump(root, 5)
    _cw = _find_toplevel(root, "直接改配置文件", skip=(rd,))
    cw = _cw[0] if _cw else None
    rec("「直接改配置文件」确认框已建出", cw is not None,
        cw.title() if cw is not None else None)
    if cw is not None:
        rec("确认框 master 是规则窗（不是主窗）", cw.master is rd, cw.master)
        rec("确认框 transient 是规则窗", str(cw.transient()) == str(rd),
            "%s vs %s" % (cw.transient(), rd))
        try:
            cw._cancel_btn._gw["cmd"]()
        except Exception:
            cw.destroy()
        pump(root, 5)
        _t2 = _title_at(cx, cy)
        rec("取消确认框后命中规则窗、grab 仍回规则窗",
            (_USER32 is None or _t2 == "排版规则") and root.grab_current() is rd,
            "顶层=%r grab=%r" % (_t2, root.grab_current()))

    try:
        rd.destroy()
    except Exception:
        pass
    root.destroy()

    print()
    if FAILED:
        print("结果：失败 %d 项：%s" % (len(FAILED), "；".join(FAILED)))
        return 1
    print("全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
