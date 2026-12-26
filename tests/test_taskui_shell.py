# -*- coding: utf-8 -*-
"""U02 验收：任务中心接入统一工具窗外壳（Batch10 10F）+ 2026-12-26 界面整改。

背景（`_中间产物/Batch10整改执行报告.md` U02）：
任务中心 `resizable=True` 却从未调用 `app._sheet_toolwin(...)`，于是
  · 没有 F11、没有双击头部切换；
  · 仍 `transient(root)`——Windows 上从属窗标题栏常只剩关闭键，
    出现"能拖边角缩放却看不到最大化"的半成品感。

2026-12-25 曾给它补过一颗窗内「最大化」图标按钮（`win._zoom_btn`）。
2026-12-26 用户反馈：标题栏已有系统最大化按钮，窗内不该再放一颗（规则窗
那颗还渲染成空方框），并要求把 7 项挤成一团的状态筛选「合并为一个下拉框，
注意主题样式统一」。所以本文件现在验证：

  1. 窗内**没有**最大化图标按钮（`win._zoom_btn` 不存在）；
  2. transient 已解除；
  3. F11 与头部双击都已绑定（窗口快捷方式仍在，只是不再有窗内按钮）；
  4. 状态筛选是**一个下拉框**（`st["combo"]`），在头部最右，选值后真筛选；
  5. 下拉框主题色取自主题（底色 = pal["field"]，与左栏搜索框同令牌），
     逐 11 套主题都建得出来。

跑法：py -3.12 tests\\test_taskui_shell.py
"""
import os
import sys
import tempfile
import tkinter as tk

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "src"))

_TMP_ROOT = tempfile.mkdtemp(prefix="taskui-shell-")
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


def _text_of(w):
    try:
        return str(w.cget("text"))
    except Exception:
        return ""


def main():
    print("=" * 78)
    print("U02 任务中心工具窗外壳（Batch10 10F）+ 2026-12-26 界面整改")
    print("=" * 78)

    root = tk.Tk()
    root.geometry("1200x800+60+60")
    app = M.App(root)
    pump(root)

    # ---------------------------------------------------------- [1] 外壳
    print("\n[1] 无窗内最大化按钮 / transient / F11 / 双击头部")
    win = TU.open_window(app)
    pump(root)

    rec("窗口建出来了", win is not None and win.winfo_exists())
    rec("窗内没有最大化/还原图标按钮（标题栏已有系统那颗）",
        not hasattr(win, "_zoom_btn"), "有 _zoom_btn 就是又塞了重复入口")

    try:
        _tr = win.transient()
    except Exception as ex:
        _tr = "查询失败:%r" % (ex,)
    rec("transient 已解除（不再是 root 的从属窗）", not _tr, repr(_tr))
    rec("F11 已绑定", bool(win.bind("<F11>")), repr(win.bind("<F11>"))[:60])

    st = getattr(win, "_task", None)
    rec("窗口带 _task 状态", isinstance(st, dict))
    cb = (st or {}).get("combo")
    rec("状态筛选是下拉框（st['combo']）", cb is not None)
    head = cb.master if cb is not None else None
    rec("下拉框挂在头部 Frame 上", head is not None and head.winfo_ismapped(),
        head.winfo_class() if head is not None else None)
    if head is not None:
        rec("头部双击已绑定（Windows 默认手感）",
            bool(head.bind("<Double-Button-1>")),
            repr(head.bind("<Double-Button-1>"))[:70])
        rec("头部不再有 7 项分段按钮（st['seg'] 已移除）", "seg" not in (st or {}))
        # 分段控件是「托盘 Frame 里塞 ≥5 个 Label 格子」；下拉框只有内层 1 个 Label
        _trays = []
        for w in head.winfo_children():
            if w.winfo_class() != "Frame":
                continue
            _lbls = [c for c in w.winfo_children() if c.winfo_class() == "Label"]
            if len(_lbls) >= 5:
                _trays.append(w)
        rec("头部没有装着多格按钮的托盘 Frame", not _trays, _trays[:2])

    # ---------------------------------------------------------- [2] 位置与取值
    print("\n[2] 下拉框在头部最右 + 选项齐全 + 选择后筛选生效")
    # 2026-12-26 布局回归闸门：左栏定宽必须真生效（p(250)），右栏不能被挤窄。
    _mid = None
    for _c in win.winfo_children()[0].winfo_children():
        try:
            _g = [k for k in _c.winfo_children() if k.grid_info()]
        except Exception:
            _g = []
        if len(_g) >= 3:
            _mid = _c
            break
    _cols = []
    if _mid is not None:
        _cols = [(_c.winfo_class(), _c.winfo_width())
                 for _c in _mid.winfo_children() if _c.grid_info()]
    rec("左栏定宽生效：列宽 = px(250)（不再被 Canvas 撑到 ~483）",
        _mid is not None and _cols and abs(_cols[0][1] - app.px(250)) <= 2,
        "列宽=%s 设计值=%d" % (_cols[:1], app.px(250)))
    _col1 = []
    if _mid is not None:
        for _c in _mid.winfo_children():
            try:
                if _c.grid_info().get("column") == 1:
                    _col1.append(_c)
            except Exception:
                pass
    # 列 1 里有两块：1px 分隔线与右栏本身，取最宽那块当右栏
    _rcol = sorted(_col1, key=lambda w: -w.winfo_width())[:1]
    if not _rcol:
        _rcol = []
    if _rcol:
        # 900 窗、左栏 312 时右栏实测 540（设计值 px(400)=500 为下限）
        rec("右栏拿到足够宽度（≥ px(400)，900 窗下）",
            _rcol[0].winfo_width() >= app.px(400),
            "右栏宽=%d" % _rcol[0].winfo_width())
    _sub = (st or {}).get("sub")
    if _sub is not None:
        rec("右栏说明文字按实际列宽换行（wraplength ≤ 右栏宽）",
            int(_sub.cget("wraplength") or 0) <= _sub.winfo_width() if _sub.winfo_width() > 1
            else True,
            "wrap=%s w=%s" % (_sub.cget("wraplength"), _sub.winfo_width()))
    _title = (st or {}).get("title")
    if _title is not None:
        rec("右栏标题也有 wraplength（长批次名不切边）",
            int(_title.cget("wraplength") or 0) > 0, _title.cget("wraplength"))
    if cb is not None and head is not None:
        _kids = [w for w in head.winfo_children() if w.winfo_ismapped()]
        if _kids:
            _rightmost = max(_kids, key=lambda w: w.winfo_rootx())
            rec("下拉框是头部最右控件", _rightmost is cb,
                "最右是 %r（下拉框是 %r）" % (_rightmost, cb))
        rec("下拉框在头部右半边（不挤在标题旁）",
            cb.winfo_rootx() > head.winfo_rootx() + head.winfo_width() // 2,
            "x=%d head x=%d w=%d" % (cb.winfo_rootx(), head.winfo_rootx(),
                                     head.winfo_width()))
        _vals = list(getattr(cb, "_values", []) or [])
        rec("下拉框选项 = 7 个状态标签", len(_vals) == 7, _vals)
        rec("选项首项是「全部」", _vals[:1] == ["全部"], _vals[:1])
        rec("选项含「失败」「已完成」「已跳过」「源文件不在」",
            all(x in _vals for x in ("已完成", "失败", "已跳过", "源文件不在")), _vals)
        rec("初始选中「全部」", cb.get() == "全部", cb.get())

    try:
        cb.set("失败")
        (st or {}).get("_pick_status")()
        pump(root, 2)
        rec("选「失败」后 st['status'] == 'fail'",
            (st or {}).get("status") == "fail", repr((st or {}).get("status")))
        _rows = (st or {}).get("visible") or []
        rec("筛选后可见行全是失败态（没把别的状态混进来）",
            all(r.get("status") == "fail" for r in _rows),
            [r.get("status") for r in _rows][:5])
        _cnt = _text_of((st or {}).get("count")) if (st or {}).get("count") else ""
        rec("状态切换后计数出现「显示 N / M 项」", _cnt.startswith("显示"),
            repr(_cnt))
        cb.set("全部")
        (st or {}).get("_pick_status")()
        pump(root, 2)
        rec("选回「全部」后 st['status'] 清空", (st or {}).get("status") == "",
            repr((st or {}).get("status")))
        # 真走控件回调（GwCombo 的 <<ComboboxSelected>> 路径）
        cb.set("已跳过")
        cb._on_change(None)
        pump(root, 2)
        rec("下拉框回调把「已跳过」映射到 skipped", (st or {}).get("status") == "skipped",
            repr((st or {}).get("status")))
        cb.set("全部")
        cb._on_change(None)
        pump(root, 2)
    except Exception as ex:
        rec("下拉框筛选往返", False, "%s: %s" % (type(ex).__name__, ex))

    # ---------------------------------------------------------- [3] 切换
    print("\n[3] 切换最大化/还原（mock state，Xvfb 不一定支持 zoomed）")
    _calls = []
    _real_state = win.state
    _cur = {"v": "normal"}

    def _fake_state(newstate=None):
        if newstate is None:
            return _cur["v"]
        _calls.append(newstate)
        _cur["v"] = newstate
        return ""
    try:
        win.state = _fake_state
        _ok_toggle = False
        _script = win.bind("<F11>")
        if _script:
            _s = _script
            for k, v in (("#", 0), ("b", 0), ("f", 0), ("h", 0), ("k", 65480),
                         ("s", 0), ("t", 0), ("x", 0), ("y", 0), ("A", "??"),
                         ("E", 0), ("K", "??"), ("N", "F11"), ("T", 0),
                         ("X", 0), ("Y", 0), ("D", 0)):
                _s = _s.replace("%" + k, str(v))
            _s = _s.replace("%w", str(win)).replace("%W", str(win))
            win.tk.eval("catch {%s} __r; set __r" % _s)
            pump(root)
            _ok_toggle = True
        rec("F11 触发了 state 切换", _ok_toggle and bool(_calls), _calls)
        if _calls:
            rec("第一次切换是 normal → zoomed", _calls[0] == "zoomed", _calls)
            _calls.clear()
            win.tk.eval("catch {%s} __r; set __r" % _s)
            pump(root)
            rec("再切一次回到 normal", _calls and _calls[0] == "normal", _calls)
    finally:
        try:
            win.state = _real_state
        except Exception:
            pass

    # ---------------------------------------------------------- [3.5] 换行/展示
    print("\n[3.5] 右栏换行不被钉死 + 批次名/明细行全文显示（2026-12-26）")
    # 用户截图里 title/sub 被钉在 200px 宽（p(160) 地板 @S=1.25）：_wrap_to 在
    # rcv 还没布局（宽=1）时被调了一次，n = max(p(160), 1-8) = 200 就再没改过。
    # 这里复现该状态：手工把两个 Label 的 wraplength 设成 p(160)（模拟「被钉死」），
    # 然后对 right 发一次 <Configure> —— 修复后应恢复成接近右栏实宽。
    _title = (st or {}).get("title")
    _sub = (st or {}).get("sub")
    if _title is not None and _sub is not None:
        _pin = app.px(160)
        _title.configure(wraplength=_pin)
        _sub.configure(wraplength=_pin)
        pump(root, 1)
        # 找到右栏容器（title 的父）发 <Configure>
        _rbox = _title.master
        try:
            _rbox.event_generate("<Configure>")
        except Exception:
            pass
        pump(root, 3)
        _tw = int(_title.cget("wraplength") or 0)
        rec("被钉死 p(160) 后收到 <Configure> 能恢复到右栏实宽",
            _tw > _pin and abs(_tw - _rbox.winfo_width()) <= app.px(20),
            "wrap=%d 右栏宽=%d 地板=%d" % (_tw, _rbox.winfo_width(), _pin))
        # 注：这一条靠 pump 之后的级联也能蒙过去（改 wraplength → Label 尺寸变
        # → 级联触发 rcv/rlist 的 Configure），不能单靠它。真正卡死的是
        # 下面「直接调 _wrap_to(1) 之后立刻读值」那条——绕过一切级联。
        # 再模拟「rcv 宽=1 时 _wrap_to 被叫到」：传 1 进去，不能落回地板值
        # （应走 rcv→right→win 回退链，拿真实宽度）
        _title.configure(wraplength=_pin)
        _sub.configure(wraplength=_pin)
        pump(root, 1)
        _wrap_fn = (st or {}).get("_wrap_to")
        if _wrap_fn is not None:
            _wrap_fn(1)
            # 立刻读、**不 pump**：pump 会引发级联 Configure 把值又改回来，
            # 那样旧代码（地板 p(160)）也能蒙过去。
            _tw2 = int(_title.cget("wraplength") or 0)
            rec("_wrap_to(width=1) 走回退链、不落地板",
                _tw2 > _pin, "wrap=%d（地板 %d）" % (_tw2, _pin))
        else:
            rec("_wrap_to 可从 st 取到", False, "st 里没有 _wrap_to")
    # sub 文本结构：文种必须独占一行（旧写法「… · 文种 <值>」折行时会把
    # 「· 文种」和值拆到两行，实测真 EXE 出现 4 行里「· 文种」孤零零一行）。
    if _sub is not None:
        _st = str(_sub.cget("text"))
        _lines = _st.split("\n")
        rec("sub 中文种字段独占一行（存在以「文种 」开头的行）",
            any(l.startswith("文种 ") for l in _lines), _lines)
        rec("sub 里不再出现「· 文种」拼在状态行尾的旧写法",
            "· 文种" not in _st, _lines)
    # 左卡批次名：全文显示（不再中间截断成「202…）…）」，Label 的 text 必须
    # 等于记录的完整 name；且它有 wraplength（能换行）。
    _jobs = (st or {}).get("jobs") or []
    if _jobs:
        _names = [str(j.get("name") or "") for j in _jobs]
        _labels = []
        _stack = [win]
        while _stack:
            _w = _stack.pop()
            try:
                _stack.extend(_w.winfo_children())
            except Exception:
                pass
            try:
                if _w.winfo_class() == "Label":
                    _labels.append(_w)
            except Exception:
                pass
        _name_lbls = []
        for _l in _labels:
            try:
                if str(_l.cget("text")) in _names:
                    _name_lbls.append(_l)
            except Exception:
                pass
        rec("左卡批次名全文显示（Label 文本 == 记录 name，不再截断）",
            len(_name_lbls) >= 1, "找到 %d 个" % len(_name_lbls))
        if _name_lbls:
            _nl = _name_lbls[0]
            rec("批次名 Label 带 wraplength（长名能换行）",
                int(_nl.cget("wraplength") or 0) > 0, _nl.cget("wraplength"))
            rec("批次名 Label 文本长度 == 记录 name 长度（未被截断）",
                len(str(_nl.cget("text"))) == len(_names[_names.index(
                    str(_nl.cget("text")))] if str(_nl.cget("text")) in _names else
                    str(_nl.cget("text"))),
                "%d 字" % len(str(_nl.cget("text"))))
            rec("批次名 Label 的文本就是记录 name 原文",
                str(_nl.cget("text")) in _names, str(_nl.cget("text"))[:40])
    # 右栏明细行：状态列与耗时列必须在右栏可见区之内（不再被长文件名挤出去）
    _rows = (st or {}).get("rows") or []
    if _rows:
        # 结构：right → Canvas → rlist(Frame) → box(Frame) → [文件名, 状态, 耗时] 3 Label。
        # 直接按「Label 文本等于 row.name」找到那一行的 box。
        _rbox = (st or {}).get("title").master if (st or {}).get("title") is not None else None
        _rx2 = _rbox.winfo_rootx() + _rbox.winfo_width() if _rbox is not None else 0
        _names = [str(r.get("name")) for r in _rows]
        _boxes = []
        _all = [win]
        while _all:
            _w = _all.pop()
            try:
                _all.extend(_w.winfo_children())
            except Exception:
                pass
            try:
                if _w.winfo_class() == "Label" and str(_w.cget("text")) in _names:
                    if _w.master not in _boxes:
                        _boxes.append(_w.master)
            except Exception:
                pass
        rec("找到右栏明细行容器", bool(_boxes), "%d 行" % len(_boxes))
        if _boxes:
            _outside = []
            _st_cols, _sec_cols = [], []
            for _b in _boxes:
                _kids = [k for k in _b.winfo_children() if k.winfo_class() == "Label"]
                for _k in _kids:
                    try:
                        _rx = _k.winfo_rootx() + _k.winfo_width()
                        if _k.winfo_width() > 1 and _rx > _rx2 + 2:
                            _outside.append((str(_k.cget("text"))[:16], _rx, _rx2))
                    except Exception:
                        pass
                # 按**文本内容**识别列，不按创建顺序（pack 顺序变了也不能误判）：
                # 状态列 = 状态中文名之一；耗时列 = 去掉名字与状态后剩的那一个
                # （seconds 为 0 时文案是空串，按「3 个 Label 里排除法」找）。
                _st_k = _sec_k = None
                _others = []
                for _k in _kids:
                    try:
                        _t = str(_k.cget("text")).strip()
                    except Exception:
                        continue
                    if _t in ("已完成", "失败", "待排", "已跳过", "已取消", "源文件不在"):
                        _st_k = _k
                    elif _t in _names:
                        pass
                    else:
                        _others.append(_k)
                if _st_k is not None:
                    _st_cols.append(_st_k)
                if _others:
                    _sec_cols.append(_others[0])
            rec("明细行的每列（文件名/状态/耗时）都在右栏内（不被挤出）",
                not _outside, _outside[:3] if _outside else "全部在内")
            rec("明细行有状态列与耗时列（每行 3 个 Label）",
                len(_st_cols) == len(_boxes), "%d/%d" % (len(_st_cols), len(_boxes)))
            if _st_cols:
                rec("状态列有实际宽度（≥ px(40)）",
                    all(w.winfo_width() >= app.px(40) for w in _st_cols if w.winfo_width() > 1),
                    [w.winfo_width() for w in _st_cols[:3]])
                rec("耗时列有实际宽度（≥ px(30)）",
                    all(w.winfo_width() >= app.px(30) for w in _sec_cols if w.winfo_width() > 1),
                    [w.winfo_width() for w in _sec_cols[:3]])
                # 长文件名不能把状态/耗时两列挤出右栏（旧 bug：name 先 pack 且
                # expand=True，长名把后两列压成 1px / 推出边界）。把第一行文件名
                # 换成超长串再量：两列仍必须可见、仍在右栏内。
                _b0 = _boxes[0]
                _k0 = [k for k in _b0.winfo_children() if k.winfo_class() == "Label"]
                _name_lbl = [k for k in _k0 if str(k.cget("text")) in _names][0]
                _long = ("20261221在全市水利系统重点工作推进视频调度会上的"
                         "交流发言材料（修改稿）最终版.docx")
                _name_lbl.configure(text=_long)
                pump(root, 3)
                _stl = [k for k in _k0 if str(k.cget("text")) in
                        ("已完成", "失败", "待排", "已跳过", "已取消", "源文件不在")][0]
                _sec = [k for k in _k0
                        if k is not _name_lbl and k is not _stl][0]
                _ok_w = _stl.winfo_width() >= app.px(40) and _sec.winfo_width() >= app.px(30)
                _ok_x = (_stl.winfo_rootx() + _stl.winfo_width() <= _rx2 + 2
                         and _sec.winfo_rootx() + _sec.winfo_width() <= _rx2 + 2)
                rec("超长文件名下状态/耗时两列仍可见（不被挤出/压扁）",
                    _ok_w and _ok_x,
                    "状态宽=%d 耗时宽=%d 右栏右沿=%d 状态右=%d 耗时右=%d"
                    % (_stl.winfo_width(), _sec.winfo_width(), _rx2,
                       _stl.winfo_rootx() + _stl.winfo_width(),
                       _sec.winfo_rootx() + _sec.winfo_width()))
                rec("超长文件名下文件名 Label 自身未越界（换行而非切边）",
                    _name_lbl.winfo_rootx() + _name_lbl.winfo_width() <= _rx2 + 2,
                    "名右=%d 界=%d" % (_name_lbl.winfo_rootx() + _name_lbl.winfo_width(), _rx2))
                # 关键判据：文字「展示得全」——文件名 Label 必须设了 wraplength
                # （没设时 Tk 只是把超宽文字在边界处裁掉，几何上并不越界，旧 bug
                # 正是这样蒙过「不越界」判据的），且换行后的请求宽 ≤ 实际宽。
                _nw = int(_name_lbl.cget("wraplength") or 0)
                rec("文件名可换行（wraplength > 0）", _nw > 0, _nw)
                rec("文件名换行后请求宽 ≤ 实际宽（全文放得下、不是被裁掉）",
                    _name_lbl.winfo_reqwidth() <= _name_lbl.winfo_width() + 2,
                    "reqw=%d 实际宽=%d" % (_name_lbl.winfo_reqwidth(),
                                           _name_lbl.winfo_width()))
                rec("超长文件名折成多行（高度 > 单行行高）",
                    _name_lbl.winfo_height() > int(_name_lbl.winfo_reqheight() * 0.9) and
                    _name_lbl.winfo_height() >= app.px(30),
                    "高=%d" % _name_lbl.winfo_height())

    # ---------------------------------------------------------- [4] 主题
    print("\n[4] 11 套主题下下拉框都建得出来、颜色取自主题")
    _themes = None
    try:
        from wengao.infra import gw_tokens as T
        _themes = list(getattr(T, "THEMES", {}).keys())
    except Exception:
        _themes = None
    if not _themes:
        _themes = ["gbold", "xuan", "glass", "fluent", "dark", "nord",
                   "dracula", "catppuccin", "one", "hc", "auto"]
    _bad = []
    for th in _themes:
        try:
            M.apply_theme(th)
            pump(root, 2)
            # 任务中心是单例：上一轮的窗还开着时 open_window 会直接复用旧窗，
            # 下拉框还是上一套主题的色表。逐主题重开必须先关掉旧窗。
            try:
                _old = getattr(app, "task_win", None)
                if _old is not None and _old.winfo_exists():
                    _old.destroy()
                app.task_win = None
            except Exception:
                pass
            w2 = TU.open_window(app)
            pump(root, 2)
            cb2 = (getattr(w2, "_task", None) or {}).get("combo")
            if cb2 is None or not cb2.winfo_exists():
                _bad.append((th, "无下拉框"))
            elif hasattr(w2, "_zoom_btn"):
                _bad.append((th, "窗内又多出 _zoom_btn"))
            else:
                # 判据：下拉框底色必须等于**当前主题的 field 令牌**（与左栏
                # 搜索框同一块令牌），不写死十六进制、不靠肉眼比「是白/黑」。
                _want = str(app._pal().get("field", "")).lower()
                _got = str(cb2.cget("bg")).lower()
                if _want and _got != _want:
                    _bad.append((th, "下拉框底色 %s ≠ field %s" % (_got, _want)))
                if _text_of(cb2.lbl) != cb2.get():
                    _bad.append((th, "标签文本与当前值不一致"))
            try:
                w2.destroy()
            except Exception:
                pass
        except Exception as ex:
            _bad.append((th, "%s: %s" % (type(ex).__name__, ex)))
    rec("11 套主题都建出下拉框、底色取自 field 令牌、无窗内按钮", not _bad,
        _bad[:3] if _bad else "全部正常")

    try:
        M.apply_theme("gbold")
    except Exception:
        pass

    try:
        win.destroy()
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
