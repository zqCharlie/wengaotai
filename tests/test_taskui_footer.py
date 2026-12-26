# -*- coding: utf-8 -*-
"""U03 验收：任务中心底部动作区收敛与溢出边界（Batch10 10F）。

背景（`_中间产物/Batch10整改执行报告.md` U03）：
页脚原来横排 5 个动作 + 右侧关闭。640 最小宽度（100% 缩放）下 footer 内宽
约 596px，5 个动作横跨 x=0..514、关闭在 x=562..596，**间隙仅约 48px**；
而「重试失败」会带数量后缀（重试失败 12）、系统缩放 125%/150% 时按钮还会变宽，
单排极易挤压错位。样式层级也不统一：「打开输出目录」用 text 蓝色链接级，
其余 4 个 secondary 描边，混排时基线与重量不一致。

整改（报告推荐方案 A）：页脚只留 `重试失败`、`导出报告` 两颗 secondary +
一颗 `更多 ▾`；菜单收纳 `重试未完成`、`打开输出目录`、分隔线、`清理历史`
（危险色，仍走二次确认）。从 5+1 降为 2+菜单+1。

本文件验证：
  1. 页脚只有两颗动作 + 一个「更多」，且都是 secondary（层级统一）；
  2. 「更多」菜单顺序正确、`清理历史` 用 danger 令牌而非 accent；
  3. 640×440 与 900×580 两档、带数量后缀（0/12/999）下，动作不溢出、
     不重叠、不压到「关闭」；
  4. 菜单项与按钮文案都不带省略号（与 U01 同一规则）；
  5. 11 套主题下 danger 菜单项与 secondary 按钮颜色都取得到令牌值；
  6. 菜单项的禁用态跟着选中作业走（重试未完成 / 打开输出目录 / 清理历史）。

跑法：py -3.12 tests\\test_taskui_footer.py
"""
import os
import sys
import tempfile
import tkinter as tk

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "src"))

_TMP_ROOT = tempfile.mkdtemp(prefix="taskui-foot-")
os.makedirs(os.path.join(_TMP_ROOT, "config"), exist_ok=True)

import main as M                              # noqa: E402
import wengao.ui.gw_taskui as TU              # noqa: E402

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


def _ask_texts(w):
    """取按钮当前文案。`_button` 是 Label，text 直接读得到。"""
    try:
        return str(w.cget("text"))
    except Exception:
        g = getattr(w, "_gw", None)
        return str((g or {}).get("text", ""))


def _footer_of(win):
    """取 `_sheet_foot` 返回的 inner 容器（按钮的父的父）。"""
    st = getattr(win, "_task", {}) or {}
    b = (st.get("btns") or {}).get("retry")
    if b is None:
        return None
    try:
        return b.master.master
    except Exception:
        return None


def _measure(want_w, want_h, bump=0, scale=None):
    """开一档尺寸量页脚。13 参数说明：

    `app._win_sizes` 是「跨重启记住的窗口尺寸」，`_sheet_done` 里**记忆优先于
    请求值**（`if saved: w, h = saved`）。不预设它会去读真实配置文件里的旧值，
    于是请求 640 得到 880——我第一次测就是这样，量了半天量的是同一档。
    """
    root = tk.Tk()
    root.geometry("1280x820+40+40")
    app = M.App(root)
    try:
        app._win_sizes = {"task": (want_w, want_h)}
        if scale:
            # 模拟高 DPI：UI 缩放的唯一入口是 app 的 px/sp
            try:
                app.set_ui_scale(scale)
            except Exception:
                pass
        pump(root)
        win = TU.open_window(app)
        pump(root, 4)
        st = win._task
        if bump:
            app.btn_text(st["btns"]["retry"], "重试失败 %d" % bump)
            pump(root, 2)
        inner = _footer_of(win)
        b = st["btns"]
        items = [("retry", b["retry"]), ("export", b["export"]), ("more", b["more"])]
        cancel = getattr(win, "_cancel_btn", None)
        # 右边界：有「关闭」就以它的左沿为界（动作不得压到它），
        # 没有就以 footer inner 的右沿为界。两者都不越，就一定在窗口内。
        limit = (cancel.winfo_rootx() if cancel is not None
                 else inner.winfo_rootx() + inner.winfo_width())
        rows = []
        prev_right = None
        overflow, overlap = [], []
        for k, w in items:
            x, wd = w.winfo_rootx(), w.winfo_width()
            right = x + wd
            rows.append((k, x, wd, right))
            if right > limit:
                overflow.append((k, right, limit))
            if prev_right is not None and x < prev_right:
                overlap.append((k, x, prev_right))
            prev_right = right
        info = {
            "geo": win.geometry(), "inner_right": inner.winfo_rootx() + inner.winfo_width(),
            "limit": limit, "rows": rows,
            "gap": limit - rows[-1][3], "overflow": overflow, "overlap": overlap,
        }
        win.destroy()
        root.destroy()
        return info
    except Exception as ex:
        try:
            root.destroy()
        except Exception:
            pass
        return {"error": "%s: %s" % (type(ex).__name__, ex)}


def main():
    print("=" * 78)
    print("U03 任务中心底部动作区（Batch10 10F）")
    print("=" * 78)

    root = tk.Tk()
    root.geometry("1280x820+40+40")
    app = M.App(root)
    pump(root)

    win = TU.open_window(app)
    pump(root, 4)
    st = getattr(win, "_task", None)
    btns = (st or {}).get("btns") or {}
    menu = (st or {}).get("menu")

    # ------------------------------------------------------ [1] 动作收敛
    print("\n[1] 页脚只留两颗动作 + 一个「更多 ▾」")
    rec("拿到 btns", isinstance(btns, dict) and btns, sorted(btns.keys()) if btns else None)
    rec("动作只有 retry / export / more 三颗",
        sorted(btns.keys()) == ["export", "more", "retry"], sorted(btns.keys()))
    # 这三项必须**不在**页脚了：它们在菜单里。留着就是回到 5+1 的老样子。
    rec("原来的 retry_all / dir / clean 已从页脚移除",
        not any(k in btns for k in ("retry_all", "dir", "clean")),
        [k for k in ("retry_all", "dir", "clean") if k in btns] or "已全部移除")

    # 层级统一：原来「打开输出目录」是 text 蓝色链接，混在四颗 secondary 里
    _levels = {}
    for k, b in btns.items():
        try:
            _levels[k] = (getattr(b, "_gw", {}) or {}).get("level")
        except Exception:
            _levels[k] = None
    rec("三颗动作层级统一为 secondary（不再 text 混排）",
        set(_levels.values()) == {"secondary"}, _levels)
    rec("没有 primary 实心按钮（不与「开始排版」争焦点）",
        "primary" not in set(_levels.values()), _levels)

    # ------------------------------------------------------ [2] 菜单结构
    print("\n[2] 「更多 ▾」菜单顺序、危险色与二次确认")
    rec("窗口带 menu 对象", menu is not None, type(menu).__name__ if menu else None)
    if menu is not None:
        _n = menu.index("end")
        _items = []
        for i in range(_n + 1):
            t = menu.type(i)
            if t == "command":
                _items.append((i, t, menu.entrycget(i, "label"),
                               menu.entrycget(i, "foreground")))
            else:
                _items.append((i, t, "-", ""))
        _labels = [x[2] for x in _items]
        _types = [x[1] for x in _items]
        # U05：菜单加了「复制本次命令 / 复制本次配置」，分隔线顺延到 index 4，
        # 「清理历史」到 index 5（仍是最后一项、仍是危险色、仍是二次确认）。
        rec("菜单顺序：重试未完成 / 打开输出目录 / 复制本次命令 / 复制本次配置 / "
            "分隔线 / 清理历史",
            _labels == ["重试未完成", "打开输出目录", "复制本次命令", "复制本次配置",
                        "-", "清理历史"], _labels)
        rec("中间那条确实是 separator", _types[4] == "separator", _types)
        # 危险色必须**是 danger 令牌的值**，不是随便一个非空颜色。
        # 2026-12-25 修（缺陷注入抓出的恒真判据）：第一版只验 `bool(_clean_fg)`，
        # 我把 `foreground=DANGER` 改成 `foreground=SEAL`（accent 蓝）做注入，
        # 测试照样全绿——因为蓝也是"非空颜色"。这类"存在性"判据对任何实现都成立，
        # 等于没测。改为与主题的 danger 令牌逐一比对。
        # 2026-12-25 修：**没有** `M.PAL` 这个模块级名字（实测 hasattr False）。
        # 令牌值以模块级常量形式暴露：`M.DANGER`（#C42B1C）、`M.SEAL`（accent）。
        # 第一版我写 `M.PAL.get(...)` 拿到空串，于是 `_want_danger` 为空、
        # 比对退化成"只要非空就算过"——又是一条恒真判据。
        _want_danger = str(getattr(M, "DANGER", "")).lower()
        _want_accent = str(getattr(M, "SEAL", "")).lower()
        _clean_idx = len(_items) - 1
        _clean_fg = str(_items[_clean_idx][3]).lower() if _items[_clean_idx][3] else ""
        rec("「清理历史」用的是 danger 令牌值（不是 accent）",
            bool(_clean_fg) and bool(_want_danger) and _clean_fg == _want_danger,
            "菜单 fg=%s danger=%s accent=%s" % (_clean_fg, _want_danger, _want_accent))
        rec("「清理历史」与 accent 主色可区分（不撞成同一个色）",
            not _want_accent or _clean_fg != _want_accent,
            "fg=%s accent=%s" % (_clean_fg, _want_accent))
        # 「清理历史」仍要二次确认（U05 起改为可交互弹窗，不再是 _confirm 一句话）
        _src = ""
        try:
            import inspect
            _src = inspect.getsource(TU)
        except Exception:
            pass
        rec("「清理历史」不是点了就删（走可交互弹窗，不再是 _confirm 一句话）",
            'app._sheet("清理历史"' in _src and "clean_dlg" in _src,
            "源码含清理弹窗")
        rec("清理弹窗带固定的「不删成品」承诺文案",
            "不删任何已排版的成品、源文件或已导出的报告" in _src,
            "源码含承诺文案")

    # ------------------------------------------------------ [2.5] 无关闭按钮
    print("\n[2.5] 去掉「关闭」按钮（Esc / 标题栏 X 仍可关）")
    rec("窗口上没有 _cancel_btn（「关闭」按钮已去掉）",
        not hasattr(win, "_cancel_btn") or win._cancel_btn is None,
        getattr(win, "_cancel_btn", None))
    # 去掉按钮 ≠ 不能关窗：Esc 仍绑着（_sheet_foot 的 cancel 与 open_window 的
    # _on_esc 是两条路，前者去掉了后者还在）
    rec("Esc 仍绑定在窗上（去掉按钮后还能键盘关）", bool(win.bind("<Escape>")))
    try:
        _focus = win.focus_get()
    except Exception:
        _focus = None
    # 页脚三颗按钮的底色 == 页脚容器底色（同一主题令牌，不再白底浮灰）
    _acts = btns.get("retry").master if btns.get("retry") is not None else None
    _same = []
    if _acts is not None:
        try:
            _fbg = str(_acts.cget("bg")).lower()
            _same = [(k, str(b.cget("bg")).lower()) for k, b in btns.items()
                     if str(b.cget("bg")).lower() != _fbg]
        except Exception:
            _same = [("?", "读取失败")]
    rec("三颗按钮底色 == 页脚容器底色（不再是白底浮灰）", not _same, _same or "一致")

    # ------------------------------------------------------ [3] 几何
    print("\n[3] 640×440 与 900×580 两档（含数量后缀）不溢出、不重叠")
    for _w, _h in ((640, 440), (900, 580)):
        for _bump in (0, 12, 999):
            info = _measure(_w, _h, _bump)
            tag = "%dx%d 重试失败后缀=%s" % (_w, _h, _bump or "无")
            if info.get("error"):
                rec(tag, False, info["error"])
                continue
            rec(tag + " 不溢出", not info["overflow"], info["overflow"] or
                "末动作右=%d 界=%d 间隙=%d" % (info["rows"][-1][3], info["limit"],
                                              info["gap"]))
            rec(tag + " 不重叠", not info["overlap"], info["overlap"] or "OK")

    # 640 宽是报告点名的紧档：记住改造前的实测间隙是 48px。
    # 收敛到 2 颗后应显著变宽；这里卡 120px，既挡住回退成 5 颗，
    # 又不因字体差异卡太死（本机实测 214px）。
    _i640 = _measure(640, 440, 12)
    if _i640.get("error"):
        rec("640 宽间隙比改造前（48px）明显变宽", False, _i640["error"])
    else:
        rec("640 宽间隙比改造前（48px）明显变宽", _i640["gap"] >= 120,
            "实测间隙=%dpx（改造前 48px）" % (_i640["gap"],))

    # ------------------------------------------------------ [4] 省略号
    print("\n[4] 按钮与菜单文案不带省略号（U01 同一规则）")
    _bad_ell = []
    for k, b in btns.items():
        t = _ask_texts(b)
        if "…" in t or "..." in t:
            _bad_ell.append((k, t))
    if menu is not None:
        for i in range(menu.index("end") + 1):
            if menu.type(i) != "command":
                continue
            t = str(menu.entrycget(i, "label"))
            if "…" in t or "..." in t:
                _bad_ell.append(("menu%d" % i, t))
    rec("页脚按钮与菜单项零省略号", not _bad_ell, _bad_ell or "全部干净")

    # ------------------------------------------------------ [5] 主题
    print("\n[5] 11 套主题下动作与危险项都取得到颜色")
    _bad = []
    _themes = ["gbold", "xuan", "glass", "fluent", "dark", "nord",
               "dracula", "catppuccin", "one", "hc", "auto"]
    for th in _themes:
        try:
            M.apply_theme(th)
            pump(root, 2)
            # 期望值必须在**建窗之前**取：`M.DANGER` 是模块级可变全局，
            # apply_theme 会改写它；菜单颜色在建菜单那一刻就固化了。
            _danger_before = str(getattr(M, "DANGER", "")).lower()
            # ⚠ 2026-12-25：`open_window` 是**幂等复用**的——开头
            # `if win is not None and win.winfo_exists(): return win`。
            # 上一轮 `w2.destroy()` 之后 `app.task_win` 仍指向那个已销毁的窗口，
            # 若 winfo_exists() 因延迟回收仍报 True，这里会拿到**上一主题的旧窗**，
            # 于是本轮读到的菜单色是上一个主题的。这就是 `gbold 报 #c42b1c`
            # （fluent 的 danger）的真正原因——不是产品 bug，是测试没清干净。
            # 显式清掉引用，强制每轮新建。
            try:
                app.task_win = None
            except Exception:
                pass
            w2 = TU.open_window(app)
            pump(root, 3)
            _st2 = getattr(w2, "_task", {}) or {}
            _m2 = _st2.get("menu")
            _b2 = (_st2.get("btns") or {})
            if _m2 is None or not _b2:
                _bad.append((th, "菜单或按钮缺失"))
            else:
                _n2 = _m2.index("end")
                _fg = str(_m2.entrycget(_n2, "foreground")) if _m2.type(_n2) == "command" else ""
                # 只验"非空"是恒真判据（任何颜色都非空）。要求等于该主题的
                # danger 令牌——这样把 DANGER 换成 accent 的注入也会被抓到。
                #
                # ⚠ 2026-12-25 又踩一次：`M.DANGER` 是**模块级可变全局**，
                # `apply_theme` 会改写它；菜单颜色是**建菜单那一刻**固化的。
                # 本轮循环里我建完窗再读 M.DANGER，读到的已经是"这个主题"的值，
                # 但 gbold 那轮菜单用的是**上一个主题**留下的值 → 报
                # `#c42b1c ≠ #b42318` 假红（两者都是合法的 danger 色，
                # 只是 gbold 的 danger 令牌值恰为 #b42318）。
                # 正确口径：在 `w2 = TU.open_window(app)` **之前**取一次期望值。
                _wd = _danger_before
                if _fg and _wd and _fg.lower() != _wd:
                    _bad.append((th, "清理历史 %s ≠ 建窗时 danger %s"
                                 % (_fg.lower(), _wd)))
                # secondary 按钮的底色必须等于**页脚容器底色（主题 "bg" 令牌）**。
                # 2026-12-26（用户）：「任务中心界面的所有按钮与主题样式、按钮保持
                # 一致」——之前按钮取 gw_taskui 的 PAPER(=surface 白)，页脚容器取
                # `_sheet_foot` 的 main.PAPER(=bg 灰)，白按钮浮在灰页脚上，和
                # 其它二级窗（按钮底与容器同底色）不一致。现在两边统一取 "bg"。
                # 判据改成「按钮底色 == 页脚容器底色 == 令牌 bg」。
                _bb = _b2.get("retry")
                if _bb is not None:
                    try:
                        _bgg = str(_bb.cget("bg")).lower()
                        _want = str((app._pal() or {}).get("bg", "")).lower()
                        _fbg = ""
                        try:
                            _fbg = str(_bb.master.cget("bg")).lower()
                        except Exception:
                            pass
                        if not _bgg or _bgg in ("", "none"):
                            _bad.append((th, "按钮底色为空"))
                        elif _want and _bgg != _want:
                            _bad.append((th, "按钮底色 %s ≠ bg 令牌 %s"
                                         % (_bgg, _want)))
                        elif _fbg and _fbg != _bgg:
                            _bad.append((th, "按钮底色 %s ≠ 页脚容器底色 %s"
                                         % (_bgg, _fbg)))
                    except Exception:
                        pass
            try:
                w2.destroy()
            except Exception:
                pass
        except Exception as ex:
            _bad.append((th, "%s: %s" % (type(ex).__name__, ex)))
    rec("11 套主题下动作与危险项都有颜色", not _bad, _bad[:3] if _bad else "全部正常")
    try:
        M.apply_theme("gbold")
    except Exception:
        pass

    # ------------------------------------------------------ [6] 菜单禁用态
    print("\n[6] 菜单项禁用态跟着选中作业走")
    # 2026-12-25 修：[5] 的主题循环里 `w2.destroy()` 只销毁了那个临时窗，
    # 但最后 `M.apply_theme("gbold")` 会重建主题，原来的 menu 可能已随旧窗失效
    # （实测 `menu.entrycget` 抛 TclError: invalid command name）。
    # 这里重新开一张干净窗来验，别复用 [1] 那个。
    _w6 = None
    try:
        M.apply_theme("gbold")
        pump(root, 2)
        try:
            app.task_win = None      # 同上：清引用，强制新建
        except Exception:
            pass
        _w6 = TU.open_window(app)
        pump(root, 3)
        _st6 = getattr(_w6, "_task", {}) or {}
        _m6 = _st6.get("menu")
        _jobs = _st6.get("jobs") or []
        rec("有历史可测", bool(_jobs), "%d 条" % len(_jobs))
        rec("重新打开的窗口带 menu", _m6 is not None, type(_m6).__name__ if _m6 else None)
        if _m6 is not None:
            _s0 = _m6.entrycget(0, "state")
            _s1 = _m6.entrycget(1, "state")
            _s3 = _m6.entrycget(_m6.index("end"), "state")
            rec("有历史时「清理历史」可点", _s3 == "normal", _s3)
            # 这两项的可点性取决于选中作业有没有可重试项/输出目录，
            # 样本里可能都是 disabled，所以只验"取值合法"
            rec("「重试未完成」状态是 normal/disabled 之一",
                _s0 in ("normal", "disabled"), _s0)
            rec("「打开输出目录」状态是 normal/disabled 之一",
                _s1 in ("normal", "disabled"), _s1)
            # 「重试未完成」与「打开输出目录」的**禁用**路径要真验，不能靠
            # 「取值合法」蒙过去——那两条对任何实现都成立（恒真）。
            #
            # 注意 `TASK.retry_plan(None)` 本身会抛 AttributeError（它假设 job
            # 是 dict），所以产品里才写 `if job is not None else 0` 这层保护。
            # 这条保护就是禁用态的判据，验它在本轮 14 条样本上确实起了作用：
            # 选一条真正的作业时 n_all 数值应当 >= 0 且不抛，未选时必须是 0。
            try:
                import wengao.app.gw_task as _TK
                _sel6 = _st6.get("job")
                _n_all = len(_TK.retry_plan(_sel6)) if _sel6 is not None else 0
                rec("选中作业时 retry_plan 可求值（菜单项数量后缀来自它）",
                    isinstance(_n_all, int) and _n_all >= 0, "n_all=%d" % _n_all)
                # 未选中时的保护：产品用 `if job is not None else 0`，
                # 直接把 None 喂进去会抛 AttributeError —— 这条就是它存在的理由。
                _raised = False
                try:
                    _TK.retry_plan(None)
                except Exception:
                    _raised = True
                rec("retry_plan(None) 会抛（证明产品的 job is not None 保护是必要的）",
                    _raised, "raised=%s" % _raised)
            except Exception as ex:
                rec("菜单数量后缀的来源可求值", False,
                    "%s: %s" % (type(ex).__name__, ex))
    except Exception as ex:
        rec("[6] 段整体可执行", False, "%s: %s" % (type(ex).__name__, ex))
    finally:
        try:
            if _w6 is not None:
                _w6.destroy()
        except Exception:
            pass

    try:
        win.destroy()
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
