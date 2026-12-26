# -*- coding: utf-8 -*-
"""任务中心窗口（O10）：历史作业、逐文件结果、批量重试、导出报告。

**为什么是独立模块**：`main.py` 已经一万多行，再往里塞一个两栏窗
（左历史 + 右逐文件 + 批量按钮 + 状态筛选）就是往同一个文件里加第二套界面。
本模块只拿 `app` 的几个约定接口（`px/sp/字体/色表/按钮工厂/_sheet_*`），
业务判断全部转交 `gw_task`——界面自身不含任何「什么算成功」的判断。

**与既有二级窗同一套规范**（报告 O10 整改项④「不新造裸控件」）：
- 窗壳走 `app._sheet()` + `app._sheet_done()`（宽度阶梯、居中、Esc 关闭一致）；
- 列表滚动用 `ThinBar` 自绘条，不用原生 `tk.Scrollbar`（深色主题下是系统灰）；
- 空态给「历史上还没有批次」+ 下一步该干什么，不摆一块白；
- 选中行左侧 2px 印泥红条（与红头模板库、主题卡同一套视觉）；
- 所有按钮走 `app._button()`，不手搓 Frame + Label 假按钮。

**不做的事**：不在这里起线程、不改作业状态。重试与继续都交给主窗
`App.start_job(job, indices)` 走既有 `JobRunner` 通道，本窗只发「跑这几项」。
"""

import os
import sys
import tkinter as tk
from tkinter import font as tkfont

from ..app import gw_job as J
from ..app import gw_task as TASK
from ..infra import gw_paths as P
from ..infra import gw_settings as GS
from ..infra import gw_tokens as TK
from . import gw_ui as UI

# 颜色一律走令牌，不写十六进制（S02/S11 的硬编码闸门会拦）。
# 做法：把当前主题的整张语义色表**原样**交给组件层，再补几个本模块用的别名。
# 早先这里写了一张「只挑我要的 15 个键」的白名单，结果 `gw_ui` 里还有
# hair / border_strong 没被带上，点一下滑块就 KeyError——白名单天生会漏，
# 不如整张传过去：多带几个键没有成本，漏一个键就是运行时崩。
_ALIAS = {
    # 本模块的语义名 → 主题色表里的键
    "ok": "success", "warn": "warning", "danger": "danger",
    "accent_soft": "accent_soft",
}

# 状态 → 前景语义名。只用一定能拿到的键，缺键时退回 text_muted。
_TONE = {
    J.DONE: "ok", J.FAIL: "danger", J.PENDING: "warn", J.RUNNING: "warn",
    J.SKIPPED: "text_faint", J.CANCELLED: "text_faint", J.MISSING: "danger",
}


def _pal_of(app):
    """取当前主题的完整色表：先取主题，再用 `app._pal()` 覆盖。

    返回的字典**保留主题里所有键**，只额外补上本模块的别名（ok/warn/danger）。
    """
    pal = {}
    try:
        pal.update(TK.theme(getattr(app, "theme_key", "") or "gbold") or {})
    except Exception:
        pass
    try:
        pal.update(app._pal() or {})
    except Exception:
        pass
    for want, key in _ALIAS.items():
        v = pal.get(key) or pal.get(want)
        if v:
            pal[want] = v
    return pal


def _clip_mid(text, max_px, fnt):
    """中间截断：保留头尾、中间一个 `…`，按像素宽度而不是字符数。

    U05 记录卡三条信息都要塞进 250px 的左栏，靠字数猜宽度在等宽/中文混排下
    一定偏——用字体实际 measure 二分，超宽就砍中间（路径/批次名的头尾信息量
    最大，尾巴通常才是「哪一批/哪个盘」）。截断用的是单字符 `…`，不是
    `...`：前者是排版省略号，不属于按钮/菜单静态文案（U01 只管后者）。
    """
    text = text or ""
    if not text or max_px <= 0:
        return text if not text else "…"
    try:
        if fnt.measure(text) <= max_px:
            return text
    except Exception:
        return text

    def cut(n):
        if n <= 0:
            return "…"
        head = text[:(n + 1) // 2]
        tail = text[len(text) - n // 2:] if n // 2 else ""
        return head + "…" + tail

    lo, hi = 0, len(text) - 1
    best = "…"
    while lo <= hi:
        mid = (lo + hi) // 2
        cand = cut(mid)
        try:
            w = fnt.measure(cand)
        except Exception:
            return cand
        if w <= max_px:
            best = cand
            lo = mid + 1
        else:
            hi = mid - 1
    return best


# U05 ④：清理弹窗的「承诺文案」——固定一句，不缩写、不塞进次要小字。
# 报告原话：「只删作业记录与日志，不删任何已排版的成品、源文件或已导出的报告。
# 当前选中的记录自动保留。」测试按这句比对，所以常量放模块级只此一份。
CLEAN_PROMISE = ("只删作业记录与日志，不删任何已排版的成品、源文件或已导出的报告。"
                 "当前选中的记录自动保留。")



def build(app, win):
    """在 `win` 里画出任务中心；返回 body（交给 `_sheet_foot`）。"""
    p, sp = app.px, app.sp
    pal = _pal_of(app)
    PAPER, SIDE = pal["surface"], pal["surface2"]
    INK, MUTED, FAINT = pal["text"], pal["text_muted"], pal["text_faint"]
    LINE, SEAL = pal["line"], pal["accent"]
    # U03：菜单里的「清理历史」要用**危险色**，不是 accent。
    # accent 是主色（蓝），在深色主题下和普通命令项的对比度差别不大，
    # 「不可撤销」这件事传达不出去；danger 令牌才是各主题都调过的红/警示色。
    DANGER = pal.get("danger", SEAL)

    def tone_of(status):
        return pal.get(_TONE.get(status, "text_muted"), MUTED)

    st = {"sel": None, "status": "", "job": None, "jobs": [], "rows": [],
          "keyword": "", "all_jobs": []}
    win._task = st

    body = tk.Frame(win, bg=PAPER)
    body.pack(fill="both", expand=True)

    # ---------------------------------------------------------------- 顶部
    top = tk.Frame(body, bg=PAPER)
    top.pack(side="top", fill="x", padx=sp("s4"), pady=(sp("s3"), sp("s2")))
    tk.Label(top, text="任务中心", font=app.f_ui_bs, fg=INK, bg=PAPER).pack(side="left")
    tk.Label(top, text="每次排版都会留一条记录，关掉软件也还在。",
             font=app.f_ui_xs, fg=FAINT, bg=PAPER).pack(side="left", padx=(sp("s3"), 0))
    # U02：接入统一工具窗外壳——解 transient（Windows 从属窗标题栏只剩关闭键）、
    # 双击头部、F11 切换。窗内不再有最大化图标按钮（标题栏已有系统那颗）。
    app._sheet_toolwin(win, top, f11=True, tip_zoom="最大化任务中心")
    # 2026-12-26：7 项状态筛选原来是一排分段按钮（`_seg_ctl`），9 字一项、
    # 在 900 宽窗头部右侧挤成 592px 的叠字；合并成一颗下拉框，样式走
    # `app._combo`（GwCombo，底色 pal["field"]，与左栏搜索框同一主题令牌）。
    _status_rev = {label: key for key, label in TASK.STATUS_FILTERS}
    _status_labels = [label for _, label in TASK.STATUS_FILTERS]
    # stable_width=True：状态文字长短不一（「全部」40px vs「源文件不在」100px），
    # 不钉死宽度的话筛一次值下拉框就跟着抖一次，头部右侧跟着跳。
    status_cb = app._combo(top, _status_labels, 8, stable_width=True)
    status_cb.set(_status_labels[0])
    status_cb.pack(side="right")

    def _on_status_pick(_e=None):
        _pick_status(_status_rev.get(status_cb.get(), ""))
    status_cb.bind("<<ComboboxSelected>>", _on_status_pick)
    st["combo"] = status_cb
    st["_pick_status"] = _on_status_pick

    # ---------------------------------------------------------------- 两栏
    mid = tk.Frame(body, bg=PAPER)
    mid.pack(fill="both", expand=True, padx=sp("s4"), pady=(0, sp("s2")))
    mid.rowconfigure(0, weight=1)
    mid.columnconfigure(1, weight=1)

    left_bg = SIDE
    # 左栏定宽 p(250)：**必须 pack_propagate(False)**——子控件（搜索条 / 两个
    # Canvas）都是 pack 进去的，原来写的 `grid_propagate(False)` 对 pack 传播
    # 无效：两个 Canvas 没给 width 时默认 7cm≈473px，把左栏撑到 483px（设计
    # 值 312），右栏只剩 369px，文字被裁。同时显式给 Canvas 一个最小宽度，
    # 防止它在首次布局前按默认 7cm 请求面积通知父级。
    left = tk.Frame(mid, bg=left_bg, width=p(250))
    left.grid(row=0, column=0, sticky="nsew")
    left.pack_propagate(False)

    # ------------------------------------------------------ U05 ② 搜索框
    # 报告：左栏顶部一个搜索框（占位 `搜索文件名或批次`）+ 右侧 clear 图标；
    # 去抖 180ms；Ctrl+F 聚焦并全选；Esc 有内容先清空（return "break" 不关窗）。
    # 搜索框放在 left 的顶部（不占 mid 的 grid 列），这样左侧仍是 column=0
    # 的那一个 Frame，N05 测试里按「mid 下 column=0/1 两个 Frame」找列表 Canvas
    # 的结构判据不受影响。
    kbar = tk.Frame(left, bg=left_bg)
    kbar.pack(side="top", fill="x", padx=p(9), pady=(p(9), p(6)))
    kvar = tk.StringVar(master=win, value="")
    kentry = tk.Entry(kbar, textvariable=kvar, font=app.f_ui_s, fg=INK, bg=pal["field"],
                      disabledbackground=pal["surface2"],
                      disabledforeground=FAINT, bd=0, relief="flat",
                      highlightthickness=1, highlightbackground=LINE,
                      highlightcolor=pal.get("focus", SEAL),
                      insertbackground=INK, justify="left")
    kentry.pack(side="left", fill="x", expand=True, ipady=p(3))
    # 占位文案：不在 StringVar 里塞提示文字（那会被当真实关键词搜出去），
    # 而是空值时叠一行灰字 Label，聚焦/有字即隐。opacity 没有，用底色同色即可。
    kholder = tk.Label(kentry, text="搜索文件名或批次", font=app.f_ui_s,
                       fg=FAINT, bg=pal["field"], anchor="w")
    kholder.place(x=p(6), rely=0.5, anchor="w")
    kclear = app.icon_btn(kbar, "close", None, size="s", tip="清空搜索",
                          surface=left_bg, fg=pal.get("text_muted", MUTED))
    kclear.pack(side="left", padx=(p(3), 0))
    st["kw_var"] = kvar
    st["kw_entry"] = kentry
    st["kw_clear"] = kclear
    st["kw_ph"] = kholder
    try:
        kentry.configure(takefocus=1)
    except Exception:
        pass
    kentry.bind("<FocusIn>",
                lambda e: kentry.configure(highlightbackground=pal.get("focus", SEAL)))
    kentry.bind("<FocusOut>",
                lambda e: kentry.configure(highlightbackground=LINE))
    lcv = tk.Canvas(left, bg=left_bg, highlightthickness=0, bd=0, height=1,
                    width=1)
    lbar = UI.ThinBar(left, command=lcv.yview, orient="vertical",
                      pal=pal, px=p, grow=False, height=1, bg=left_bg)
    lcv.configure(yscrollcommand=lbar.set)
    lbar.pack(side="right", fill="y")
    lcv.pack(side="left", fill="both", expand=True)
    llist = tk.Frame(lcv, bg=left_bg)
    lwin = lcv.create_window(0, 0, window=llist, anchor="nw")

    tk.Frame(mid, bg=LINE, width=1).grid(row=0, column=1, sticky="nsw")

    right = tk.Frame(mid, bg=PAPER)
    right.grid(row=0, column=1, sticky="nsew", padx=(p(14), 0))
    st["title"] = tk.Label(right, text="", font=app.f_ui_b, fg=INK, bg=PAPER, anchor="w",
                           justify="left", wraplength=p(420))
    st["title"].pack(fill="x")
    st["sub"] = tk.Label(right, text="", font=app.f_ui_xs, fg=FAINT, bg=PAPER,
                         anchor="w", justify="left", wraplength=p(420))
    st["sub"].pack(fill="x", pady=(p(2), p(6)))
    # U05 ②：详情抬头右侧显示「显示 2 / 12 项」（有搜索或状态筛选时才出现）
    st["count"] = tk.Label(right, text="", font=app.f_ui_xs, fg=FAINT, bg=PAPER,
                           anchor="e")
    st["count"].pack(fill="x")
    rcv = tk.Canvas(right, bg=PAPER, highlightthickness=0, bd=0, height=1, width=1)
    rbar = UI.ThinBar(right, command=rcv.yview, orient="vertical",
                      pal=pal, px=p, grow=False, height=1, bg=PAPER)
    rcv.configure(yscrollcommand=rbar.set)
    rbar.pack(side="right", fill="y")
    rcv.pack(side="left", fill="both", expand=True)
    rlist = tk.Frame(rcv, bg=PAPER)
    rwin = rcv.create_window(0, 0, window=rlist, anchor="nw")

    _fit_busy = {"on": False, "w": {}}

    def _fit(cv, inner, item, source):
        # 内层列表的宽度**钉死在 Canvas 可视宽度**上，不能用
        # max(cv宽, inner.reqw)：卡片里 wrap 过的长路径请求宽比列宽大，取 max
        # 会把 inner 撑出 Canvas（实测 315 > 302），横向溢出并把右栏挤窄。
        # 带重入闸与「宽度没变就不动」：改窗口项宽会让 inner 高度变 → 又触发
        # <Configure>，不加闸会抖成死循环（实测卡死 2 分钟）。
        if _fit_busy["on"]:
            return
        _fit_busy["on"] = True
        try:
            cw = max(1, cv.winfo_width())
            if cw != _fit_busy["w"].get(id(cv)):
                _fit_busy["w"][id(cv)] = cw
                cv.itemconfigure(item, width=cw)
            cv.configure(scrollregion=(0, 0, cw, inner.winfo_height()))
        except Exception:
            pass
        finally:
            _fit_busy["on"] = False

    # 右栏文字按**实际可用宽度**换行：原来写死 wraplength=p(420)=525px，
    # 而 900 宽窗右栏只有 ~570px（480 的窗更窄），超长的那一行请求 530px
    # 不换行、直接被右边界切掉（「…通知…)」「1 份」的「份」）。
    _wrap_lbls = [st["title"], st["sub"]]

    def _wrap_to(width=None):
        """按「真实可用的像素宽度」重设右栏所有换行 Label 的 wraplength。

        2026-12-26（用户：「展示样式不全，文字展示不全」）修三处：
        ① `width` 可能是 1（未布局时的 winfo_width）→ 落地板 p(160)，
           结果在 125% 缩放下右栏被钉在 200px 宽、标题断成两行、sub 折成 13 行。
           现在宽度 ≤1 时沿 `rcv → right → win` 逐级回退，取首个 >1 的值；
           地板也从 p(160) 降到 p(120)（只为防 0/负数，不再是实际折行宽度）。
        ② 只在 `_render_rows` 末尾调一次不够稳：窗口 <Map>/<Configure>、
           内容变高变矮都可能让 rcv 宽度变化而没触发重算。绑 `right` 的
           `<Configure>` 与 `win` 的 `<Map>`，每次尺寸落定都重算。
        ③ `_render_rows` 在「筛选后 0 行」时提前 return 会跳过本函数——
           已把它挪到空行分支之前，并在末尾补一次 `after_idle` 重算。
        """
        w = 0
        if width is not None:
            try:
                w = int(width)
            except Exception:
                w = 0
        if w <= 1:
            for cand in (rcv.winfo_width(), right.winfo_width(),
                         win.winfo_width() - p(250) - p(40)):
                try:
                    cw = int(cand)
                except Exception:
                    cw = 0
                if cw > 1:
                    w = cw
                    break
        if w <= 1:
            return
        n = max(p(120), w - p(8))
        for lb in list(_wrap_lbls):
            try:
                if lb.winfo_exists():
                    lb.configure(wraplength=n)
            except Exception:
                pass

    # 暴露给测试/诊断（不改任何调用路径）
    try:
        st["_wrap_to"] = _wrap_to
    except Exception:
        pass

    def _fit_left(_e=None):
        _fit(lcv, llist, lwin, left_bg)

    def _fit_right(_e=None):
        _wrap_to(rcv.winfo_width())
        _fit(rcv, rlist, rwin, PAPER)
    llist.bind("<Configure>", _fit_left)
    lcv.bind("<Configure>", _fit_left)
    rlist.bind("<Configure>", _fit_right)
    rcv.bind("<Configure>", _fit_right)
    # 右栏外框与整窗也绑上：rcv 的 <Configure> 只在它自己尺寸变时来，
    # 而实际踩到的是「rcv 还没被布局（宽=1）就渲染了一次，之后宽度变了
    # 但 _wrap_to 再没被叫到」。多绑两层兜住，且 _wrap_to 本身是幂等的。
    right.bind("<Configure>", lambda _e=None: _wrap_to(right.winfo_width()), add="+")
    try:
        win.bind("<Map>", lambda _e=None: _wrap_to(right.winfo_width()), add="+")
    except Exception:
        pass

    def _wheel(cv):
        def h(event):
            bbox = cv.bbox("all")
            if not bbox or bbox[3] - bbox[1] <= cv.winfo_height():
                return
            step = -1 * (event.delta // 120) if getattr(event, "delta", 0) else (
                1 if event.num == 5 else -1)
            cv.yview_scroll(step, "units")
            return "break"
        return h
    for w in (lcv, llist, rcv, rlist):
        w.bind("<MouseWheel>", _wheel(lcv if w is lcv or w is llist else rcv))

    # ---------------------------------------------------------------- 空态
    empty = tk.Frame(right, bg=PAPER)
    tk.Label(empty, text="历史上还没有批次。", font=app.f_ui_b, fg=MUTED, bg=PAPER,
             anchor="w").pack(fill="x", pady=(p(18), p(4)))
    tk.Label(empty, text="排一次就有了：在主界面按 F5，或从「文件」菜单添加稿件后点「开始排版」。",
             font=app.f_ui_xs, fg=FAINT, bg=PAPER, anchor="w", justify="left",
             wraplength=p(400)).pack(fill="x")

    # ---------------------------------------------------------------- 动作
    def _retry(all_unsettled):
        job = st["job"]
        if job is None:
            return
        idx = TASK.retry_plan(job) if all_unsettled else TASK.failed_plan(job)
        if not idx:
            app._notify("这批没有可重试的项。", "dim")
            return
        if not app.start_job(job, idx):
            return
        app._notify("已开始重试 %d 项。" % len(idx), "ok")
        win.after(1500, _reload)

    def _export():
        job = st["job"]
        if job is None:
            return
        path = app.asksave(
            default="作业报告-%s.md" % job.id, title="导出作业报告",
            filetypes=[("Markdown", "*.md"), ("CSV", "*.csv"), ("JSON", "*.json")])
        if not path:
            return
        low = path.lower()
        fmt = "csv" if low.endswith(".csv") else ("json" if low.endswith(".json") else "md")
        try:
            TASK.export(job, fmt=fmt, path=path)
            app._notify("报告已导出：%s" % os.path.basename(path), "ok")
            app._log("任务中心导出报告：%s" % path)
        except Exception as exc:                      # noqa: BLE001
            app._notify("导出失败：%s" % exc, "err")

    def _open_dir():
        job = st["job"]
        if job is None:
            return
        dirs = TASK.output_dirs([job])
        if not dirs:
            app._notify("输出目录已不存在（成品可能被移走了）。", "warn")
            return
        try:
            os.startfile(dirs[0])
        except Exception as exc:                      # noqa: BLE001
            app._notify("打不开目录：%s" % exc, "err")

    def _clean():
        """U05 ④：清理历史弹窗（三选一 + 数字校验 + 实时预览 + 固定承诺文案）。

        为什么不再是 `app._confirm` 一句话确认：清理是**不可撤销**的，
        而「保留最近 N 条 / N 天 / 全清」是三个完全不同的后果；一句话确认
        既说不清后果，也没法让用户看见「这一下会删几条」。报告明确要求
        可交互弹窗 + 实时数量预览 + 动态危险按钮。
        """
        if not st["all_jobs"]:
            return
        keep_ids = [st["sel"]] if st["sel"] else []
        cur = dict(getattr(app, "task_history", None) or GS.TASK_HISTORY_DEFAULT)
        st2 = {"mode": cur.get("mode") if cur.get("mode") in ("count", "days")
               else "count",
               "after": None, "ok": False, "val": None}

        dlg = app._sheet("清理历史", 520, 0, exact=True, parent=win)
        st2["win"] = dlg
        # 任务中心本身不抓模态（grab=False）；这个弹窗会抓，关掉后 Tk 把 grab
        # 清空、激活还给主窗，任务中心就被主窗盖住。销毁后把它抬回最前。
        try:
            app._child_guard(win, dlg, grab=False)
        except Exception:
            pass
        body = tk.Frame(dlg, bg=PAPER)
        body.pack(fill="both", expand=True, padx=p(22), pady=(p(18), 0))

        # ---- 承诺文案：固定一句，放醒目位置（不是次要小字）
        promise = tk.Label(
            body, text=CLEAN_PROMISE, font=app.f_ui_s, fg=INK, bg=pal["surface2"],
            anchor="w", justify="left", wraplength=p(470), padx=p(10), pady=p(8))
        promise.pack(fill="x")

        opt_box = tk.Frame(body, bg=PAPER)
        opt_box.pack(fill="x", pady=(p(12), p(4)))
        kv = tk.StringVar(master=dlg, value=str(cur.get("keep", 100)))
        dv = tk.StringVar(master=dlg, value=str(cur.get("days", 90)))

        def _row(mode, text, var, unit):
            r = tk.Frame(opt_box, bg=PAPER, cursor="hand2")
            r.pack(fill="x", pady=p(2))
            dot = tk.Canvas(r, width=p(16), height=p(16), bg=PAPER,
                            highlightthickness=0, bd=0, cursor="hand2")
            dot.pack(side="left", pady=p(2))
            lbl = tk.Label(r, text=text, font=app.f_ui_s, fg=INK, bg=PAPER,
                           cursor="hand2")
            lbl.pack(side="left", padx=(p(6), p(6)))
            ent = None
            if var is not None:
                ent = tk.Entry(r, textvariable=var, width=6, font=app.f_ui_s,
                               fg=INK, bg=pal["field"], bd=0, relief="flat",
                               highlightthickness=1, highlightbackground=LINE,
                               highlightcolor=pal.get("focus", SEAL),
                               insertbackground=INK, justify="right")
                ent.pack(side="left", ipady=p(2))
                tk.Label(r, text=unit, font=app.f_ui_xs, fg=FAINT,
                         bg=PAPER).pack(side="left", padx=(p(4), 0))
            return {"row": r, "dot": dot, "lbl": lbl, "ent": ent, "mode": mode}

        rows = [_row("count", "保留最近", kv, "条"),
                _row("days", "保留最近", dv, "天"),
                _row("all", "全部清理（仅保留当前选中记录）", None, None)]

        err_lbl = tk.Label(body, text="", font=app.f_ui_xs, fg=DANGER, bg=PAPER,
                           anchor="w", justify="left", wraplength=p(470))
        err_lbl.pack(fill="x", pady=(p(6), 0))
        prev_lbl = tk.Label(body, text="", font=app.f_ui_s, fg=INK, bg=PAPER,
                            anchor="w", justify="left", wraplength=p(470))
        prev_lbl.pack(fill="x", pady=(p(4), 0))
        st2["err"] = err_lbl
        st2["prev"] = prev_lbl
        st2["rows"] = rows

        def _paint_rows():
            for rw in rows:
                on = (rw["mode"] == st2["mode"])
                col = SEAL if on else FAINT
                rw["dot"].delete("all")
                rw["dot"].create_oval(p(3), p(3), p(13), p(13),
                                      outline=col, width=p(1))
                if on:
                    rw["dot"].create_oval(p(6), p(6), p(10), p(10),
                                          fill=col, outline=col)
                rw["lbl"].configure(fg=INK if on else MUTED)
                if rw["ent"] is not None:
                    rw["ent"].configure(state="normal" if on else "disabled",
                                        fg=INK if on else FAINT)

        def _pick(mode):
            st2["mode"] = mode
            _paint_rows()
            _schedule()

        for rw in rows:
            for w in (rw["row"], rw["dot"], rw["lbl"]):
                w.bind("<Button-1>", lambda e, md=rw["mode"]: (_pick(md), "break")[1])
            if rw["ent"] is not None:
                rw["ent"].bind("<FocusIn>", lambda e, md=rw["mode"]: _pick(md))

        def _num_of(raw, lo, hi):
            """校验一个「保留」数字：必须是整数且在区间内，否则返回说明。"""
            txt = (raw or "").strip()
            if not txt:
                return None, "请输入数字"
            try:
                v = int(txt)
            except ValueError:
                return None, "请输入整数"
            if v < lo:
                return None, "不能小于 %d" % lo
            if v > hi:
                return None, "不能大于 %d" % hi
            return v, ""

        def _update():
            mode = st2["mode"]
            if mode == "count":
                v, msg = _num_of(kv.get(), GS._TASK_KEEP_MIN, GS._TASK_KEEP_MAX)
            elif mode == "days":
                v, msg = _num_of(dv.get(), GS._TASK_DAYS_MIN, GS._TASK_DAYS_MAX)
            else:
                v, msg = 1, ""
            if msg:
                st2["ok"] = False
                err_lbl.configure(text="保留条数不合法：" + msg if mode == "count"
                                  else "保留天数不合法：" + msg)
                prev_lbl.configure(text="")
                _set_ok(False, 0)
                return
            # 去抖之后才算预览（dry_run 只扫 manifest，不会删任何东西）
            try:
                if mode == "count":
                    pv = TASK.cleanup_preview(keep_count=v, keep_ids=keep_ids)
                elif mode == "days":
                    pv = TASK.cleanup_preview(keep_days=v, keep_ids=keep_ids)
                else:
                    pv = TASK.cleanup_preview(keep_count=0, keep_days=0,
                                              keep_ids=keep_ids)
            except Exception as exc:                  # noqa: BLE001
                err_lbl.configure(text="无法计算清理数量：%s" % exc)
                _set_ok(False, 0)
                return
            n = int(pv.get("remove_count") or 0)
            err_lbl.configure(text="")
            if n <= 0:
                prev_lbl.configure(text="没有需要清理的记录")
                _set_ok(False, 0)
                return
            st2["ok"] = True
            st2["val"] = v
            prev_lbl.configure(
                text="将删除 %d 条记录，保留 %d 条（当前选中记录自动保留）"
                     % (n, int(pv.get("keep_count") or 0)))
            _set_ok(True, n)

        def _set_ok(on, n):
            ok = getattr(dlg, "_ok_btn", None)
            if ok is None:
                return
            try:
                app.btn_text(ok, ("删除 %d 条记录" % n) if n > 0 else "删除 0 条记录")
                app.btn_enable(ok, bool(on))
            except Exception:
                pass

        def _schedule(*_a):
            try:
                if st2["after"] is not None:
                    dlg.after_cancel(st2["after"])
            except Exception:
                pass
            st2["after"] = dlg.after(150, _tick)

        def _tick():
            st2["after"] = None
            try:
                if not dlg.winfo_exists():
                    return
            except Exception:
                return
            _update()

        try:
            kv.trace_add("write", _schedule)
            dv.trace_add("write", _schedule)
        except Exception:
            pass

        def _do_clean():
            if not st2["ok"]:
                return
            mode = st2["mode"]
            v = st2["val"]
            if mode == "count":
                got = TASK.cleanup(keep_count=v, keep_ids=keep_ids)
                pol = dict(cur, mode="count", keep=v)
            elif mode == "days":
                got = TASK.cleanup(keep_days=v, keep_ids=keep_ids)
                pol = dict(cur, mode="days", days=v)
            else:
                got = TASK.cleanup(keep_ids=keep_ids)
                pol = None
            # 设置只记「以后默认怎么保留」；「全部清理」是一次性动作，不写回设置
            if pol is not None:
                try:
                    app.task_history = dict(pol)
                    app.save_settings()
                except Exception:
                    pass
            n = len(got.get("removed") or [])
            app._log("清理作业历史：删除 %d 条记录（成品一个没动）" % n)
            app._notify("已清理 %d 条记录（成品未动）" % n, "ok")
            if got.get("errors"):
                app._log("  有 %d 条删不掉，已保留" % len(got["errors"]), "err")
                app._notify("有 %d 条删不掉，已保留" % len(got["errors"]), "warn")
            try:
                dlg.destroy()
            except Exception:
                pass
            _reload()

        app._sheet_foot(dlg, body, ok_text="删除 0 条记录", on_ok=_do_clean,
                        cancel_text="取消")
        if getattr(dlg, "_ok_btn", None) is not None:
            app._btn_tone(dlg._ok_btn, "danger")
        _paint_rows()
        _update()
        app._sheet_done(dlg, grab=True, focus=getattr(dlg, "_cancel_btn", None))
        st2["schedule"] = _schedule
        st["clean_dlg"] = st2
        return dlg

    # ------------------------------------------------ U05 ③ 复制命令 / 配置
    def _exe_for_cmd():
        """命令首段与源码脚本：打包态用自身 exe，源码态用 python + main.py。"""
        if getattr(sys, "frozen", False):
            return sys.executable, None
        root = P.app_dir()
        script = os.path.join(root, "src", "main.py")
        return sys.executable, (script if os.path.isfile(script) else None)

    def _clip(text, ok_msg, extra=""):
        """写剪贴板；成功/失败都 toast + 记日志，绝不静默失败。"""
        try:
            app.root.clipboard_clear()
            app.root.clipboard_append(text)
            try:
                app.root.update_idletasks()
            except Exception:
                pass
        except Exception as exc:                      # noqa: BLE001
            app._notify("复制失败：剪贴板不可用", "err")
            app._log("复制到剪贴板失败：%s" % exc, "err")
            return False
        app._notify(ok_msg + (extra or ""), "ok")
        return True

    def _copy_command():
        job = st["job"]
        if job is None:
            return
        exe, script = _exe_for_cmd()
        r = TASK.cli_command(job, exe, script_path=script)
        if r.get("too_long"):
            app._notify("文件较多，命令超过命令行长度限制，请改用“复制本次配置”", "warn")
            return
        if not r.get("text"):
            app._notify("生成命令失败：%s"
                        % ("；".join(r.get("warnings") or []) or "原因未知"), "err")
            return
        if _clip(r["text"], "已复制本次命令"):
            if r.get("warnings"):
                app._log("复制的命令附注：" + "；".join(r["warnings"]))

    def _copy_config():
        job = st["job"]
        if job is None:
            return
        try:
            txt = TASK.job_config_text(job)
        except Exception as exc:                      # noqa: BLE001
            app._notify("生成配置失败：%s" % exc, "err")
            return
        extra = ""
        if bool(getattr(job.spec, "env_partial", False)):
            extra = "（旧记录缺少部分参数，已复制现有环境信息）"
        _clip(txt, "已复制本次配置", extra)


    # ---------------------------------------------------------------- 页脚
    # U03（Batch10 10F）：底部动作区原来是 5 颗并排 + 关闭，640 最小宽度下
    # 只剩 ~48px 余量；一旦「重试失败」带上数量后缀（重试失败 12）或系统
    # 缩放 125%/150%，单排就挤压错位。而且五颗里「打开输出目录」用 text
    # 蓝色链接级、其余四颗 secondary 描边，混排时基线与重量不一致，
    # 看起来像几个软件拼起来的。
    #
    # 按报告推荐 A 收敛为 **两颗 secondary + 一颗「更多 ▾」**：
    #   · 常驻：重试失败（会带数量）、导出报告——本窗最高频的两件
    #   · 菜单：重试未完成、打开输出目录、——分隔线——、清理历史（危险色）
    # 从 5+1 降为 2+菜单+1，640 宽余量充足，且主要/次要/危险三层清楚。
    #
    # 为什么不改成两行换行（报告方案 B）：本窗高度也有最小限制（440），
    # 页脚长高会挤掉列表可视行数；而「清理历史」本来就不该和日常动作并排——
    # 五颗里混一颗不可撤销的，误点代价最高。收进菜单比排开更安全。
    # 2026-12-26（用户）：「去掉关闭按钮」——`_sheet_foot` 默认会给一颗「关闭」，
    # 传 None 明确不要；Esc 与标题栏 X 仍在（`open_window` 里已绑）。
    # 同时：「任务中心界面的所有按钮与主题样式、按钮保持一致」——页脚容器底色
    # 是 `_sheet_foot` 用 main.PAPER(=bg 令牌) 画的，而本模块的 PAPER 是
    # surface 令牌（白），两者不同 → 按钮白底浮在灰页脚上。按钮与容器一律
    # 取 `pal["bg"]`，和其它所有二级窗（`_sheet_foot` 里的 cancel/ok/action）
    # 完全同一套令牌。
    FOOT_BG = pal["bg"]
    foot = app._sheet_foot(win, body, cancel_text=None)
    acts = tk.Frame(foot, bg=FOOT_BG)
    acts.pack(side="left")
    btns = {}

    def _popup_more(b):
        """在「更多 ▾」按钮下沿弹出菜单。"""
        try:
            more_menu.tk_popup(b.winfo_rootx(),
                               b.winfo_rooty() + b.winfo_height() + 2)
        finally:
            try:
                more_menu.grab_release()
            except Exception:
                pass

    more_menu = app._menu(win)
    more_menu.add_command(label="重试未完成", command=lambda: _retry(True))
    more_menu.add_command(label="打开输出目录", command=_open_dir)
    # U05 ③：复制本次命令 / 本次配置（并进 U03 收敛后的「更多 ▾」菜单）
    more_menu.add_command(label="复制本次命令", command=_copy_command)
    more_menu.add_command(label="复制本次配置", command=_copy_config)
    more_menu.add_separator()
    # 「清理历史」用危险色：它是这一窗里唯一不可撤销的动作（会删作业记录），
    # 以前和四颗日常动作并排、同样描边同样重量，误点代价最高却最不显眼。
    # 收进菜单 + 红色，等于"要两层动作才碰得到"，比排开更安全。
    more_menu.add_command(label="清理历史", command=_clean, foreground=DANGER)

    for key, text, _cmd in (("retry", "重试失败", lambda: _retry(False)),
                            ("export", "导出报告", _export),
                            ("more", "更多 ▾", None)):
        if key == "more":
            b = app._button(acts, text, None, level="secondary", size="s",
                            surface=FOOT_BG)
            b._gw["cmd"] = lambda _b=b: _popup_more(_b)
        else:
            b = app._button(acts, text, _cmd, level="secondary", size="s",
                            surface=FOOT_BG)
        b.pack(side="left", padx=(0, p(6)))
        btns[key] = b
    # 兼容旧调用点（`btns["retry_all"]` / `btns["dir"]` / `btns["clean"]`）：
    # 这三项现在没有独立按钮了，`_sync()` 里对它们的 btn_enable/btn_text
    # 必须改为操作菜单项，否则会拿到 None 直接抛异常。
    st["btns"] = btns
    st["menu"] = more_menu

    # ---------------------------------------------------------------- 渲染
    def _reload():
        # U05：默认上限 500（原来固定 60）——搜索结果要覆盖所有保留记录，
        # 不能只搜最近 60 条。
        st["all_jobs"] = TASK.history()
        _apply_search()
        ids = [j["id"] for j in st["jobs"]]
        if not ids:
            _select(None)
        elif st["sel"] not in ids:
            _select(ids[0])

    # ---------------------------------------------- U05 ② 搜索（去抖 180ms）
    _kw_after = {"id": None}

    def _apply_search():
        """按当前关键词重算左侧列表（不重读磁盘：用 st["all_jobs"]）。

        `st["jobs"]` 是「过滤后的可见记录」，供 `_render_jobs` 与键盘导航的
        `_visible_ids()` 用；`st["all_jobs"]` 留着不动，清空关键词即恢复。
        """
        kw = (st.get("keyword") or "").strip()
        if kw:
            st["jobs"] = TASK.search_jobs(keyword=kw, rows=st.get("all_jobs") or [])
        else:
            st["jobs"] = list(st.get("all_jobs") or [])
        _render_jobs()
        # 命中后若原来选中的还在，保持不动；不在就选第一条（避免右侧残留已
        # 被过滤掉的旧详情——报告要求「无命中时右侧清空不显示旧详情」）。
        # 关键词变了而选中项没变时，**右栏明细也要按新关键词重算**——
        # 否则右栏还是上一次关键词的结果，与左栏「命中 N 个文件」对不上。
        ids = [j["id"] for j in st["jobs"]]
        if st["sel"] not in ids:
            _select(ids[0] if ids else None)
        else:
            _render_rows()

    def _on_kw_change(*_a):
        """输入变化：去抖 180ms 再搜（报告 U05.3② 明确要求）。"""
        try:
            st["kw_ph"].place_forget() if (st["kw_var"].get() or "") else \
                st["kw_ph"].place(x=p(6), rely=0.5, anchor="w")
        except Exception:
            pass
        try:
            st["kw_clear"].set_enabled(bool(st["kw_var"].get()))
        except Exception:
            pass
        try:
            if _kw_after["id"] is not None:
                win.after_cancel(_kw_after["id"])
        except Exception:
            pass
        _kw_after["id"] = win.after(180, _kw_fire)

    def _kw_fire():
        _kw_after["id"] = None
        kw = (st["kw_var"].get() or "").strip()
        if kw == (st.get("keyword") or ""):
            return
        st["keyword"] = kw
        _apply_search()

    def _kw_clear_now():
        try:
            if _kw_after["id"] is not None:
                win.after_cancel(_kw_after["id"])
        except Exception:
            pass
        _kw_after["id"] = None
        try:
            st["kw_var"].set("")
        except Exception:
            pass
        try:
            st["kw_ph"].place(x=p(6), rely=0.5, anchor="w")
        except Exception:
            pass
        try:
            st["kw_clear"].set_enabled(False)
        except Exception:
            pass
        if (st.get("keyword") or "") or (st.get("jobs") or []) != \
                (st.get("all_jobs") or []):
            st["keyword"] = ""
            _apply_search()
        # 清空后尽量保持原选中项（`_apply_search` 已按 st["sel"] 判断）；
        # 若清空前根本没有选中（例如被筛选弄丢），这里补选第一条——
        # 否则列表回来了而右栏还是空的，看着像"清空把内容弄没了"。
        ids = [j["id"] for j in st["jobs"]]
        if st.get("sel") not in ids:
            _select(ids[0] if ids else None)
        try:
            st["kw_entry"].focus_set()
        except Exception:
            pass

    def _kw_focus():
        """Ctrl+F：聚焦搜索框并全选当前内容。"""
        try:
            st["kw_entry"].focus_set()
            st["kw_entry"].selection_range(0, "end")
            st["kw_entry"].icursor("end")
        except Exception:
            pass
        return "break"

    st["_kw_clear"] = _kw_clear_now
    st["_kw_focus"] = _kw_focus
    st["_kw_fire"] = _kw_fire
    try:
        kvar.trace_add("write", _on_kw_change)
    except Exception:
        pass
    kentry.bind("<Return>", lambda e: (_kw_fire(), "break")[1])
    kentry.bind("<Escape>", lambda e: (
        (_kw_clear_now(), "break")[1] if (st["kw_var"].get() or "") else "break")[1])
    try:
        kclear._command = _kw_clear_now
    except Exception:
        try:
            kclear.bind("<Button-1>", lambda e: (_kw_clear_now(), "break")[1])
        except Exception:
            pass
    try:
        kclear.set_enabled(False)
    except Exception:
        pass

    def _render_jobs():
        for w in llist.winfo_children():
            w.destroy()
        if not st["jobs"]:
            if (st.get("keyword") or "").strip():
                # 有搜索关键词且无命中：说清楚是"没找到"，不是"没有历史"
                tk.Label(llist, text="没有找到匹配的批次或文件。",
                         font=app.f_ui_xs, fg=FAINT, bg=left_bg, anchor="w",
                         justify="left", wraplength=p(210)).pack(
                             fill="x", padx=p(12), pady=p(10))
            else:
                tk.Label(llist, text="（暂无记录）", font=app.f_ui_xs, fg=FAINT,
                         bg=left_bg, anchor="w").pack(fill="x", padx=p(12), pady=p(10))
            return
        kw = (st.get("keyword") or "").strip()
        for j in st["jobs"]:
            _job_card(j, kw)

    def _job_card(j, kw=""):
        """U05 ①：一条记录 3 行（文种徽标+批次名+成功率 / 文件数+耗时 / 输出位置）。

        为什么是自绘 Frame 而不是 Treeview：与 N05 键盘导航同一套模型——
        每行是多行复合内容 + 左侧 2px 选中条，Treeview 做不出这个层次。
        """
        stt = j.get("stats") or {}
        on = (j["id"] == st["sel"])
        bg = pal["selection"] if on else left_bg
        row = tk.Frame(llist, bg=bg, cursor="hand2")
        row.pack(fill="x")
        mk = tk.Frame(row, bg=SEAL if on else bg, width=p(2))
        mk.pack(side="left", fill="y")
        box = tk.Frame(row, bg=bg)
        box.pack(side="left", fill="x", expand=True, padx=(p(9), p(8)),
                 pady=(p(7), p(7)))

        # ---- 第 1 行：文种徽标 + 成功率（批次名提到下一行全文显示）
        r1 = tk.Frame(box, bg=bg)
        r1.pack(fill="x")
        kind_text = stt.get("kind_text") or "文种未记录"
        try:
            kf = tkfont.Font(font=app.f_ui_xs)
        except Exception:
            kf = None
        # 徽标：surface2 底 + text 色（报告：不靠颜色区分语义）。
        # 宽度只有 250px 左栏，`混合（通知 10、请示 2）` 这种长文种必须走
        # **紧凑文案**（报告 U05.5：「混合时左侧紧凑文案不溢出 250 px」）：
        # 徽标写「混合 N 种」，完整构成在右侧详情与悬停 tooltip 里。
        kinds = stt.get("kinds") or {}
        named = [k for k in kinds if k]
        if kind_text.startswith("混合（") and len(named) > 1:
            kind_badge = "混合 %d 种" % len(named)
        elif not named and kinds:
            kind_badge = "文种未记录"
        else:
            kind_badge = _clip_mid(kind_text, p(80), kf) if kf else kind_text
        kb = tk.Label(r1, text=kind_badge,
                      font=app.f_ui_xs, fg=INK, bg=pal["surface2"],
                      padx=p(4), pady=p(1))
        kb.pack(side="left")
        # 成功率：100% 用 ok，<100% 用 warn，进行中用 text_muted（不绿/红误导）
        rate_text = stt.get("success_text") or "—"
        rt = stt.get("success_rate")
        if not stt.get("finished", True):
            rfg = MUTED
        elif rt == 100:
            rfg = pal.get("ok", INK)
        else:
            rfg = pal.get("warn", INK)
        rl = tk.Label(r1, text=rate_text, font=app.f_ui_xs, fg=rfg, bg=bg)
        rl.pack(side="right")

        # ---- 批次名独占一行、全文显示（原来是和徽标/成功率挤一行再中间截断，
        # 250px 左栏里只剩 118px → 显示成「202…）…）」，用户反馈「文字展示不全」）。
        # 不再 `_clip_mid`：wrap 换行 + tooltip 全文兜底，多长都看得到。
        nm_text = j.get("name") or j.get("id") or ""
        nl = tk.Label(box, text=nm_text, font=app.f_ui_s,
                      fg=INK if on else MUTED, bg=bg, anchor="w",
                      justify="left", wraplength=p(250) - p(22))
        nl.pack(fill="x", pady=(p(1), 0))

        # ---- 第 2 行：文件 N · 耗时（或已用）
        total = stt.get("total", j.get("total", 0))
        dur = stt.get("duration_text") or "0 秒"
        hit = int(j.get("match_count") or 0)
        if kw and hit:
            r2_text = "文件 %d · 耗时 %s · 命中 %d 个文件" % (total, dur, hit)
        else:
            r2_text = "文件 %d · 耗时 %s" % (total, dur)
        if not stt.get("finished", True):
            r2_text = "文件 %d · %s" % (total, dur)
        r2 = tk.Label(box, text=r2_text, font=app.f_ui_xs, fg=FAINT, bg=bg,
                      anchor="w")
        r2.pack(fill="x")

        # ---- 第 3 行：输出位置。左栏定宽后 p(250) 是真实列宽；输出路径
        # 仍然一行放不下，改为**换行**显示全文（原来中间截断，用户反馈
        # 「文字展示不全」）；悬停 tooltip 仍保留完整「批次名 + 路径」。
        out_dir = stt.get("out_dir") or ""
        if stt.get("out_exists", False):
            r3_text = "输出 " + out_dir
        else:
            r3_text = "输出目录已不存在"
        r3 = tk.Label(box, text=r3_text, font=app.f_ui_xs, fg=FAINT, bg=bg,
                      anchor="w", justify="left", wraplength=p(250) - p(22))
        r3.pack(fill="x")
        # 实际列宽 = Canvas 宽 - 条子 - 选中条 - 内边距，比常量 p(250)-p(22) 窄几像素。
        # 按 box 实际宽度回填 wraplength，避免最后几个字被右边界切出去。
        # 批次名 nl 也一起回填（同一列宽），长批次名换行、绝不切字。
        def _r3_wrap(_e=None, _b=box, _l=r3, _n=nl):
            try:
                if not _b.winfo_exists():
                    return
                w = _b.winfo_width()
                if w <= 40:
                    return
                for lb in (_l, _n):
                    if lb.winfo_exists() and int(lb.cget("wraplength")) != w:
                        lb.configure(wraplength=w)
            except Exception:
                pass
        box.bind("<Configure>", _r3_wrap, add="+")

        kids = [r1, r2, r3, nl, rl, kb] + list(r1.winfo_children())
        for w in [row, box] + kids:
            w.bind("<Button-1>", lambda e, jid=j["id"]: _select(jid))
            # U05：完整值放 tooltip——卡片被中间截断后，悬停能看全
            if out_dir and w in (r3, box):
                _tip(w, "%s\n%s" % (j.get("name") or j["id"], out_dir))
        # 批次名现在全文换行显示（不再截断）；仍留 tooltip 给极窄窗口下被折成
        # 多行的长名——悬停看单行全文。
        if nm_text:
            _tip(nl, nm_text)
        if kind_badge != kind_text:
            _tip(kb, kind_text)
        tk.Frame(llist, bg=LINE, height=1).pack(fill="x")

    def _tip(widget, text):
        """轻量 tooltip（复用主窗的 Tooltip；没有就静默跳过）。"""
        try:
            import main as _m
            _m.Tooltip(widget, text, app)
        except Exception:
            pass

    def _select(job_id):
        st["sel"] = job_id
        _render_jobs()
        _render_rows()

    # ------------------------------------------------------ N05 键盘导航
    # 报告 N05：列表行只绑了 <Button-1>/<Double-Button-1>，整窗没有方向键、
    # 没有 takefocus、没有焦点环——纯键盘用户进不了列表，读屏也读不到。
    #
    # 为什么不用 ttk.Treeview/Listbox：这个列表每行是两行文字（名字 + 摘要）
    # 加左侧 2px 选中标记，Treeview 做不出这个层次，Listbox 只能单行文本；
    # 换控件等于把已经验收过的 11 套主题样式与几何基线全推翻。
    # 所以走"自绘 + 键盘模型"：容器 takefocus，方向键移动 st["sel"] 并重绘，
    # 焦点环自己画在容器上（不靠系统默认虚线框，那在高对比主题下看不见）。
    #
    # 关键取舍：**焦点在容器上，不在行上**。行是 Frame，Windows 上 Frame 拿不到
    # 键盘焦点（除非逐个 takefocus，那样 Tab 会在几十行之间跳，反而更难用）。
    # 容器持有焦点 + 内部维护"当前选中行"是列表控件的标准做法。
    _kb = {"focus": False}

    def _visible_ids():
        return [j["id"] for j in (st.get("jobs") or [])]

    def _move(step):
        """把选中项上下移动 step 个；到头就停住，不绕回。

        为什么不绕回：列表可能几十条，用户按 Up 到顶后再按一次就跳到最后一条，
        会以为"按键失灵"或"选错了"。文件管理器、资源管理器都是到头停住。
        """
        ids = _visible_ids()
        if not ids:
            return "break"
        cur = st.get("sel")
        if cur not in ids:
            st["sel"] = ids[0] if step > 0 else ids[-1]
        else:
            i = ids.index(cur)
            st["sel"] = ids[max(0, min(len(ids) - 1, i + step))]
        _select(st["sel"])
        _ensure_visible()
        return "break"

    def _edge(which):
        ids = _visible_ids()
        if not ids:
            return "break"
        _select(ids[0] if which == "home" else ids[-1])
        _ensure_visible()
        return "break"

    def _ensure_visible():
        """把选中行滚进可视区（键盘移动时不做的话，选中项会跑到视野外）。"""
        try:
            lcv.update_idletasks()
            kids = [w for w in llist.winfo_children()
                    if isinstance(w, tk.Frame) and w.winfo_height() > 4]
            if not kids:
                return
            ids = _visible_ids()
            cur = st.get("sel")
            if cur not in ids:
                return
            # 行与 job 的对应：渲染时按 len(jobs) 顺序，中间夹了 1px 分隔线
            idx = ids.index(cur)
            rows = [w for w in kids if w.winfo_height() > 10]
            if idx >= len(rows):
                return
            row = rows[idx]
            top = row.winfo_y()
            bot = top + row.winfo_height()
            total = max(1, llist.winfo_reqheight())
            view = max(1, lcv.winfo_height())
            if total <= view:
                return
            y0 = lcv.canvasy(0)
            if top < y0:
                lcv.yview_moveto(top / float(total))
            elif bot > y0 + view:
                lcv.yview_moveto((bot - view) / float(total))
        except Exception:
            pass

    def _enter():
        """回车/空格：在右栏打开当前选中批次的**第一份可打开产物**。

        语义与列表里的双击保持同一条路（`app._safe_open`），但目标改为右栏
        第一条可打开的行——因为键盘用户在左栏选完批次后，下一步自然是
        "看这份结果"，而双击某一行需要鼠标定位到具体行。
        没有可打开目标时什么都不做（不弹错误框，避免键盘误触打断）。
        """
        job = st.get("job")
        if job is None:
            return "break"
        try:
            for r in (st.get("visible") or st.get("rows") or []):
                t = r.get("dst") if r.get("can_open") else r.get("src")
                if t and os.path.exists(t):
                    app._safe_open(t)
                    return "break"
        except Exception:
            pass
        return "break"

    def _on_focus_in(_e=None):
        _kb["focus"] = True
        _paint_focus()
        # 焦点进入时若还没选中任何一条，自动选第一条——「焦点在哪，
        # 选中就在哪」是列表控件的默认手感；否则焦点进来了却没有选中项，
        # 用户按方向键才突然冒出选中，像跳了一下。
        if st.get("sel") not in _visible_ids():
            ids = _visible_ids()
            if ids:
                _select(ids[0])
                _ensure_visible()
        return "break"

    def _on_focus_out(_e=None):
        _kb["focus"] = False
        _paint_focus()
        return "break"

    def _paint_focus():
        """画/擦容器焦点环。用 FOCUS 令牌，高对比主题下也看得见。"""
        try:
            lcv.configure(highlightthickness=2 if _kb["focus"] else 0,
                          highlightbackground=pal.get("focus", SEAL),
                          highlightcolor=pal.get("focus", SEAL))
        except Exception:
            pass

    # 容器本身可 Tab 到；`takefocus=1` 让 Tab 序列能停在列表上
    try:
        lcv.configure(takefocus=1)
        llist.configure(takefocus=0)
    except Exception:
        pass
    lcv.bind("<FocusIn>", _on_focus_in, add="+")
    lcv.bind("<FocusOut>", _on_focus_out, add="+")
    lcv.bind("<Up>", lambda e: _move(-1))
    lcv.bind("<Down>", lambda e: _move(1))
    lcv.bind("<Prior>", lambda e: _move(-8))       # PageUp
    lcv.bind("<Next>", lambda e: _move(8))         # PageDown
    lcv.bind("<Home>", lambda e: _edge("home"))
    lcv.bind("<End>", lambda e: _edge("end"))
    lcv.bind("<Return>", lambda e: _enter())
    lcv.bind("<KP_Enter>", lambda e: _enter())
    lcv.bind("<space>", lambda e: _enter())
    # 鼠标点进列表也要把键盘焦点给它，否则"点了一下再按方向键没反应"
    lcv.bind("<Button-1>", lambda e: (lcv.focus_set(), "break")[1], add="+")
    st["_kb"] = _kb
    st["_move"] = _move
    st["_edge"] = _edge
    st["_enter"] = _enter
    st["_paint_focus"] = _paint_focus

    # 右侧明细也要能键盘滚动（报告 N05：「右侧明细列表支持键盘滚动」）。
    # 右栏只读，不设选中项，所以只接翻页/首尾，不接 Up/Down ——
    # Up/Down 用在只读区会和左栏的方向键语义打架（用户不知道该动哪边）。
    try:
        rcv.configure(takefocus=1)
    except Exception:
        pass

    def _rscroll(frac_or_units, by_units=True):
        def h(_e=None):
            try:
                if by_units:
                    rcv.yview_scroll(frac_or_units, "units")
                else:
                    rcv.yview_moveto(frac_or_units)
            except Exception:
                pass
            return "break"
        return h
    rcv.bind("<Prior>", _rscroll(-8))
    rcv.bind("<Next>", _rscroll(8))
    rcv.bind("<Home>", _rscroll(0.0, by_units=False))
    rcv.bind("<End>", _rscroll(1.0, by_units=False))
    rcv.bind("<Button-1>", lambda e: (rcv.focus_set(), "break")[1], add="+")

    def _render_rows():
        for w in rlist.winfo_children():
            w.destroy()
        del _wrap_lbls[2:]          # 只留 title/sub 两个常驻 Label；明细行重建时重新登记
        st["rows"] = []
        st["job"] = None
        if not st["sel"]:
            empty.pack(fill="both", expand=True)
            st["title"].configure(text="")
            st["sub"].configure(text="")
            st["count"].configure(text="")
            _sync()
            return
        job = J.load(st["sel"])
        if job is None:
            empty.pack(fill="both", expand=True)
            st["title"].configure(text="这条记录已经不在了")
            st["sub"].configure(text="可能已被「清理历史」删掉，刷新一下列表。")
            st["count"].configure(text="")
            _sync()
            return
        empty.pack_forget()
        st["job"] = job
        st["rows"] = TASK.item_rows(job)
        env = job.to_dict().get("environment") or {}
        st["title"].configure(text="%s · %d 份" % (job.id, job.total()))
        stt = TASK.job_stats(job)
        # U05 ①：详情标题区补充「成功率 …（已完成 a / 有效 b，已跳过 c）· 文种 …」。
        # 与左侧记录卡、导出报告同源（`job_stats` 一份实现）。
        c = stt.get("counts") or {}
        rl = "成功率 %s（已完成 %d / 有效 %d，已跳过 %d）" % (
            stt.get("success_text") or "—", int(stt.get("done") or 0),
            int(stt.get("effective") or 0), int(c.get(J.SKIPPED, 0)))
        if not stt.get("finished", True):
            rl = "进度 %s（已完成 %d / 有效 %d，已跳过 %d）" % (
                stt.get("success_text") or "—", int(stt.get("done") or 0),
                int(stt.get("effective") or 0), int(c.get(J.SKIPPED, 0)))
        # 2026-12-26：文种原来和「成功率 …」挤在同一行（`… · 文种 混合（…）`），
        # 折行时会出现「· 文种」和值被拆开（实测 `_phys_task.png`）。现在文种
        # 独占一行，四行结构固定，怎么折都不会拆字段名与值。
        st["sub"].configure(
            text="%s    标准 %s    规则 %s\n%s\n文种 %s\n输出 %s"
                 % ((job.created or "-").replace("T", " "),
                    env.get("preset_key") or "-",
                    (env.get("rule_hash") or "-")[:8],
                    rl, stt.get("kind_text") or "文种未记录",
                    stt.get("out_dir") or J.DEFAULT_OUT_TEXT))
        kw = (st.get("keyword") or "").strip()
        rows = TASK.filter_rows(st["rows"], st["status"], kw)
        st["visible"] = rows
        if kw or st["status"]:
            st["count"].configure(text="显示 %d / %d 项" % (len(rows), len(st["rows"])))
        else:
            st["count"].configure(text="")
        # 换行宽度必须在「0 行提前 return」之前重算：原来只在函数末尾调，
        # 筛选到 0 行时直接 return，title/sub 就停在旧宽度（甚至首次渲染时
        # 的 p(160) 地板值）。
        try:
            _wrap_to(rcv.winfo_width())
        except Exception:
            pass
        if not rows:
            msg = ("当前批次没有匹配的文件。"
                   if kw else "这个筛选条件下没有记录。")
            tk.Label(rlist, text=msg, font=app.f_ui_xs,
                     fg=FAINT, bg=PAPER, anchor="w").pack(fill="x", pady=p(10))
            _sync()
            return
        for r in rows:
            _row(r)
        # 明细行重建后 _wrap_lbls 里多了新登记的 Label，再刷一次；并挂一个
        # after_idle 兜住「此刻 rcv 还没布局好、宽=1」的时序。
        try:
            _wrap_to(rcv.winfo_width())

            def _later(_w=win):
                try:
                    if _w.winfo_exists():
                        _wrap_to(right.winfo_width())
                except Exception:
                    pass
            win.after_idle(_later)
        except Exception:
            pass
        _sync()

    def _row(r):
        fg = tone_of(r["status"])
        box = tk.Frame(rlist, bg=PAPER)
        box.pack(fill="x", pady=(0, p(2)))
        # 2026-12-26（用户：「文字展示不全」）：原来先 pack 文件名（expand=True）
        # 再 pack 状态/耗时两列 → 文件名一长就把后两列挤出右边界，状态与耗时
        # 完全看不见（`_phys_task.png` 实测文件名在右边界被切断、两列不可见）。
        # 现在固定列先从右侧 pack 占位（pack 先到先得宽度），文件名拿剩余宽
        # 并换行全文显示：两列永远可见、贴着右沿对齐。
        sec_l = tk.Label(box,
                         text=("%.1fs" % (r["seconds"] or 0)) if r["seconds"] else "",
                         font=app.f_ui_xs, fg=FAINT, bg=PAPER, width=6,
                         anchor="e")
        sec_l.pack(side="right")
        st_l = tk.Label(box, text=r["status_cn"], font=app.f_ui_xs, fg=fg,
                        bg=PAPER, width=8, anchor="e")
        st_l.pack(side="right", padx=(p(6), p(8)))
        nm_l = tk.Label(box, text=r["name"], font=app.f_ui_s, fg=INK, bg=PAPER,
                        anchor="w", justify="left", wraplength=p(400))
        nm_l.pack(side="left", fill="x", expand=True)

        def _row_wrap(_e=None, _b=box, _n=nm_l, _s=st_l, _t=sec_l):
            """文件名按「列宽 − 状态列 − 耗时列」回填 wraplength（长名换行，
            全文可见；不再被右边界切断）。只在数值真变了才 configure，
            否则 Label 高度变化 → box Configure → 再次进来会抖。"""
            try:
                if not (_b.winfo_exists() and _n.winfo_exists()):
                    return
                bw = _b.winfo_width()
                if bw <= 1:
                    return
                rest = bw - _s.winfo_width() - _t.winfo_width() - p(14)
                n = max(p(120), rest)
                if int(_n.cget("wraplength")) != n:
                    _n.configure(wraplength=n)
            except Exception:
                pass
        box.bind("<Configure>", _row_wrap, add="+")
        detail = r["error"] or (("校验：%s" % r["verdict"]) if r["verdict"] else "")
        if detail:
            lb = tk.Label(rlist, text="      " + detail, font=app.f_ui_xs,
                          fg=fg if r["error"] else FAINT, bg=PAPER, anchor="w",
                          justify="left", wraplength=p(400))
            lb.pack(fill="x")
            _wrap_lbls.append(lb)
        target = r["dst"] if r["can_open"] else r["src"]
        if target and os.path.exists(target):
            for w in [box] + list(box.winfo_children()):
                w.configure(cursor="hand2")
                w.bind("<Double-Button-1>", lambda e, t=target: app._safe_open(t))
        tk.Frame(rlist, bg=LINE, height=1).pack(fill="x")

    def _sync():
        job = st["job"]
        n_fail = len(TASK.failed_plan(job)) if job is not None else 0
        n_all = len(TASK.retry_plan(job)) if job is not None else 0
        app.btn_enable(btns["retry"], bool(n_fail))
        app.btn_text(btns["retry"], ("重试失败 %d" % n_fail) if n_fail else "重试失败")
        app.btn_enable(btns["export"], job is not None)
        # U03：这三项已收进「更多 ▾」菜单，没有独立按钮了。
        # 菜单项的启用态走 entryconfigure(state=...)，数量后缀写进 label。
        # 危险色「清理历史」只在确认后动作，禁用时靠 disabledforeground（走 FAINT 令牌）。
        _mstate = lambda on: "normal" if on else "disabled"
        try:
            more_menu.entryconfigure(0, state=_mstate(bool(n_all)),
                                     label=("重试未完成 %d" % n_all) if n_all
                                           else "重试未完成")
            more_menu.entryconfigure(1, state=_mstate(
                bool(job is not None and TASK.output_dirs([job]))))
            # U05：索引重排——2 复制本次命令 / 3 复制本次配置 / 4 分隔线 / 5 清理历史
            more_menu.entryconfigure(2, state=_mstate(bool(job is not None)))
            more_menu.entryconfigure(3, state=_mstate(bool(job is not None)))
            more_menu.entryconfigure(5, state=_mstate(bool(st["all_jobs"])))
        except Exception:
            pass

    def _pick_status(key):
        st["status"] = key or ""
        # 下拉框只负责改筛选值；若外部（测试/键盘）直接调 _pick_status，也要把
        # 下拉框的显示同步到对应标签，避免「筛了但下拉框还写着全部」。
        try:
            for _lbl, _k in ((l, k) for k, l in TASK.STATUS_FILTERS):
                if _k == st["status"]:
                    if status_cb.get() != _lbl:
                        status_cb.set(_lbl)
                    break
        except Exception:
            pass
        _render_rows()

    # ---------------------------------------------------------------- 启动
    _reload()
    win.bind("<F5>", lambda e: (_reload(), "break")[1])
    # U05 ②：Ctrl+F 聚焦搜索（并全选）；Esc 有内容先清空、不关窗。
    try:
        win.bind("<Control-f>", lambda e: _kw_focus())
        win.bind("<Control-F>", lambda e: _kw_focus())
    except Exception:
        pass
    # 整窗 Esc：交给 open_window 的关闭逻辑前先问搜索框——有内容就只清空。
    # 这条绑定用 add="+" 抢在原关闭绑定之前（先绑先跑），并由 `_kw_clear_now`
    # 返回 "break" 阻断后续的处理。
    def _esc(e=None):
        if (st.get("kw_var") is not None
                and str(st["kw_var"].get() or "").strip()):
            _kw_clear_now()
            return "break"
        if st.get("_close") is not None:
            st["_close"]()
        return "break"
    st["_esc"] = _esc
    return body


def open_window(app):
    """入口：开一张任务中心（同 id 只开一张，重复调用就提到最前）。"""
    win = getattr(app, "task_win", None)
    if win is not None and win.winfo_exists():
        try:
            win.deiconify()
            win.lift()
            win.focus_set()
        except Exception:
            pass
        return win
    win = app._sheet("任务中心", 900, 580, resizable=True, remember="task")
    app.task_win = win
    try:
        build(app, win)
    except Exception as exc:                          # noqa: BLE001
        app._log("任务中心打不开：%s" % exc, "err")
        app._notify("任务中心打不开：%s" % exc, "err")
        app.task_win = None
        try:
            win.destroy()
        except Exception:
            pass
        return None

    def _close():
        app.task_win = None
        try:
            win.destroy()
        except Exception:
            pass
    _st = getattr(win, "_task", None)
    if isinstance(_st, dict):
        _st["_close"] = _close
    win.protocol("WM_DELETE_WINDOW", _close)
    # U05 ②：Esc 先看搜索框——有内容清空（不关窗），为空才关窗。
    # 用 `build()` 里存下的 `st["_esc"]`，这样两处保持同一份判断。
    def _on_esc(e=None):
        f = (_st or {}).get("_esc")
        if f is not None:
            return f()
        _close()
        return "break"
    win.bind("<Escape>", _on_esc)
    app._sheet_done(win, grab=False)
    return win
