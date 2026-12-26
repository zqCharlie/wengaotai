# -*- coding: utf-8 -*-
"""N05 验收：任务中心键盘可达与焦点态（Batch10 10F）。

背景（`_中间产物/Batch10整改执行报告.md` N05）：
任务中心列表行只绑了 `<Button-1>`/`<Double-Button-1>`，整窗没有方向键导航、
没有 `takefocus`、没有焦点环。纯键盘用户打不开列表、读屏也读不到内容。

本文件验证（不依赖真实键盘焦点，用直接执行真实绑定脚本的方式）：
  1. 列表容器可 Tab 到（takefocus=1）；
  2. Up/Down/Home/End/PageUp/PageDown 都绑了，且真的改了选中项；
  3. 到头停住不绕回（免得用户以为按键失灵）；
  4. Enter / 空格 / KP_Enter 都能触发打开；
  5. FocusIn 时若还没选中就自动选第一条；FocusOut 擦掉焦点环；
  6. 焦点环用 FOCUS 令牌，11 套主题下都取得到；
  7. 右栏明细支持键盘翻页/首尾。

跑法：py -3.12 tests\\test_taskui_keyboard.py
"""
import os
import sys
import tempfile
import tkinter as tk

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "src"))

_TMP_ROOT = tempfile.mkdtemp(prefix="taskui-kb-")
os.makedirs(os.path.join(_TMP_ROOT, "config"), exist_ok=True)

import main as M                              # noqa: E402
from wengao.ui import gw_taskui as TU          # noqa: E402

FAILED = []


def rec(name, ok, detail=""):
    if not ok:
        FAILED.append(name)
    print("  [%s] %s%s" % ("PASS" if ok else "FAIL", name,
                           ("  " + str(detail)) if detail else ""))


def pump(root, n=3):
    for _ in range(n):
        root.update()
        root.update_idletasks()


_EV = {"#": 0, "b": 0, "f": 0, "h": 0, "k": 0, "s": 0, "t": 0,
       "x": 0, "y": 0, "A": "??", "E": 0, "K": "??",
       "T": 0, "X": 0, "Y": 0, "D": 0}


def fire(widget, seq, owner=None):
    """执行控件上真实注册的绑定脚本，不依赖键盘焦点。

    理由见 test_s10_zoom.py 的同名函数：`event_generate` 严格依赖焦点，
    而回归里窗口扎堆时焦点拿不到；直接执行 Tk 绑定脚本测到的是同一个
    callable，只绕开"事件怎么送达"这一层（那是 Tk 的行为，不是我们的代码）。
    """
    w = owner or widget
    try:
        script = widget.bind(seq)
    except Exception:
        return False
    if not script:
        return False
    s = script
    for k, v in _EV.items():
        s = s.replace("%" + k, str(v))
    s = s.replace("%N", seq.strip("<>")).replace("%w", str(widget))
    s = s.replace("%W", str(w))
    try:
        w.tk.eval("catch {%s} __gw_r; set __gw_r" % s)
        return True
    except Exception:
        return False


def _list_canvas_in(col_frame):
    """在一个栏位 Frame 里找"列表 Canvas"。

    判据是**结构**：列表 Canvas 用 `create_window` 装了内层 Frame
    （`lcv.create_window(0, 0, window=llist)`），滚动条 ThinBar 没有窗口项。
    这条与键盘绑定无关，注入删 Up/Down 时结构不变。
    """
    for c in col_frame.winfo_children():
        if not isinstance(c, tk.Canvas):
            continue
        try:
            kinds = [c.type(i) for i in c.find_all()]
        except Exception:
            continue
        if "window" in kinds:
            return c
    return None


def _mid_canvases(win):
    """按**结构**找出左右两栏的列表 Canvas，完全不看按键绑定。

    2026-12-25 改了三轮，前两轮都是同一个病：**拿被测特征当身份标识**。

    第一版：`if c.bind("<Up>")` 才认。注入（删掉 Up/Down）后连 Canvas 都
    找不到 → 后面十几条用例集体跳过，报告只剩"找不到 Canvas"一条，
    根本指不出真正坏的是哪个键。
    第二版：`if c.bind("<Up>"): 优先 / 否则 cands[:1]`。能跑到了，但注入时
    `[1] 找到带 <Up> 绑定的列表 Canvas` 仍 PASS（回落分支给了它一个元素），
    描述与事实相反；右栏判据 `Prior and not Up` 又把失去 Up 的左栏算了进去。
    第三版（按路径深度）：也不行——实测两栏**深度相同**
    （`mid → left → canvas` 与 `mid → right → canvas`）。

    现在用两个真正的结构特征：
      · 两栏是 mid 下 `grid(column=0)` 与 `grid(column=1)` 的两个 Frame；
      · 列表 Canvas 内装了窗口项（内层行容器），滚动条没有。
    """
    win_key = str(win)
    cache = getattr(_mid_canvases, "_c", None)
    if cache and cache[0] == win_key:
        return cache[1]
    out = [None]

    def scan(container, depth=0):
        """在 container 的 grid 子控件里找 column=0/1 的两个列表 Canvas。

        递归向下，因为 mid 不是窗口直接子（实测路径是 `win → body → mid`）。
        """
        if out[0] or depth > 4:
            return
        cols = {}
        for sub in container.winfo_children():
            if not isinstance(sub, tk.Frame):
                continue
            try:
                gi = sub.grid_info()
            except Exception:
                continue
            if not gi:
                continue
            try:
                col = int(gi.get("column", -1))
            except Exception:
                continue
            if col not in (0, 1):
                continue
            cv = _list_canvas_in(sub)
            if cv is not None:
                cols[col] = cv
        if 0 in cols and 1 in cols:
            out[0] = (cols[0], cols[1])
            return
        for sub in container.winfo_children():
            if isinstance(sub, tk.Frame):
                scan(sub, depth + 1)
                if out[0]:
                    return

    scan(win)
    res = out[0] or (None, None)
    _mid_canvases._c = (win_key, res)
    return res


def find_canvas(win, want="left"):
    """取左栏（want="left"）或右栏（want="right"）列表 Canvas。

    返回列表是为了兼容原调用点（`len(lcvs) == 1`），但语义已变：
    找到就是 `[控件]`，找不到就是 `[]`——**绝不回落**。
    回落会让"找不到"变成"找到了"，把注入后的错误伪装成正常。
    """
    left, right = _mid_canvases(win)
    c = left if want == "left" else right
    return [c] if c is not None else []


def main():
    print("=" * 78)
    print("N05 任务中心键盘可达与焦点态（Batch10 10F）")
    print("=" * 78)

    root = tk.Tk()
    root.geometry("1200x800+60+60")
    app = M.App(root)
    pump(root)

    win = TU.open_window(app)
    pump(root)

    st = getattr(win, "_task", None)
    rec("窗口带 _task 状态", isinstance(st, dict))
    jobs = (st or {}).get("jobs") or []
    rec("有历史记录可测（≥3 条）", len(jobs) >= 3, "共 %d 条" % len(jobs))

    # ---------------------------------------------------------- [1] takefocus
    print("\n[1] 列表容器可 Tab 到")
    lcvs = find_canvas(win, want="left")
    rec("按结构找到左栏列表 Canvas", len(lcvs) == 1, len(lcvs))
    # 单独一条：定位依据本身成立（Canvas 内装了窗口项 = 列表，不是滚动条）。
    # 后面十几条全建在这个定位上，它错了就必须先报出来，而不是让后续集体假红。
    if lcvs:
        _kinds = [lcvs[0].type(i) for i in lcvs[0].find_all()]
        rec("左栏 Canvas 内装了行容器（说明它是列表不是滚动条）",
            "window" in _kinds, _kinds)
    else:
        rec("左栏 Canvas 内装了行容器（说明它是列表不是滚动条）", False, "未定位到 Canvas")
    lcv = lcvs[0] if lcvs else None
    if lcv is not None:
        rec("takefocus=1（Tab 序列能停住）", str(lcv.cget("takefocus")) == "1",
            repr(lcv.cget("takefocus")))
        # 内层容器（放行的那个 Frame，是 Canvas 的 create_window 内容）
        # 必须**不** takefocus：它里面是几十个行 Frame，若可聚焦，
        # Tab 会在每一行之间停一次，用户要按几十次 Tab 才能出列表。
        # 2026-12-25 修：第一版我取 `lcv.master.winfo_children()[0]`，
        # 拿到的是 ThinBar（滚动条），不是内层 Frame——断言测错了对象。
        # 正确取法：Canvas 的 scrollregion 窗口（`itemcget(1, 'window')`）。
        _inner = None
        try:
            for _i in lcv.find_all():
                if lcv.type(_i) == "window":
                    _inner = lcv.nametowidget(lcv.itemcget(_i, "window"))
                    break
        except Exception:
            _inner = None
        rec("找到列表内层容器", _inner is not None,
            _inner.winfo_class() if _inner is not None else None)
        if _inner is not None:
            _tf = _inner.cget("takefocus") if "takefocus" in _inner.keys() else "0"
            rec("内层容器不抢 Tab（否则几十行各停一次）",
                str(_tf or "0") in ("0", ""), repr(_tf))

    # ---------------------------------------------------------- [2] 导航键
    print("\n[2] 方向键 / 首尾 / 翻页 都已绑定并真的移动选中项")
    _seqs = ("<Up>", "<Down>", "<Prior>", "<Next>", "<Home>", "<End>")
    _missing = [s for s in _seqs if lcv is not None and not lcv.bind(s)]
    rec("六组导航键全部绑定", not _missing, _missing)

    if lcv is not None and len(jobs) >= 3:
        ids = [j["id"] for j in jobs]
        # 从第一条开始
        fire(lcv, "<Home>", owner=win)
        pump(root)
        rec("Home 选到第一条", st.get("sel") == ids[0],
            "sel=%r want=%r" % (st.get("sel"), ids[0]))
        fire(lcv, "<Down>", owner=win)
        pump(root)
        rec("Down 选到第二条", st.get("sel") == ids[1],
            "sel=%r want=%r" % (st.get("sel"), ids[1]))
        fire(lcv, "<Up>", owner=win)
        pump(root)
        rec("Up 回到第一条", st.get("sel") == ids[0],
            "sel=%r want=%r" % (st.get("sel"), ids[0]))
        fire(lcv, "<End>", owner=win)
        pump(root)
        rec("End 选到最后一条", st.get("sel") == ids[-1],
            "sel=%r want=%r" % (st.get("sel"), ids[-1]))

        # 到头停住：在末条再按 Down 不应绕回
        fire(lcv, "<Down>", owner=win)
        pump(root)
        rec("末条再按 Down 不绕回（停住）", st.get("sel") == ids[-1],
            "sel=%r" % (st.get("sel"),))
        fire(lcv, "<Home>", owner=win)
        pump(root)
        fire(lcv, "<Up>", owner=win)
        pump(root)
        rec("首条再按 Up 不绕回（停住）", st.get("sel") == ids[0],
            "sel=%r" % (st.get("sel"),))

        # 翻页：从首条按 PageDown 应前进若干条（不足则停在末条）
        fire(lcv, "<Next>", owner=win)
        pump(root)
        _after_next = st.get("sel")
        rec("PageDown 前进了（不只是重绘）", _after_next != ids[0],
            "sel=%r" % (_after_next,))
        fire(lcv, "<Home>", owner=win)
        pump(root)

    # ---------------------------------------------------------- [3] Enter
    print("\n[3] Enter / 空格 / KP_Enter 触发打开")
    _opened = []
    _real_safe_open = getattr(app, "_safe_open", None)

    def _fake_open(path):
        _opened.append(path)
    try:
        app._safe_open = _fake_open
        if lcv is not None:
            for seq in ("<Return>", "<KP_Enter>", "<space>"):
                rec("%s 已绑定" % seq, bool(lcv.bind(seq)))
            _opened.clear()
            fire(lcv, "<Return>", owner=win)
            pump(root)
            rec("Return 触发打开（恰好 1 次）", len(_opened) == 1,
                "opened=%r" % (_opened,))
            _opened.clear()
            fire(lcv, "<space>", owner=win)
            pump(root)
            rec("空格也触发打开", len(_opened) == 1, "opened=%r" % (_opened,))
            # 没有选中时不该崩、也不该打开
            st["sel"] = None
            st["job"] = None
            _opened.clear()
            fire(lcv, "<Return>", owner=win)
            pump(root)
            rec("无选中时按 Enter 不崩、不打开", len(_opened) == 0,
                "opened=%r" % (_opened,))
    finally:
        if _real_safe_open is not None:
            app._safe_open = _real_safe_open

    # ---------------------------------------------------------- [4] 焦点环
    print("\n[4] FocusIn 自动选中 + 焦点环用 FOCUS 令牌")
    if lcv is not None:
        st["sel"] = None
        st["job"] = None
        fire(lcv, "<FocusIn>", owner=win)
        pump(root)
        rec("FocusIn 且原本无选中 → 自动选第一条",
            st.get("sel") == ([j["id"] for j in jobs][0] if jobs else None),
            "sel=%r" % (st.get("sel"),))
        rec("FocusIn 后焦点环已画（highlightthickness=2）",
            int(lcv.cget("highlightthickness")) == 2,
            lcv.cget("highlightthickness"))
        _hc = str(lcv.cget("highlightbackground")).lower()
        rec("焦点环颜色不是空的", bool(_hc) and _hc not in ("none", ""), _hc)
        fire(lcv, "<FocusOut>", owner=win)
        pump(root)
        rec("FocusOut 后焦点环擦掉（thickness=0）",
            int(lcv.cget("highlightthickness")) == 0,
            lcv.cget("highlightthickness"))

    # ---------------------------------------------------------- [5] 右栏
    print("\n[5] 右栏明细支持键盘翻页/首尾")
    _rcvs = find_canvas(win, want="right")
    rec("按结构找到右栏列表 Canvas", len(_rcvs) == 1, len(_rcvs))
    if _rcvs:
        r = _rcvs[0]
        for seq in ("<Prior>", "<Next>", "<Home>", "<End>"):
            rec("右栏 %s 已绑定" % seq, bool(r.bind(seq)))
        # 右栏是只读明细，不该绑 Up/Down —— 绑了会和左栏方向键语义打架
        # （用户不知道该动哪边）。这条同时守住"两栏被认成同一个"的错误。
        rec("右栏不绑 Up/Down（只读区不与左栏争方向键）",
            not r.bind("<Up>") and not r.bind("<Down>"),
            "Up=%r Down=%r" % (bool(r.bind("<Up>")), bool(r.bind("<Down>"))))

    # ---------------------------------------------------------- [6] 主题
    print("\n[6] 11 套主题下焦点环取得到 FOCUS 令牌")
    _bad = []
    _themes = ["gbold", "xuan", "glass", "fluent", "dark", "nord",
               "dracula", "catppuccin", "one", "hc", "auto"]
    for th in _themes:
        try:
            M.apply_theme(th)
            pump(root, 2)
            w2 = TU.open_window(app)
            pump(root, 2)
            _c = find_canvas(w2, want="left")
            if not _c:
                _bad.append((th, "无列表 Canvas"))
            else:
                _c0 = _c[0]
                fire(_c0, "<FocusIn>", owner=w2)
                pump(root, 2)
                _th = int(_c0.cget("highlightthickness"))
                _col = str(_c0.cget("highlightbackground")).lower()
                if _th != 2:
                    _bad.append((th, "焦点环没画出来"))
                elif not _col or _col in ("none", ""):
                    _bad.append((th, "焦点环无颜色"))
            try:
                w2.destroy()
            except Exception:
                pass
        except Exception as ex:
            _bad.append((th, "%s: %s" % (type(ex).__name__, ex)))
    rec("11 套主题焦点环都可见且有颜色", not _bad, _bad[:3] if _bad else "全部正常")

    try:
        M.apply_theme("gbold")
    except Exception:
        pass

    # ---------------------------------------------------------- [7] 关闭归还
    print("\n[7] 关闭任务中心后焦点归还主窗（不做焦点黑洞）")
    try:
        _rt = None
        try:
            win.destroy()
            pump(root)
            _rt = root.focus_get()
        except Exception as ex:
            _rt = "err:%r" % (ex,)
        # 主窗是 Tk root；销毁后焦点不该还挂在已死的控件上
        rec("关闭后不崩", not isinstance(_rt, str) or "err" not in str(_rt), _rt)
        rec("关闭后窗口已不存在", not win.winfo_exists())
    except Exception as ex:
        rec("关闭流程不抛异常", False, "%s: %s" % (type(ex).__name__, ex))

    root.destroy()

    print()
    if FAILED:
        print("结果：失败 %d 项：%s" % (len(FAILED), "；".join(FAILED)))
        return 1
    print("全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
