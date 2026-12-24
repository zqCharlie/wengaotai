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
import tkinter as tk

from ..app import gw_job as J
from ..app import gw_task as TASK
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



def build(app, win):
    """在 `win` 里画出任务中心；返回 body（交给 `_sheet_foot`）。"""
    p, sp = app.px, app.sp
    pal = _pal_of(app)
    PAPER, SIDE = pal["surface"], pal["surface2"]
    INK, MUTED, FAINT = pal["text"], pal["text_muted"], pal["text_faint"]
    LINE, SEAL = pal["line"], pal["accent"]

    def tone_of(status):
        return pal.get(_TONE.get(status, "text_muted"), MUTED)

    st = {"sel": None, "status": "", "job": None, "jobs": [], "rows": []}
    win._task = st

    body = tk.Frame(win, bg=PAPER)
    body.pack(fill="both", expand=True)

    # ---------------------------------------------------------------- 顶部
    top = tk.Frame(body, bg=PAPER)
    top.pack(side="top", fill="x", padx=sp("s4"), pady=(sp("s3"), sp("s2")))
    tk.Label(top, text="任务中心", font=app.f_ui_bs, fg=INK, bg=PAPER).pack(side="left")
    tk.Label(top, text="每次排版都会留一条记录，关掉软件也还在。",
             font=app.f_ui_xs, fg=FAINT, bg=PAPER).pack(side="left", padx=(sp("s3"), 0))
    slot, cells = app._seg_ctl(top, TASK.STATUS_FILTERS,
                               lambda k: _pick_status(k), bucket="sm")
    slot.pack(side="right")
    st["seg"] = (slot, cells)

    # ---------------------------------------------------------------- 两栏
    mid = tk.Frame(body, bg=PAPER)
    mid.pack(fill="both", expand=True, padx=sp("s4"), pady=(0, sp("s2")))
    mid.rowconfigure(0, weight=1)
    mid.columnconfigure(1, weight=1)

    left_bg = SIDE
    left = tk.Frame(mid, bg=left_bg, width=p(250))
    left.grid(row=0, column=0, sticky="nsew")
    left.grid_propagate(False)
    lcv = tk.Canvas(left, bg=left_bg, highlightthickness=0, bd=0, height=1)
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
    st["title"] = tk.Label(right, text="", font=app.f_ui_b, fg=INK, bg=PAPER, anchor="w")
    st["title"].pack(fill="x")
    st["sub"] = tk.Label(right, text="", font=app.f_ui_xs, fg=FAINT, bg=PAPER,
                         anchor="w", justify="left", wraplength=p(420))
    st["sub"].pack(fill="x", pady=(p(2), p(6)))
    rcv = tk.Canvas(right, bg=PAPER, highlightthickness=0, bd=0, height=1)
    rbar = UI.ThinBar(right, command=rcv.yview, orient="vertical",
                      pal=pal, px=p, grow=False, height=1, bg=PAPER)
    rcv.configure(yscrollcommand=rbar.set)
    rbar.pack(side="right", fill="y")
    rcv.pack(side="left", fill="both", expand=True)
    rlist = tk.Frame(rcv, bg=PAPER)
    rwin = rcv.create_window(0, 0, window=rlist, anchor="nw")

    def _fit(cv, inner, item, source):
        try:
            cv.configure(scrollregion=(0, 0, inner.winfo_reqwidth(),
                                       inner.winfo_reqheight()))
            cv.itemconfigure(item, width=max(cv.winfo_width(), inner.winfo_reqwidth()))
        except Exception:
            pass
    llist.bind("<Configure>", lambda e: _fit(lcv, llist, lwin, left_bg))
    lcv.bind("<Configure>", lambda e: _fit(lcv, llist, lwin, left_bg))
    rlist.bind("<Configure>", lambda e: _fit(rcv, rlist, rwin, PAPER))
    rcv.bind("<Configure>", lambda e: _fit(rcv, rlist, rwin, PAPER))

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
        if not st["jobs"]:
            return
        keep = [st["sel"]] if st["sel"] else []

        def do():
            got = TASK.cleanup(keep_days=0, keep_ids=keep)
            app._log("清理作业历史：删除 %d 条记录（成品一个没动）" % len(got["removed"]))
            if got["errors"]:
                app._log("  有 %d 条删不掉，下次再试" % len(got["errors"]), "err")
            _reload()
        # 危险动作走统一的确认框（红字主按钮 + 说清「不删成品」）
        app._confirm("清理排版历史",
                     "只删作业记录与日志，已经排出来的稿件一个都不会动。",
                     ok_text="清理", danger=True, on_ok=do,
                     note="当前选中的这一条会保留。")

    # ---------------------------------------------------------------- 页脚
    foot = app._sheet_foot(win, body, cancel_text="关闭")
    acts = tk.Frame(foot, bg=PAPER)
    acts.pack(side="left")
    btns = {}
    for key, text, cb in (("retry", "重试失败", lambda: _retry(False)),
                          ("retry_all", "重试未完成", lambda: _retry(True)),
                          ("export", "导出报告", _export),
                          ("dir", "打开输出目录", _open_dir),
                          ("clean", "清理历史…", _clean)):
        b = app._button(acts, text, cb, level="secondary" if key != "dir" else "text",
                        size="s", surface=PAPER)
        b.pack(side="left", padx=(0, p(6)))
        btns[key] = b
    st["btns"] = btns

    # ---------------------------------------------------------------- 渲染
    def _reload():
        st["jobs"] = TASK.history(limit=60)
        _render_jobs()
        ids = [j["id"] for j in st["jobs"]]
        if not ids:
            _select(None)
        elif st["sel"] not in ids:
            _select(ids[0])

    def _render_jobs():
        for w in llist.winfo_children():
            w.destroy()
        if not st["jobs"]:
            tk.Label(llist, text="（暂无记录）", font=app.f_ui_xs, fg=FAINT,
                     bg=left_bg, anchor="w").pack(fill="x", padx=p(12), pady=p(10))
            return
        for j in st["jobs"]:
            on = (j["id"] == st["sel"])
            bg = pal["selection"] if on else left_bg
            row = tk.Frame(llist, bg=bg, cursor="hand2")
            row.pack(fill="x")
            mk = tk.Frame(row, bg=SEAL if on else bg, width=p(2))
            mk.pack(side="left", fill="y")
            box = tk.Frame(row, bg=bg)
            box.pack(side="left", fill="x", expand=True, padx=(p(9), p(8)),
                     pady=(p(7), p(7)))
            tk.Label(box, text=j["name"], font=app.f_ui_s, fg=INK if on else MUTED,
                     bg=bg, anchor="w").pack(fill="x")
            tk.Label(box, text=j["summary"], font=app.f_ui_xs, fg=FAINT,
                     bg=bg, anchor="w").pack(fill="x")
            for w in [row, box] + list(box.winfo_children()):
                w.bind("<Button-1>", lambda e, jid=j["id"]: _select(jid))
            tk.Frame(llist, bg=LINE, height=1).pack(fill="x")

    def _select(job_id):
        st["sel"] = job_id
        _render_jobs()
        _render_rows()

    def _render_rows():
        for w in rlist.winfo_children():
            w.destroy()
        st["rows"] = []
        st["job"] = None
        if not st["sel"]:
            empty.pack(fill="both", expand=True)
            st["title"].configure(text="")
            st["sub"].configure(text="")
            _sync()
            return
        job = J.load(st["sel"])
        if job is None:
            empty.pack(fill="both", expand=True)
            st["title"].configure(text="这条记录已经不在了")
            st["sub"].configure(text="可能已被「清理历史」删掉，刷新一下列表。")
            _sync()
            return
        empty.pack_forget()
        st["job"] = job
        st["rows"] = TASK.item_rows(job)
        env = job.to_dict().get("environment") or {}
        st["title"].configure(text="%s · %d 份" % (job.id, job.total()))
        st["sub"].configure(
            text="%s    标准 %s    规则 %s\n输出 %s"
                 % ((job.created or "-").replace("T", " "),
                    env.get("preset_key") or "-",
                    (env.get("rule_hash") or "-")[:8],
                    env.get("out_dir") or "默认工作区（temp/排版结果）"))
        rows = TASK.filter_rows(st["rows"], st["status"])
        st["visible"] = rows
        if not rows:
            tk.Label(rlist, text="这个筛选条件下没有记录。", font=app.f_ui_xs,
                     fg=FAINT, bg=PAPER, anchor="w").pack(fill="x", pady=p(10))
            _sync()
            return
        for r in rows:
            _row(r)
        _sync()

    def _row(r):
        fg = tone_of(r["status"])
        box = tk.Frame(rlist, bg=PAPER)
        box.pack(fill="x", pady=(0, p(2)))
        tk.Label(box, text=r["name"], font=app.f_ui_s, fg=INK, bg=PAPER,
                 anchor="w").pack(side="left", fill="x", expand=True)
        tk.Label(box, text=r["status_cn"], font=app.f_ui_xs, fg=fg, bg=PAPER,
                 width=8, anchor="e").pack(side="left", padx=(p(6), p(8)))
        tk.Label(box, text=("%.1fs" % (r["seconds"] or 0)) if r["seconds"] else "",
                 font=app.f_ui_xs, fg=FAINT, bg=PAPER, width=6,
                 anchor="e").pack(side="left")
        detail = r["error"] or (("校验：%s" % r["verdict"]) if r["verdict"] else "")
        if detail:
            tk.Label(rlist, text="      " + detail, font=app.f_ui_xs,
                     fg=fg if r["error"] else FAINT, bg=PAPER, anchor="w",
                     justify="left", wraplength=p(400)).pack(fill="x")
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
        app.btn_enable(btns["retry_all"], bool(n_all))
        app.btn_text(btns["retry_all"], ("重试未完成 %d" % n_all) if n_all else "重试未完成")
        app.btn_enable(btns["export"], job is not None)
        app.btn_enable(btns["dir"], bool(job is not None and TASK.output_dirs([job])))
        app.btn_enable(btns["clean"], bool(st["jobs"]))

    def _pick_status(key):
        st["status"] = key or ""
        _render_rows()

    # ---------------------------------------------------------------- 启动
    _reload()
    win.bind("<F5>", lambda e: (_reload(), "break")[1])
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
    win.protocol("WM_DELETE_WINDOW", _close)
    win.bind("<Escape>", lambda e: _close())
    app._sheet_done(win, grab=False)
    return win
