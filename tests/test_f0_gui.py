# -*- coding: utf-8 -*-
"""F0 强制更新弹窗的真机 GUI 验收（会开窗口，屏幕上会闪一下）。

校验的是「真实渲染出来的按钮」而非逻辑桩：
- 强制态 available 只有「立即更新」「退出程序」，且没有「取消」「稍后再说」；
- X（WM_DELETE_WINDOW）与 Esc 都关不掉弹窗；
- 普通态仍可关闭，且不再出现两个等价的退出按钮；
- 下载中取消下载后回到强制提示。

跑法：py -3.12 tests\\test_f0_gui.py
"""
import os
import sys
import tempfile
import tkinter as tk

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "src"))

_TMP_ROOT = tempfile.mkdtemp(prefix="f0gui-")
_TMP_CFG = os.path.join(_TMP_ROOT, "config")
os.makedirs(_TMP_CFG, exist_ok=True)

import main as M                                # noqa: E402
from wengao.infra import gw_update as U         # noqa: E402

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


def btn_texts(dlg):
    """从弹窗底部按钮栏读出实际渲染的文字（左→右）。"""
    out = []
    for w in dlg.body.winfo_children():
        if isinstance(w, tk.Frame) and getattr(w, "_is_bottom", False) is False:
            pass
    # 底部栏是 body 里第一个 pack(side="bottom") 的 Frame
    for w in dlg.body.pack_slaves():
        if isinstance(w, tk.Frame) and w.pack_info().get("side") == "bottom":
            kids = [c for c in w.pack_slaves()]
            # 按 pack 的 side=right 逆序还原成视觉左→右
            rights = [c for c in kids if c.pack_info().get("side") == "right"]
            for c in reversed(rights):
                try:
                    out.append(c.cget("text"))
                except Exception:
                    pass
            break
    return out


def has_label(dlg):
    """标题行里是否出现「强制更新」徽标。"""
    for w in dlg.body.pack_slaves():
        if isinstance(w, tk.Frame):
            for c in w.pack_slaves():
                try:
                    if "强制更新" in str(c.cget("text")):
                        return True
                except Exception:
                    pass
    return False


def alive(win):
    try:
        return bool(win.winfo_exists())
    except Exception:
        return False


def main():
    root = tk.Tk()
    app = M.App(root)
    root.update()

    mgr = U.UpdateManager(
        app,
        log=lambda msg, lvl="dim": None,
        notify=lambda text, kind="info": None)
    app.update_mgr = mgr

    path = U._required_file()
    if os.path.isfile(path):
        os.remove(path)

    # -------------------------------------------------- 普通更新
    print("[1] 普通更新（mandatory=False）")
    mgr._manifest = {"version": "4.1.10", "mandatory": False, "size": 1024 * 1024,
                     "notes": "· 修了一处排版问题\n· 优化导出速度"}
    dlg = mgr._ensure_dialog()
    dlg.show_available(mgr._manifest)
    root.update()
    texts = btn_texts(dlg)
    ok("普通态按钮 = 立即更新 + 稍后再说", texts == ["立即更新", "稍后再说"], texts)
    ok("普通态无「取消」", "取消" not in texts, texts)
    ok("普通态无强制徽标", not has_label(dlg))

    dlg._on_close()
    root.update()
    ok("普通态 X 能关窗", not alive(dlg.win))

    # -------------------------------------------------- 强制更新
    print("[2] 强制更新（mandatory=True / 有缓存）")
    mgr._save_required("4.2.0", "4.2.0")
    ok("已进入强制态", mgr.is_mandatory())

    mgr._manifest = {"version": "4.2.0", "mandatory": True, "min_version": "4.2.0",
                     "size": 2 * 1024 * 1024,
                     "notes": "· 必须升级\n· 新的版式引擎"}
    dlg = mgr._ensure_dialog()
    dlg.show_available(mgr._manifest)
    root.update()
    texts = btn_texts(dlg)
    ok("强制态按钮 = 立即更新 + 退出程序", texts == ["立即更新", "退出程序"], texts)
    ok("强制态无「取消」", "取消" not in texts, texts)
    ok("强制态无「稍后再说」", "稍后再说" not in texts, texts)
    ok("强制态显示「强制更新」徽标", has_label(dlg))

    # X 关不掉
    dlg._on_close()
    root.update()
    ok("强制态 X 关不掉窗", alive(dlg.win))
    ok("强制态 X 后 mgr.dialog 仍在", mgr.dialog is dlg)

    # Esc 关不掉（走 Tk 真实事件分发）
    try:
        dlg.win.event_generate("<Escape>")
        root.update()
    except Exception as ex:
        ok("Esc 事件可生成", False, str(ex))
    ok("强制态 Esc 关不掉窗", alive(dlg.win))

    # 关闭按钮也不在
    ok("强制态无「关闭」", "关闭" not in btn_texts(dlg))

    # 检查中无按钮
    dlg.show_checking(forced=True)
    root.update()
    ok("强制 checking 无任何按钮", btn_texts(dlg) == [], btn_texts(dlg))

    # 下载中只有取消下载
    dlg.show_progress("downloading", 30, 100)
    root.update()
    texts = btn_texts(dlg)
    ok("强制下载中只有取消下载", texts == ["取消下载"], texts)

    # 取消下载 → 回强制提示
    mgr.state = "downloading"
    dlg.show_cancelled()
    root.update()
    texts = btn_texts(dlg)
    ok("取消下载后回强制提示", texts == ["立即更新", "退出程序"], texts)
    ok("取消后仍关不掉", (dlg._on_close(), alive(dlg.win))[1])

    # 失败态
    dlg.show_failed("网络断了", retry=True)
    root.update()
    texts = btn_texts(dlg)
    ok("强制失败 = 重试 + 退出程序", texts == ["重试", "退出程序"], texts)
    ok("强制失败无「关闭」", "关闭" not in texts, texts)

    # 稿件守卫
    dlg.show_blocked("列表里还有 1 份稿件没有导出。")
    root.update()
    texts = btn_texts(dlg)
    ok("强制守卫 = 返回导出 + 退出程序", texts == ["返回导出稿件", "退出程序"], texts)

    # -------------------------------------------------- 恢复普通
    print("[3] 追平版本后恢复普通语义")
    mgr._clear_required()
    # 真实流程里 check() 开头会把 _manifest 置空，这里对齐
    mgr._manifest = None
    ok("清缓存后不再是强制态", not mgr.is_mandatory())
    mgr._manifest = {"version": "4.2.0", "mandatory": False}
    dlg.show_available(mgr._manifest)
    root.update()
    texts = btn_texts(dlg)
    ok("恢复后可稍后再说", texts == ["立即更新", "稍后再说"], texts)
    ok("恢复后无强制徽标", not has_label(dlg))
    dlg._on_close()
    root.update()
    ok("恢复后 X 能关窗", not alive(dlg.win))

    # -------------------------------------------------- 退出程序
    print("[4] 「退出程序」干净退出")
    mgr._save_required("4.2.0", "4.2.0")
    mgr._manifest = {"version": "4.2.0", "mandatory": True, "min_version": "4.2.0"}
    dlg = mgr._ensure_dialog()
    dlg.show_available(mgr._manifest)
    root.update()
    stopped = []
    app.stop_polling = lambda: stopped.append(1)
    app.save_settings = lambda: stopped.append(2)
    try:
        mgr.quit_app()
    except tk.TclError:
        pass        # root 已销毁，正常
    ok("退出时保存设置并停轮询", sorted(stopped) == [1, 2], stopped)
    ok("退出不清除强制缓存（重启仍拦）", os.path.isfile(U._required_file()))

    print("")
    if FAILS:
        print("失败 %d 项：" % len(FAILS))
        for n in FAILS:
            print("  - %s" % n)
        return 1
    print("全部通过（%d 项）" % OKS)
    return 0


if __name__ == "__main__":
    sys.exit(main())
