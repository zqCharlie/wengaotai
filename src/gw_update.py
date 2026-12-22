# -*- coding: utf-8 -*-
"""自动更新 UI 协调器（迭代10 · 基于上游 win-auto-update v1.4.x）。

职责：
- 唯一 `UpdateManager` 管检查 / 下载 / 校验 / 解压 / 替换全流程，自动与手工互斥；
- 所有网络与磁盘工作在后台线程，线程只往 `queue.Queue` 投事件，UI 在主线程泵；
- 更新弹窗展示当前版本 → 新版本、说明 notes、包大小、来源、强制更新标记；
- 下载显示确定进度（百分比 + 字节），校验 / 解压 / 替换显示不确定进度；
- 支持取消下载、失败重试、稍后再说（强制更新时不给）；
- 真正替换/重启由上游 `AutoUpdater.install()` 的批处理完成，返回后本进程立刻退出。
"""
import os
import queue
import re
import shutil
import sys
import threading
import time

import tkinter as tk

import app_updater
import gw_paths as P
import gw_tokens as TOK
import gw_update_config as CFG


def _fmt_bytes(n):
    try:
        n = float(n or 0)
    except Exception:
        return "未知"
    if n >= 1024 * 1024:
        return "%.1f MB" % (n / 1024.0 / 1024.0)
    if n >= 1024:
        return "%.0f KB" % (n / 1024.0)
    return "%d B" % n


_NOTE_VERSION_RE = re.compile(
    r"^\s*文稿台\s*v?\d+(?:\.\d+)*(?:[-+][0-9A-Za-z.\-]+)?\s*[：:]\s*")


def _format_notes(notes):
    """把更新说明排成「一条一行」的项目符号列表（迭代13）。

    - 清单里写成多行的 notes：一行一条，直接成条；
    - 旧版单段长说明：去掉「文稿台 vX：」前缀后按句号/分号拆条，避免糊成一坨；
    - 每条去掉句尾标点、前缀统一为「· 」，返回值用换行连接供 Label 逐行显示。
    """
    raw = str(notes or "").strip()
    if not raw:
        return ""
    raw = _NOTE_VERSION_RE.sub("", raw, count=1)
    items = []
    for line in re.split(r"[\r\n]+", raw):
        line = line.strip()
        if not line:
            continue
        line = re.sub(r"^[·•*\-]\s*", "", line).strip()
        for part in re.split(r"[；;。]+", line):
            part = part.strip().rstrip("；;。，, ")
            if part:
                items.append(part)
    return "\n".join("· " + x for x in items)


def _is_frozen():
    return bool(getattr(sys, "frozen", False))


class UpdateDialog:
    """检查更新 / 进度 / 结果弹窗：固定 700×460，切换状态不改变窗口大小。"""

    def __init__(self, mgr):
        self.mgr = mgr
        self.app = mgr.app
        p = self.app.px
        self.win = self.app._sheet("检查更新", 700, 460)
        self.win.resizable(False, False)
        self.win.protocol("WM_DELETE_WINDOW", self._on_close)
        self.body = tk.Frame(self.win, bg=self._pal()["paper"])
        self.body.pack(fill="both", expand=True, padx=p(24), pady=(p(20), p(18)))
        self._stage = None
        self._anim_job = None
        self._anim_off = 0
        self._prog = (0, 0)
        self._canvas = None
        self._pct_lbl = None
        self.app._sheet_done(self.win, grab=True)

    def _pal(self):
        return self.app._pal()

    def exists(self):
        try:
            return bool(self.win.winfo_exists())
        except Exception:
            return False

    def close(self):
        self._stop_anim()
        try:
            self.win.destroy()
        except Exception:
            pass
        if self.mgr.dialog is self:
            self.mgr.dialog = None

    def _on_close(self):
        st = self.mgr.state
        if st in ("downloading",):
            self.mgr.cancel_download()
            self.close()
        elif st in ("verifying", "extracting", "installing"):
            # 替换过程中不能关闭，交给后台跑完
            return
        else:
            self.close()

    # ------------------------------------------------------------------ 通用组件
    def _clear(self):
        self._stop_anim()
        for w in list(self.body.winfo_children()):
            try:
                w.destroy()
            except Exception:
                pass
        self._canvas = None
        self._pct_lbl = None

    def _stop_anim(self):
        if self._anim_job is not None:
            try:
                self.win.after_cancel(self._anim_job)
            except Exception:
                pass
            self._anim_job = None

    def _btn(self, parent, text, cmd, level="secondary"):
        b = self.app._button(parent, text, cmd, level=level, size="m")
        return b

    def _build(self, kicker, heading, desc="", notes="", meta="", buttons=(),
               progress_kind=None, mandatory=False, danger=False):
        """重画整张内容。buttons: [(text, cmd, level)]，按从右到左排。"""
        self._clear()
        p = self.app.px
        pal = self._pal()
        paper = pal["paper"]
        fam = self.app.ui_family
        # 底部按钮栏先占位，内容多了也不会把按钮顶掉
        bottom = tk.Frame(self.body, bg=paper)
        bottom.pack(side="bottom", fill="x", pady=(p(10), 0))
        for text, cmd, level in reversed(list(buttons)):
            b = self._btn(bottom, text, cmd, level=level)
            b.pack(side="right", padx=(p(8), 0))
        if kicker:
            tk.Label(self.body, text=kicker, font=self.app.f_ui_xs,
                     fg=pal["accent"], bg=paper, anchor="w").pack(fill="x")
        hrow = tk.Frame(self.body, bg=paper)
        hrow.pack(fill="x", pady=(p(2), p(6)))
        tk.Label(hrow, text=heading, font=(fam, 15, "bold"),
                 fg=(pal["danger"] if danger else pal["text"]), bg=paper,
                 anchor="w", justify="left").pack(side="left")
        if mandatory:
            tk.Label(hrow, text=" 强制更新 ", font=app_font(self.app, 10, True),
                     fg=TOK.PAPER_FIXED, bg=pal["danger"]).pack(side="left", padx=(p(10), 0))
        if desc:
            tk.Label(self.body, text=desc, font=self.app.f_ui_s, fg=pal["text"],
                     bg=paper, anchor="w", justify="left",
                     wraplength=p(500)).pack(fill="x", pady=(0, p(4)))
        if notes:
            box = tk.Frame(self.body, bg=pal["surface2"], highlightthickness=1,
                           highlightbackground=pal["hair"])
            box.pack(fill="x", pady=(p(6), p(4)))
            tk.Label(box, text=notes, font=self.app.f_ui_s, fg=pal["text"],
                     bg=pal["surface2"], anchor="w", justify="left",
                     wraplength=p(492)).pack(fill="x", padx=p(12), pady=p(9))
        if meta:
            # 来源地址较长时，500 宽会折成两行把底部按钮顶掉；放宽到内容区全宽
            tk.Label(self.body, text=meta, font=self.app.f_ui_xs, fg=pal["text_muted"],
                     bg=paper, anchor="w", justify="left",
                     wraplength=p(600)).pack(fill="x", pady=(p(2), 0))
        if progress_kind:
            cv = tk.Canvas(self.body, height=p(10), bg=pal["surface2"],
                           highlightthickness=0, bd=0)
            cv.pack(fill="x", pady=(p(14), p(4)))
            self._canvas = cv
            self._progress_kind = progress_kind
            cv.bind("<Configure>", lambda e: self._draw_bar())
            self._pct_lbl = tk.Label(self.body, text="", font=self.app.f_ui_xs,
                                     fg=pal["text_muted"], bg=paper, anchor="w")
            self._pct_lbl.pack(fill="x")
        tip = tk.Frame(self.body, bg=paper)
        tip.pack(fill="both", expand=True)
        if progress_kind == "indeterminate":
            self._tick_anim()
        # 内容不足 460 时保持按钮沉底
        try:
            self.win.update_idletasks()
        except Exception:
            pass

    # ------------------------------------------------------------------ 进度条
    def _draw_bar(self):
        cv = self._canvas
        if cv is None or not cv.winfo_exists():
            return
        pal = self._pal()
        try:
            w, h = cv.winfo_width(), cv.winfo_height()
        except Exception:
            return
        if w < 4:
            return
        cv.delete("all")
        cv.create_rectangle(0, 0, w, h, fill=pal["surface2"], outline="")
        if self._progress_kind == "indeterminate":
            seg = max(36, int(w * 0.26))
            x0 = int((w + seg) * self._anim_off / 100.0) - seg
            x0 = max(-seg, min(w, x0))
            x1 = min(w, x0 + seg)
            if x1 > 0 and x0 < w:
                cv.create_rectangle(max(0, x0), 0, x1, h, fill=pal["accent"], outline="")
        else:
            done, total = self._prog
            frac = 0.0 if not total else max(0.0, min(1.0, float(done) / float(total)))
            if frac > 0:
                cv.create_rectangle(0, 0, max(3, int(w * frac)), h,
                                    fill=pal["accent"], outline="")

    def _tick_anim(self):
        self._stop_anim()
        if self._canvas is None:
            return
        self._anim_off = (self._anim_off + 5) % 130
        self._draw_bar()

        def step():
            if self._canvas is None:
                return
            try:
                if not self.win.winfo_exists():
                    return
            except Exception:
                return
            self._tick_anim()
        try:
            self._anim_job = self.win.after(70, step)
        except Exception:
            self._anim_job = None

    # ------------------------------------------------------------------ 各状态
    def show_checking(self):
        p = self.app.px
        self._build("软件更新", "正在检查更新",
                    desc="正在连接更新源，核对版本与签名，请稍候。",
                    meta="当前版本 v%s" % CFG.APP_VERSION,
                    progress_kind="indeterminate",
                    buttons=[("取消", self.close, "text")])
        self._set_pct("")

    def _set_pct(self, text):
        if self._pct_lbl is not None:
            try:
                self._pct_lbl.configure(text=text)
            except Exception:
                pass

    def show_no_source(self):
        # 迭代11：客户端不允许设置更新源，无源只能是构建时没配（或管理员环境变量被清空）
        self._build("软件更新", "还没有配置更新源",
                    desc="当前版本未内置更新源，客户端也不提供更新设置。"
                         "请联系管理员在打包配置里填写更新清单地址"
                         "（https 链接，或可信内网共享目录 / 本地目录）后再试。",
                    meta="当前版本 v%s" % CFG.APP_VERSION,
                    buttons=[("关闭", self.close, "primary")])

    def show_up_to_date(self, latest=""):
        detail = "当前版本 v%s，已是最新版本。" % CFG.APP_VERSION
        if latest and latest != CFG.APP_VERSION:
            detail += " 更新源最新为 v%s。" % latest
        self._build("软件更新", "当前已是最新版本",
                    desc=detail,
                    meta="检查时间：%s" % time.strftime("%Y-%m-%d %H:%M:%S"),
                    buttons=[("知道了", self.close, "primary")])

    def show_available(self, manifest):
        cur = CFG.APP_VERSION
        new = manifest.get("version", "")
        notes = _format_notes(manifest.get("notes"))
        # 固定 700×460 弹窗：说明最多展示 6 条，再多截断，避免把底部按钮顶掉
        lines = notes.splitlines()
        if len(lines) > 6:
            notes = "\n".join(lines[:6]) + "\n…"
        size = manifest.get("size")
        meta_bits = []
        if size:
            meta_bits.append("更新包 %s" % _fmt_bytes(size))
        mandatory = bool(manifest.get("mandatory"))
        btns = [("立即更新", self.mgr.install, "primary")]
        if not mandatory:
            btns.append(("稍后再说", self.close, "secondary"))
        btns.append(("取消", self.close, "text"))
        desc = "当前 v%s  →  新版本 v%s" % (cur, new)
        if mandatory:
            desc += "\n这是一个必须安装的更新，更新完成后程序会自动重启。"
        elif not _is_frozen():
            desc += "\n（当前以源码方式运行：可检查与下载，自动替换请在打包后的 EXE 中执行）"
        # 迭代13：去掉顶部「发现新版本」小标签、底部「来源 / 当前版本」信息行，
        # 更新日志按条换行展示（标题与版本对比已说明来源为更新源，不再重复）。
        self._build("", "发现新版本 v%s" % new, desc=desc, notes=notes,
                    meta="  ·  ".join(meta_bits), buttons=btns, mandatory=mandatory)

    def show_blocked(self, reason):
        self._build("软件更新", "现在还不能更新",
                    desc=reason,
                    meta="当前版本 v%s" % CFG.APP_VERSION,
                    buttons=[("知道了", self.close, "primary")])

    def show_progress(self, stage, done=0, total=0):
        if stage == "checking":
            self._stage = "checking"
            self.show_checking()
            return
        if stage == self._stage and self._canvas is not None:
            if stage == "downloading":
                self._prog = (done, total)
                self._draw_bar()
                pct = 0 if not total else int(done * 100 / total)
                txt = "%d%%" % pct
                if total:
                    txt += "  ·  %s / %s" % (_fmt_bytes(done), _fmt_bytes(total))
                self._set_pct(txt)
            return
        self._stage = stage
        self._prog = (done, total)
        if stage == "downloading":
            self._build("正在更新", "正在下载更新…",
                        desc="下载完成后会自动校验 SHA256、解压并准备替换。",
                        meta="当前版本 v%s  →  v%s" % (
                            CFG.APP_VERSION, self.mgr.new_version()),
                        progress_kind="determinate",
                        buttons=[("取消下载", self.mgr.cancel_download, "text")])
            self._prog = (done, total)
            self._draw_bar()
            if total:
                pct = int(done * 100 / total)
                self._set_pct("%d%%  ·  %s / %s" % (pct, _fmt_bytes(done), _fmt_bytes(total)))
            else:
                self._set_pct("准备下载…")
        elif stage == "verifying":
            self._build("正在更新", "正在校验更新包…",
                        desc="核对 SHA256 与文件完整性，请勿关闭程序。",
                        progress_kind="indeterminate",
                        buttons=[])
        elif stage == "extracting":
            self._build("正在更新", "正在解压更新包…",
                        desc="正在展开新版本文件，请勿关闭程序。",
                        progress_kind="indeterminate",
                        buttons=[])
        elif stage == "installing":
            self._build("正在更新", "正在准备替换…",
                        desc="即将关闭程序、替换文件并自动重新启动。",
                        progress_kind="indeterminate",
                        buttons=[])
        elif stage == "restarting":
            self._build("正在更新", "更新已就绪，即将重启",
                        desc="程序会关闭，替换完成后自动重新启动，请稍候。",
                        progress_kind="indeterminate",
                        buttons=[])

    def show_failed(self, msg, retry=True):
        btns = []
        if retry:
            btns.append(("重试", self.mgr.retry, "primary"))
        btns.append(("关闭", self.close, "text" if retry else "primary"))
        self._build("软件更新", "更新没有完成",
                    desc=str(msg or "发生了未知错误。"),
                    meta="当前版本仍是 v%s，未改动现有程序与数据。" % CFG.APP_VERSION,
                    buttons=btns, danger=True)

    def show_cancelled(self):
        self._build("软件更新", "已取消更新",
                    desc="已停止下载并清理未完成的临时文件，当前版本未改动。",
                    meta="当前版本 v%s" % CFG.APP_VERSION,
                    buttons=[("重新检查", self.mgr.retry, "primary"),
                             ("关闭", self.close, "text")])


def app_font(app, size, bold=False):
    return (app.ui_family, size, "bold") if bold else (app.ui_family, size)


class UpdateManager:
    """自动更新的唯一入口：自动检查、手动检查、下载、取消、重试共用同一实例。"""

    def __init__(self, app, log=None, notify=None):
        self.app = app
        self.root = app.root
        self.log = log or (lambda *a, **k: None)
        self.notify = notify or (lambda *a, **k: None)
        self.busy = False
        self.state = "idle"
        self.dialog = None
        self._thread = None
        self._updater = None
        self._manifest = None
        self._cancel = threading.Event()
        self._q = queue.Queue()
        self._polling = False
        self._auto_job = None
        self._startup_check_pending = False
        self._last_action = "check"
        self._last_progress_at = 0.0
        self._shutting = False

    # ------------------------------------------------------------------ 配置
    # 迭代11：更新不允许在客户端设置。源 / 间隔 / 是否自动检查全部只读
    # gw_update_config.py；管理员可用下列环境变量临时覆盖（测试与排障用）。
    def sources(self):
        env = (os.environ.get("GONGWEN_UPDATE_URLS") or "").strip()
        if env:
            raw = [x.strip() for x in re.split(r"[;\n]+", env) if x.strip()]
        else:
            raw = list(getattr(CFG, "MANIFEST_URLS", None) or [])
        out = []
        for u in raw:
            u = str(u).strip()
            if u and u not in out:
                out.append(u)
        return out

    def allow_local(self):
        if (os.environ.get("GONGWEN_UPDATE_ALLOW_LOCAL") or "") == "1":
            return True
        return bool(getattr(CFG, "ALLOW_LOCAL_SOURCES", False))

    def auto_enabled(self):
        """是否自动检查更新：只看构建配置，管理员可用 GONGWEN_UPDATE_AUTO=0 临时关闭。"""
        if (os.environ.get("GONGWEN_UPDATE_AUTO") or "").strip() == "0":
            return False
        return bool(getattr(CFG, "AUTO_UPDATE", True))

    def interval_seconds(self):
        raw = getattr(CFG, "CHECK_INTERVAL_HOURS", 24)
        try:
            h = int(str(raw).strip())
        except Exception:
            h = 24
        h = max(1, min(720, h))
        return h * 3600

    def _make_updater(self):
        urls = self.sources()
        allow_local = self.allow_local()
        allow_unsigned = (os.environ.get("GONGWEN_UPDATE_ALLOW_UNSIGNED") or "") == "1"
        return app_updater.AutoUpdater(
            app_name=CFG.APP_NAME,
            current_version=CFG.APP_VERSION,
            exe_name=CFG.EXE_NAME,
            manifest_urls=urls,
            trusted_keys=dict(CFG.TRUSTED_KEYS),
            channel=getattr(CFG, "STATE_CHANNEL", "stable"),
            check_interval=self.interval_seconds(),
            allow_unsigned=allow_unsigned,
            allow_insecure_http=allow_local,
            allow_local_sources=allow_local,
            # 迭代18（质检 Q1）：备份只保留最近 N 份、拒绝 elevated 自更新（上游 v1.4.5+/v1.4.6+）
            backup_keep_count=getattr(CFG, "BACKUP_KEEP_COUNT", 3),
            allow_elevated_install=getattr(CFG, "ALLOW_ELEVATED_INSTALL", False),
            log=lambda msg: self.log(str(msg), "dim"),
        )

    def new_version(self):
        return (self._manifest or {}).get("version", "?")

    def current_source_hint(self):
        srcs = self.sources()
        return srcs[0] if srcs else ""

    # ------------------------------------------------------------------ 启动
    def startup(self):
        """主窗建好后调用：读取上一轮替换结果 + 清理残留，并安排自动检查。"""
        try:
            self._ensure_poll()
            self.root.after(1200, self._startup_async)
        except Exception:
            pass

    def _startup_async(self):
        def work():
            res, err = None, None
            try:
                if self.sources():
                    upd = self._make_updater()
                    res = upd.consume_update_result()
                    upd.cleanup()
            except Exception as ex:
                err = str(ex)
            self._q.put(("startup_done", {"result": res, "err": err}))
        threading.Thread(target=work, daemon=True, name="update-startup").start()

    def _handle_startup(self, data):
        res = data.get("result")
        if res:
            st = res.get("status")
            if st == "ok":
                msg = "已更新到 v%s" % res.get("to", CFG.APP_VERSION)
                self.log(msg, "ok")
                self.notify(msg, "ok")
            elif st == "rolled_back":
                msg = "更新未完成，已回滚到旧版本，请稍后重试"
                self.log(msg, "err")
                self.notify(msg, "err")
            elif st == "rollback_failed":
                self.log("更新替换失败且回滚未成功，备份在 %s" % res.get("backup", "?"), "err")
                self._ensure_dialog()
                if self.dialog:
                    self.dialog.show_failed(
                        "上次更新替换失败，自动回滚也未成功。请从备份目录恢复程序：%s\n"
                        "恢复后重启程序即可继续使用。" % res.get("backup", "（见日志）"),
                        retry=False)
                return
        # 开机自动检查：稍后一次，不阻塞启动。
        # 迭代13：每次都强制联网核对一次（不受上次检查 24h 节流影响）——
        # 更新刚完成时状态文件里的 last_check 是刚才那次检查，旧版本重启后被节流，
        # 表现为「启动时没有自动检查更新」。
        try:
            if self.auto_enabled() and self.sources():
                self._startup_check_pending = True
                self._auto_job = self.root.after(1600, self._auto_tick)
        except Exception:
            pass

    def _auto_tick(self):
        self._auto_job = None
        if self._shutting:
            return
        if not self.auto_enabled():
            return
        if not self.sources():
            return
        force = self._startup_check_pending
        self._startup_check_pending = False
        self.check(manual=False, force=force)

    def _schedule_auto_next(self):
        try:
            if self._auto_job is not None:
                self.root.after_cancel(self._auto_job)
        except Exception:
            pass
        self._auto_job = None
        try:
            if self.auto_enabled() and self.sources():
                self._auto_job = self.root.after(self.interval_seconds() * 1000,
                                                 self._auto_tick)
        except Exception:
            pass

    # ------------------------------------------------------------------ 轮询泵
    def _ensure_poll(self):
        if self._polling:
            return
        self._polling = True
        self.root.after(80, self._pump)

    def _pump(self):
        if self._shutting:
            return
        try:
            while True:
                ev, data = self._q.get_nowait()
                self._handle(ev, data)
        except queue.Empty:
            pass
        except Exception as ex:
            try:
                self.log("更新事件处理异常：%s" % ex, "err")
            except Exception:
                pass
        try:
            if self.root.winfo_exists():
                self.root.after(80, self._pump)
            else:
                self._polling = False
        except Exception:
            self._polling = False

    def shutdown(self):
        self._shutting = True
        try:
            if self._auto_job is not None:
                self.root.after_cancel(self._auto_job)
        except Exception:
            pass
        if self.dialog is not None:
            try:
                self.dialog.close()
            except Exception:
                pass

    # ------------------------------------------------------------------ 弹窗
    def _ensure_dialog(self):
        if self.dialog is None or not self.dialog.exists():
            self.dialog = UpdateDialog(self)
        else:
            try:
                self.dialog.win.lift()
            except Exception:
                pass
        return self.dialog

    def check(self, manual=False, force=None):
        """检查更新。manual=True 一定弹窗；自动检查仅在有新版时弹窗。

        force=True 跳过 check_interval 节流（启动后的首次自动检查用，迭代13）。
        """
        if self._shutting:
            return
        if force is None:
            force = bool(manual)
        if self.busy:
            if manual:
                self._ensure_dialog()
                if self.state in ("downloading", "verifying", "extracting",
                                  "installing", "restarting"):
                    self.dialog.show_progress(self.state, *self.dialog._prog)
                else:
                    # 后台正在检查：同一时刻只有这一个流程，手工点只看当前进度
                    self.dialog.show_checking()
            return
        urls = self.sources()
        if manual:
            self._ensure_dialog()
            self.dialog.show_checking()
        if not urls:
            if manual and self.dialog:
                self.dialog.show_no_source()
            return
        if not manual and not self.auto_enabled():
            return
        try:
            upd = self._make_updater()
        except Exception as ex:
            self.log("更新配置有误：%s" % ex, "err")
            if manual and self.dialog:
                self.dialog.show_failed("更新源配置有误：%s" % ex, retry=False)
            return
        self.busy = True
        self.state = "checking"
        self._last_action = "check"
        self._manifest = None
        self._updater = upd
        if manual and self.dialog:
            self.dialog.show_checking()
        self._ensure_poll()

        def work():
            try:
                manifest = upd.check(force=force)
                status = upd.get_last_check_status()
                self._q.put(("checked", {"manifest": manifest, "status": status,
                                         "manual": manual}))
            except Exception as ex:
                self._q.put(("failed", {"context": "check", "msg": str(ex)}))
        threading.Thread(target=work, daemon=True, name="update-check").start()

    def _handle_checked(self, data):
        self.busy = False
        self.state = "idle"
        manifest = data.get("manifest")
        status = data.get("status") or {}
        manual = bool(data.get("manual"))
        if manifest:
            self._manifest = manifest
            self.state = "available"
            self._ensure_dialog()
            self.dialog.show_available(manifest)
            self.log("发现新版本 v%s" % manifest.get("version"), "ok")
            return
        st = status.get("status", "failed")
        if st == "up_to_date":
            self.log("检查更新：当前已是最新版本 v%s" % CFG.APP_VERSION, "dim")
            if manual:
                self._ensure_dialog()
                self.dialog.show_up_to_date(status.get("latest", ""))
            else:
                self._schedule_auto_next()
            return
        if not manual and st in ("throttled", "backoff", "not_checked"):
            # 距上次检查还没到间隔（或刚失败在退避）：静默跳过，不算失败
            self._schedule_auto_next()
            return
        reason = status.get("reason") or "所有更新源都不可用"
        self.log("检查更新失败：%s" % reason, "warn" if not manual else "err")
        if manual:
            self._ensure_dialog()
            self.dialog.show_failed("检查更新失败：%s\n\n请检查网络或更新源地址后重试。" % reason,
                                    retry=True)
        else:
            self._schedule_auto_next()

    # ------------------------------------------------------------------ 安装
    def _preserve_portable_data(self, staging):
        """替换前把 data 里需要保留的部分复制进 staging，随替换原样保留。

        上游 win-auto-update v1.4.5 起覆盖命令已去掉 /PURGE（只覆盖同名文件、
        保留包外文件），本函数退化为兜底；仍保留复制逻辑以防旧版替换脚本。
        cache 与其他 temp 可重建不复制，但 `temp/排版结果` 里的中间稿
        （已排未导出）必须带走（迭代18 质检 Q1）。
        返回复制的文件数（失败不抛，绝不因复制数据而卡住更新）。
        """
        copied = 0
        try:
            app_dir = os.path.abspath(os.path.dirname(sys.executable))
            droot = os.path.abspath(P.data_root())
            sep = os.sep
            if droot.startswith(app_dir + sep) and os.path.isdir(droot):
                rel = os.path.relpath(droot, app_dir)
                dst_root = os.path.join(staging, rel)
                for dirpath, dirnames, filenames in os.walk(droot):
                    relp = os.path.relpath(dirpath, droot)
                    norm = relp.replace("\\", "/")
                    top = relp.split(sep)[0] if relp != "." else ""
                    if top == "cache":
                        dirnames[:] = []
                        continue
                    if top == "temp" and not (norm == "temp/排版结果"
                                              or norm.startswith("temp/排版结果/")):
                        if norm == "temp":
                            # temp 下只带走排版结果目录，其余缓存随它去
                            dirnames[:] = [d for d in list(dirnames) if d == "排版结果"]
                            continue
                        dirnames[:] = []
                        continue
                    dst_dir = dst_root if relp == "." else os.path.join(dst_root, relp)
                    try:
                        os.makedirs(dst_dir, exist_ok=True)
                    except Exception:
                        continue
                    for fn in filenames:
                        try:
                            if not os.path.exists(os.path.join(dst_dir, fn)):
                                shutil.copy2(os.path.join(dirpath, fn),
                                             os.path.join(dst_dir, fn))
                                copied += 1
                        except Exception:
                            pass
            # 「文稿台数据目录.txt」记录自定义数据目录，也要随替换留下
            ov = P.override_file()
            if os.path.isfile(ov):
                try:
                    dst_ov = os.path.join(staging, os.path.basename(ov))
                    if not os.path.exists(dst_ov):
                        shutil.copy2(ov, dst_ov)
                except Exception:
                    pass
        except Exception:
            pass
        return copied

    def install(self):
        """用户点「立即更新」后进入下载→校验→解压→替换；替换前检查未保存文档。"""
        if self.busy:
            return
        if not self._manifest or not self._updater:
            self.check(manual=True)
            return
        if not _is_frozen():
            self._ensure_dialog()
            self.dialog.show_failed("当前是源码运行模式：自动替换只在打包后的 EXE 中生效。"
                                    "请把 v%s 的更新包放到更新源，或用发布脚本生成后手动替换。"
                                    % self._manifest.get("version", "?"), retry=False)
            return
        guard = getattr(self.app, "_update_guard", None)
        if callable(guard):
            try:
                ok, reason = guard()
            except Exception as ex:
                ok, reason = False, "检查当前文档状态失败：%s" % ex
            if not ok:
                self._ensure_dialog()
                self.dialog.show_blocked(reason)
                return
        self.busy = True
        self.state = "downloading"
        self._last_action = "install"
        self._cancel.clear()
        self._ensure_dialog()
        size = self._manifest.get("size") or 0
        self.dialog.show_progress("downloading", 0, size)
        upd = self._updater

        def work():
            try:
                self._q.put(("stage", ("downloading", 0)))
                upd.download(progress=self._on_progress)
                self._q.put(("stage", ("verifying", 0)))
                self._q.put(("stage", ("extracting", 0)))
                staging = upd.extract()
                kept = self._preserve_portable_data(staging)
                if kept:
                    self.log("已把 %d 个本机数据文件随更新保留（设置 / 历史 / 日志）" % kept, "dim")
                self._q.put(("stage", ("installing", 0)))
                upd.install(staging, restart=True)
                self._q.put(("install_done", {}))
            except app_updater.UpdateCancelled:
                self._q.put(("cancelled", {}))
            except Exception as ex:
                self._q.put(("failed", {"context": "install", "msg": str(ex)}))
        self._thread = threading.Thread(target=work, daemon=True, name="update-install")
        self._thread.start()

    def _on_progress(self, done, total):
        now = time.monotonic()
        if now - self._last_progress_at > 0.06 or (total and done >= total):
            self._last_progress_at = now
            self._q.put(("progress", (done, total)))
        return not self._cancel.is_set()

    def cancel_download(self):
        if self.state == "downloading":
            self._cancel.set()
            self.log("正在取消下载…", "dim")

    def retry(self):
        if self.busy:
            return
        self.state = "idle"
        self._manifest = None
        self._updater = None
        self.check(manual=True)

    # ------------------------------------------------------------------ 事件处理
    def _handle(self, ev, data):
        if ev == "startup_done":
            self._handle_startup(data)
        elif ev == "checked":
            self._handle_checked(data)
        elif ev == "stage":
            stage = data[0] if isinstance(data, tuple) else str(data)
            self.state = stage
            if self.dialog is not None:
                self.dialog.show_progress(stage)
        elif ev == "progress":
            done, total = data
            if self.dialog is not None:
                self.dialog.show_progress("downloading", done, total)
        elif ev == "install_done":
            self.busy = False
            self.state = "restarting"
            self.log("更新包已替换就绪，正在重启…", "ok")
            if self.dialog is not None:
                self.dialog.show_progress("restarting")
            try:
                self.root.after(800, self.app._finish_update_restart)
            except Exception:
                pass
        elif ev == "cancelled":
            self.busy = False
            self.state = "idle"
            self.log("已取消更新下载", "dim")
            if self.dialog is not None:
                self.dialog.show_cancelled()
        elif ev == "failed":
            self.busy = False
            self.state = "idle"
            msg = data.get("msg") or "未知错误"
            self.log("更新失败：%s" % msg, "err")
            self._ensure_dialog()
            if self.dialog:
                self.dialog.show_failed(msg, retry=True)
