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
import json
import os
import queue
import re
import shutil
import sys
import threading
import time

import tkinter as tk

from wengao.infra import app_updater
from wengao.infra import gw_paths as P
from wengao.infra import gw_tokens as TOK
from wengao.infra import gw_update_config as CFG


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

# T10：条目已有的编号/项目符号前缀。四种写法先归一成一种，避免「· 1. xxx」双标记。
_NOTE_MARK_RE = re.compile(
    r"^\s*(?:[·•▪◦*\-–—]+\s*|\(?\d{1,2}[.)、]\s*|（\d{1,2}）\s*|\(\d{1,2}\)\s*)+")


def _format_notes(notes):
    """把更新说明排成「一条一行」的项目符号列表。

    T10 起改成「先尊重原文结构，只在必要时才动刀」：

    - 清单里已经分行写的：**一行一条，原样保留**，只把 `1.` / `（1）` / `•` / `-`
      这类前缀统一成 `· `（避免出现 `· 1. xxx` 这种双重标记）；
    - 旧版「一整段没有换行」的长说明：才按句号/分号拆条，且**把标点留在原处**
      （句末句号保留，作为条尾的分号去掉），不再一律吞掉标点；
    - 行内的空白与标点一律不动，交给 Text 的 `wrap="word"` 折行
      （超长 URL/英文串 Tk 会在字符边界硬断，不会再溢出窗口）。

    返回值用换行连接，供只读 Text 逐行显示（T09 的可滚动说明区）。
    """
    raw = str(notes or "").strip()
    if not raw:
        return ""
    raw = _NOTE_VERSION_RE.sub("", raw, count=1)
    raw = raw.replace("\r\n", "\n").replace("\r", "\n")
    lines = [ln.strip() for ln in raw.split("\n")]
    body = [ln for ln in lines if ln]
    if not body:
        return ""
    items = []
    # 只在「整段挤成一行」的旧格式上拆句。两个信号任一成立就算旧格式：
    # ① 长度超过 60 字（作者显然没分行）；② 段中已有分号且只以一个句号收尾
    #    （`第一条；第二条。` —— 分号在这里就是并列分隔，不拆会读成一个长句）。
    # 多行说明是作者自己排好的结构，绝不拆。
    legacy_single = False
    if len(body) == 1:
        one = body[0]
        legacy_single = (len(one) > 60
                         or ("；" in one[:-1] or ";" in one[:-1]))
    for line in body:
        line = _NOTE_MARK_RE.sub("", line).strip()
        if not line:
            continue
        if legacy_single:
            items.extend(_split_sentences(line))
        else:
            items.append(line)
    out = []
    for it in items:
        it = it.strip()
        if it.endswith(("；", ";")):
            it = it[:-1].rstrip()
        if it:
            out.append("· " + it)
    return "\n".join(out)


def _split_sentences(line):
    """按句号/分号切句，标点留在前一段末尾（T10：不再无差别吞标点）。

    分号在原文里是「并列项的分隔」，一旦拆成独立条目它就是句末了，
    换成句号才读得顺（`第一条；第二条。` → `第一条。` / `第二条。`）。
    句号照原样保留；条尾残留的分号不会再出现，因此也不会被后面的
    「条尾分号去掉」误删标点。
    """
    out, buf = [], ""
    for ch in line:
        if ch in "；;。":
            seg = buf.strip()
            if seg:
                out.append(seg + "。")
            buf = ""
        else:
            buf += ch
    tail = buf.strip()
    if tail:
        out.append(tail)
    return out


def _is_frozen():
    return bool(getattr(sys, "frozen", False))


# ---------------------------------------------------------------- U06 分组说明
# 报告 U06.2：清单新增可选字段 `notes_sections`：
#   {"fix": ["..."], "new": ["..."], "security": ["..."]}
# 键固定三个，组内是**字符串数组**（不带 `·`/序号前缀，由客户端统一格式化）。
# 旧清单没有这个字段时走原来的 `_format_notes(notes)` 扁平渲染，一个字不改。

NOTE_SECTION_KEYS = ("fix", "new", "security")
NOTE_SECTION_NAMES = {"fix": "修复", "new": "新增", "security": "安全"}
NOTE_ITEM_MAX_CHARS = 500
NOTE_GROUP_MAX_ITEMS = 50


def normalize_note_sections(raw):
    """把 `notes_sections` 规整成固定顺序的分组列表（无 Tk，可单测）。

    返回 `[("fix", "修复", ["..."]), ("new", "新增", [...]), ("security", "安全", [...])]`，
    **只返回非空组**；三组全空/非法输入返回 `[]`（调用方据此回退 `notes`）。
    每个条目先剥掉已有的 `·`/`•`/`1.`/`（1）` 前缀（复用 `_NOTE_MARK_RE`），
    再按与 `_format_notes` 一致的规则去掉条尾分号；空条目丢弃。
    未知键、非字符串条目、超长/超量一律丢弃（客户端容错，发布端另有硬校验）。
    """
    if not isinstance(raw, dict):
        return []
    out = []
    for key in NOTE_SECTION_KEYS:
        vals = raw.get(key)
        if not isinstance(vals, (list, tuple)):
            continue
        items = []
        for it in vals:
            if not isinstance(it, str):
                continue
            s = _NOTE_MARK_RE.sub("", it).strip()
            if s.endswith(("；", ";")):
                s = s[:-1].rstrip()
            if not s:
                continue
            if len(s) > NOTE_ITEM_MAX_CHARS:
                s = s[:NOTE_ITEM_MAX_CHARS]
            items.append(s)
            if len(items) >= NOTE_GROUP_MAX_ITEMS:
                break
        if items:
            out.append((key, NOTE_SECTION_NAMES[key], items))
    return out


# ---------------------------------------------------------------- U06 下载速率
def speed_text(bps):
    """速度文案：`0 KB/s` / `512 B/s` / `320 KB/s` / `2.1 MB/s`（1 位小数）。"""
    if bps is None:
        return ""
    try:
        n = float(bps)
    except (TypeError, ValueError):
        return ""
    if n <= 0:
        return "0 KB/s"
    if n < 1024:
        return "%d B/s" % int(round(n))
    if n >= 1024 * 1024:
        return "%.1f MB/s" % (n / 1024.0 / 1024.0)
    return "%.0f KB/s" % (n / 1024.0)


def eta_text(seconds):
    """剩余时间文案：`<1`→`不到 1 秒`；`<60`→`约 N 秒`；`<3600`→`约 N 分 M 秒`；
    `≥3600`→`约 H 小时 M 分`。`None` 返回空串（不显示「剩余 --」）。"""
    if seconds is None:
        return ""
    try:
        s = int(seconds)
    except (TypeError, ValueError):
        return ""
    if s < 0:
        s = 0
    if s < 1:
        return "不到 1 秒"
    if s < 60:
        return "约 %d 秒" % s
    if s < 3600:
        return "约 %d 分 %d 秒" % (s // 60, s % 60)
    return "约 %d 小时 %d 分" % (s // 3600, (s % 3600) // 60)


# ---------------------------------------------------------------- U06 进度文案
# 下载界面两行标签的纯文本（无 Tk，便于单测）：
#   第一行：`45% · 14.2 MB / 32.0 MB`，无 total → `已下载 14.2 MB`，完成 → `100% · 32.0 MB`
#   第二行：`速度 2.1 MB/s · 剩余约 8 秒`，无 total → `速度 2.1 MB/s`，
#           样本不足 → `正在计算下载速度`，停滞 → `速度 0 KB/s · 正在等待网络响应`
RATE_CALC_TEXT = "正在计算下载速度"
_RATE_MIN_INTERVAL = 0.25


def pct_text(done, total):
    """进度第一行。`total` 为 0 时不显示百分比（除以 0 毫无意义）。"""
    try:
        done = int(done or 0)
        total = int(total or 0)
    except (TypeError, ValueError):
        done, total = 0, 0
    if total > 0:
        if done >= total:
            return "100%% · %s" % _fmt_bytes(total)
        return "%d%% · %s / %s" % (int(done * 100 / total),
                                   _fmt_bytes(done), _fmt_bytes(total))
    return "已下载 %s" % _fmt_bytes(done)


def rate_text(snap):
    """进度第二行。`snap` 是 `DownloadRate.update()` 的返回值；`None` → 计算中。"""
    if not snap:
        return RATE_CALC_TEXT
    try:
        total = int(snap.get("total") or 0)
        done = int(snap.get("done") or 0)
    except (TypeError, ValueError):
        total, done = 0, 0
    if snap.get("stalled"):
        return "速度 0 KB/s · 正在等待网络响应"
    sp = snap.get("speed_bps")
    if sp is None:
        return RATE_CALC_TEXT
    txt = "速度 " + speed_text(sp)
    eta = snap.get("eta_s")
    finished = total > 0 and done >= total
    # 无总大小 / 已下完 / 速度未知 → 不显示「剩余」（更不显示「剩余 --」）
    if eta is not None and total > 0 and not finished:
        et = eta_text(eta)
        if et:
            txt += " · 剩余" + et
    return txt


class DownloadRate:
    """下载速度 / 剩余时间计量器（无 Tk，时间可注入，便于单测）。

    报告 U06.3②：
    - 采样窗口保留最近 `window`（3 秒）内的 `(monotonic, done)` 样本；
    - 样本不足 2 个或跨度 `< min_span`（0.35s）→ `speed_bps=None`（显示「正在计算」）；
    - 速度 = 窗口首尾 `Δbytes / Δt`，clamp ≥ 0；`done` 回退的异常样本丢弃；
    - 最近一次字节增长距 `now` ≥ `stall_after`（2.0s）且未完成 → 停滞
      （`speed_bps=0.0, eta_s=None, stalled=True`），收到新字节立即恢复；
    - `total>0` 且速度 >0 且未完成 → `eta_s = ceil((total-done)/speed)`。
    """

    def __init__(self, window=3.0, min_span=0.35, stall_after=2.0):
        self.window = float(window)
        self.min_span = float(min_span)
        self.stall_after = float(stall_after)
        self.reset()

    def reset(self):
        self._samples = []          # [(t, done)]，按时间升序
        self._last_t = None
        self._last_done = 0
        self._last_growth_t = None

    def update(self, done, total=0, now=None):
        """喂一个进度点，返回 snapshot：
        `{"speed_bps", "eta_s", "stalled", "total", "done"}`。"""
        t = time.monotonic() if now is None else float(now)
        try:
            done = int(done or 0)
        except (TypeError, ValueError):
            done = 0
        try:
            total = int(total or 0)
        except (TypeError, ValueError):
            total = 0

        # done 回退（网络重试/服务端 Range 重置）——异常样本丢弃，不让速度变负
        if self._last_done and done < self._last_done:
            self._last_t = t
            self._last_done = done
            return self._snap(None, None, False, total, done)
        if not self._samples:
            self._last_growth_t = t
        elif done > self._last_done:
            self._last_growth_t = t
        self._last_t = t
        self._last_done = done

        self._samples.append((t, done))
        # 丢掉窗口外的老样本（至少留两个，否则 speed 永远算不出来）
        keep_from = t - self.window
        while len(self._samples) > 2 and self._samples[0][0] < keep_from:
            self._samples.pop(0)

        finished = total > 0 and done >= total
        stalled = False
        speed = None
        if (self._last_growth_t is not None
                and not finished
                and (t - self._last_growth_t) >= self.stall_after):
            stalled = True
            speed = 0.0
        elif len(self._samples) >= 2:
            t0, d0 = self._samples[0]
            t1, d1 = self._samples[-1]
            span = t1 - t0
            if span >= self.min_span:
                speed = max(0.0, float(d1 - d0) / span)

        eta = None
        if not stalled and speed and speed > 0 and total > 0 and not finished:
            try:
                eta = int(-(-(total - done) // 1.0 / speed))     # ceil
                if eta < 0:
                    eta = 0
            except Exception:
                eta = None
        elif finished:
            eta = 0
        return self._snap(speed, eta, stalled, total, done)

    @staticmethod
    def _snap(speed, eta, stalled, total, done):
        return {"speed_bps": speed, "eta_s": eta, "stalled": bool(stalled),
                "total": total, "done": done}


# ---------------------------------------------------------------- F0 强制更新
# 报告 F0 / 第 5 章 5.4.1：客户端侧的最低版本硬拦截。
# 协议不新增字段——仍由 `app_updater` 消费清单的 `min_version` / `mandatory`，
# 当前版本低于 `min_version` 时它会把 `manifest["mandatory"]` 归一为 True；
# 这里只做三件事：把「已知的最低版本要求」持久化、跨重启/断网维持拦截、收敛出口。
# 严禁在此绕过验签或覆盖逻辑（见报告 4.3 WP2 硬约束）。
#
# ── schema 2（2026-12-24）────────────────────────────────────────────
# 升到 2 **不是**为了加字段，而是为了**作废存量坏缓存**：
# schema=1 期间的 `_remember_manifest_mandatory()` 会把「普通更新清单里
# 高于本机的 `version`」误判成最低版本要求落盘（已在同文件二次修掉）。
# 已经中招的机器缓存里写着 `min_version: 4.1.x`，光改代码救不回来——
# `required_min_version()` 读到它照样返回非空、`startup()` 照样弹强制窗。
# 而本机真实版本确实低于那个值，没有任何自愈路径，用户只能重装。
# 换 schema 号等于「旧缓存一律不认」，下次正常检查更新时按新逻辑重写。
# 代价：一次真实的强制要求会丢一次，重启后由下一次检查补回（清单是权威）。
_REQUIRED_SCHEMA = 2
_REQUIRED_NAME = "required_update.json"


def _required_file():
    """最低版本要求缓存：<数据根>/config/required_update.json。"""
    try:
        return os.path.join(P.config_dir(), _REQUIRED_NAME)
    except Exception:
        return ""


def _valid_version(value):
    """校验版本号合法（SemVer，与清单同一套规则）；非法返回空串。"""
    text = str(value or "").strip()
    if text[:1] in ("v", "V"):
        text = text[1:]
    if not text or not app_updater.VERSION_RE.match(text):
        return ""
    try:
        app_updater.parse_version(text)
    except Exception:
        return ""
    return text


def _version_lt(left, right):
    """left < right 时返回 True；任一版本非法按「不小于」处理（保守：不误锁）。"""
    a, b = _valid_version(left), _valid_version(right)
    if not a or not b:
        return False
    try:
        return app_updater.parse_version(a) < app_updater.parse_version(b)
    except Exception:
        return False



class UpdateDialog:
    """检查更新 / 进度 / 结果弹窗：固定 700×520，切换状态不改变窗口大小。

    T09：内容区比原来的 460 高了 60px，其中约 60px 留给可以滚动的说明区；
    矮屏（`app._short`）按同一比例压到 700×470，并同步压缩说明区最大高度。
    """

    def __init__(self, mgr):
        self.mgr = mgr
        self.app = mgr.app
        p = self.app.px
        short = bool(getattr(self.app, "_short", False))
        self.win = self.app._sheet("软件更新", 700, 470 if short else 520)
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
        # U06：第二行（速度 / 剩余时间）。与 `_pct_lbl` 一起在 `_build` 里建，
        # `_clear` 里置 None，进入非下载态自然跟着消失。
        self._rate_lbl = None
        self._rate_meter = DownloadRate()
        self._last_rate_at = 0.0
        self._progress_kind = None
        self._note_txt = None
        self._note_bar = None
        # U04：当前态的主按钮（初始焦点 + 窗口级 <Return> 的目标）。
        # `_clear` 会销毁它，所以这两个字段必须在这里先声明，
        # 否则 `_build` 里第一句 `_clear()` 之后再读会 AttributeError。
        self._primary_btn = None
        self._return_busy = False
        # F0：强制态下 Esc / X / Alt+F4 都不得把主界面释放出来。
        # `_sheet_init` 默认把 <Escape> 绑成 win.destroy()，这里必须覆盖它。
        try:
            self.win.bind("<Escape>", lambda e: self._on_close())
        except Exception:
            pass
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
        """X / Esc / Alt+F4 的唯一入口（F0：强制态不得释放主界面）。"""
        st = self.mgr.state
        if self.mgr.is_mandatory():
            # 强制更新：唯一出口是「立即更新」或「退出程序」。
            # 下载中允许取消下载，但取消后要回到强制提示，不能关窗放人。
            if st == "downloading":
                self.mgr.cancel_download()
            return "break"
        if st in ("downloading",):
            self.mgr.cancel_download()
            self.close()
        elif st in ("verifying", "extracting", "installing", "restarting"):
            # 替换过程中不能关闭，交给后台跑完
            return "break"
        else:
            self.close()
        return "break"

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
        self._rate_lbl = None
        # U06：进入新下载 / 取消 / 失败 / 切换状态都要重新采样，
        # 不能把上一轮的 `(t, done)` 当作本轮起点（第一帧就会算出假速度）。
        try:
            self._rate_meter.reset()
        except Exception:
            pass
        self._last_rate_at = 0.0
        self._note_txt = None
        self._note_bar = None
        # U04：旧的 primary 按钮马上要被 destroy，引用必须一起清，
        # 否则 `_on_return` 在两次 _build 之间被触发会操作已销毁的控件。
        self._primary_btn = None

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
               progress_kind=None, mandatory=None, danger=False,
               notes_sections=None):
        """重画整张内容。buttons: [(text, cmd, level)]，按从右到左排。

        `mandatory=None` 时从 `mgr.is_mandatory()` 取值（F0）：强制态即使某个
        状态方法忘了显式传参，也不会漏掉「强制更新」徽标。

        `notes_sections`（U06）：清单的可选分组说明 `{"fix": [...], ...}`。
        非空时说明区按「修复 / 新增 / 安全」分组渲染，且**不再重复渲染 `notes`**；
        为空/None/非法时照旧走 `notes` 的扁平列表（旧清单一个字不变）。
        """
        self._clear()
        if mandatory is None:
            mandatory = bool(self.mgr.is_mandatory())
        p = self.app.px
        pal = self._pal()
        paper = pal["paper"]
        fam = self.app.ui_family
        # 底部按钮栏先占位，内容多了也不会把按钮顶掉
        bottom = tk.Frame(self.body, bg=paper)
        bottom.pack(side="bottom", fill="x", pady=(p(10), 0))
        # U04（Batch10 10F）：原来整窗没有 focus_set、没有 <Return>，
        # 打开更新窗后焦点停在 Toplevel 自身（实测 focus_get() 是 `.!toplevel`），
        # 键盘用户必须手动 Tab 到按钮上才能动作。这里记下「主按钮」：
        # `buttons` 里 level="primary" 的那颗（每个状态的主动作都是它）。
        # 记下来而不是硬编码顺序——有些态主按钮在最右（立即更新），
        # 有些态没有 primary（下载中 buttons=[]），不能假设位置。
        primary_btn = None
        for text, cmd, level in reversed(list(buttons)):
            b = self._btn(bottom, text, cmd, level=level)
            b.pack(side="right", padx=(p(8), 0))
            if level == "primary" and primary_btn is None:
                primary_btn = b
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
        if notes or normalize_note_sections(notes_sections):
            self._note_area(notes, notes_sections)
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
            if progress_kind == "determinate":
                # U06.3③：下载态第二行（速度 / 剩余时间）。字号与颜色跟第一行
                # 一致，anchor=w；其余确定态（无）与不确定态不建这一行。
                self._rate_lbl = tk.Label(self.body, text=RATE_CALC_TEXT,
                                          font=self.app.f_ui_xs,
                                          fg=pal["text_muted"], bg=paper,
                                          anchor="w")
                self._rate_lbl.pack(fill="x")
        tip = tk.Frame(self.body, bg=paper)
        tip.pack(fill="both", expand=True)
        if progress_kind == "indeterminate":
            self._tick_anim()
        # 内容不足窗口高度时保持按钮沉底
        try:
            self.win.update_idletasks()
        except Exception:
            pass

        # ------------------------------------------------------ U04 初始焦点
        # 必须在 _build **末尾**做：`self._clear()` 每次会销毁全部子控件重建，
        # 焦点指向的 Button 也随之消失。所以每次重画完都要重新设一次，
        # 放在建按钮当时设等于刚设完就被下一轮 _clear 清掉。
        #
        # 窗口级 <Return> 也一并绑，解决「焦点在别处（比如用户点了说明区）时
        # 回车没反应」。按钮自己也有 <Return>（`_button` 里绑的），两级都在时
        # Tk 先派给控件、不冒泡，所以不会触发两次；只在焦点不在任何按钮上时，
        # 才由窗口级兜住。这就是"恰好触发一次"的机制。
        self._primary_btn = primary_btn
        if primary_btn is not None:
            try:
                primary_btn.focus_set()
            except Exception:
                pass
            try:
                # 解绑旧的再绑，避免多次 _build 后叠出多个处理函数（会重复触发）
                self.win.unbind("<Return>")
                self.win.bind("<Return>", self._on_return)
            except Exception:
                pass
        else:
            # 没有主按钮的态（下载/解压/安装中）：回车不该有任何副作用，
            # 但也别留着上一轮绑的旧处理函数去触发已经不存在的动作。
            try:
                self.win.unbind("<Return>")
            except Exception:
                pass

    def _on_return(self, event=None):
        """窗口级回车：等同点主按钮。带防重入。

        防重入的理由：这个动作会触发下载/安装，中途 `_build` 会重建按钮，
        连点两下回车可能进两次。`_return_firing` 在动作执行前置位，
        动作本身（cancel/install）都是异步起线程的，设进去就下不来——
        所以用「按窗口当前主按钮」的方式判重，换态后自然允许下一次。
        """
        if getattr(self, "_return_busy", False):
            return "break"
        b = getattr(self, "_primary_btn", None)
        if b is None:
            return "break"
        # 按钮已禁用（比如正在忙）就不该响应回车
        try:
            g = getattr(b, "_gw", None) or {}
            if not g.get("enabled", True) or g.get("busy"):
                return "break"
        except Exception:
            pass
        self._return_busy = True
        try:
            self.app._btn_activate(b)
        except Exception:
            try:
                b.event_generate("<ButtonRelease-1>")
            except Exception:
                pass
        finally:
            # 下一轮 _build 会换掉 _primary_btn；这里只解本轮的锁。
            # 用 after_idle 而不是立即解——立即解会让同一次按键产生的
            # 两次回调（窗口级 + 按钮级）都放行。
            try:
                self.win.after_idle(lambda: setattr(self, "_return_busy", False))
            except Exception:
                self._return_busy = False
        return "break"

    # ------------------------------------------------------------ 说明区（T09）
    def _note_max_h(self):
        """说明区的最大高度（物理像素）。矮屏再压一档，保证 meta 与按钮都在。"""
        p = self.app.px
        return p(120 if getattr(self.app, "_short", False) else 170)

    def _note_area(self, notes, notes_sections=None):
        """T09：可滚动的只读说明区，替代原来「6 逻辑行 + 静默 …」的截断。

        为什么用 `Text` 而不是 `Canvas + Label`：
        - 说明区要能被键盘选中复制（排障时用户会想要这段文字），Text 天然支持；
        - `wrap="word"` 已经能在汉字/空格处折行，超长 URL 也会在字符边界硬断，
          不会再溢出窗口；
        - 高度按内容自适应，最多到 `_note_max_h()`，到顶后由 `ThinBar` 接管滚动。

        高度为什么用「定高容器 + `pack_propagate(False)`」而不用 `Text(height=N)`：
        `Text` 的 `height` 是**字符行数**，实际占位还要叠加 `spacing3` 与内边距，
        实测 8 行会占 258px（上限 212），越限越多；定高容器直接按像素裁，
        上限就是上限，不会随字体/主题漂。

        按钮在 `_build` 里已经先 `pack(side="bottom")` 占位，这里再怎么长也顶不掉它。
        """
        p = self.app.px
        pal = self._pal()
        box = tk.Frame(self.body, bg=pal["surface2"], highlightthickness=1,
                       highlightbackground=pal["hair"])
        box.pack(fill="x", pady=(p(6), p(4)))
        inner = tk.Frame(box, bg=pal["surface2"])
        inner.pack(fill="both", expand=True, padx=(p(12), p(4)), pady=p(9))
        # viewport 是真正的定高盒子：高度由 _fit_note_height 按像素算好后写进来
        viewport = tk.Frame(inner, bg=pal["surface2"], height=p(60))
        viewport.pack(side="left", fill="both", expand=True)
        viewport.pack_propagate(False)
        txt = tk.Text(viewport, bg=pal["surface2"], fg=pal["text"], bd=0,
                      highlightthickness=0, relief="flat", wrap="word",
                      font=self.app.f_ui_s, cursor="arrow", height=1,
                      padx=0, pady=0, spacing1=0, spacing3=p(3))
        txt.pack(fill="both", expand=True)
        groups = normalize_note_sections(notes_sections)
        if groups:
            self._fill_sections(txt, groups)
        else:
            # 旧清单：与原实现逐字一致（T09 的 45 项判据就靠这条不变）
            txt.insert("1.0", notes)
        txt.configure(state="disabled")
        bar = None
        try:
            bar = self.app._thinbar(inner, command=txt.yview, orient="vertical",
                                    surface=pal["surface2"], grow=False, height=1)
            bar.pack(side="right", fill="y", padx=(p(2), 0))
            txt.configure(yscrollcommand=bar.set)
        except Exception:
            # 工厂不在（老版本 app / 单测桩）时至少保证能滚，不阻断弹窗
            bar = None
        # 滚轮：App 的全局派发器认 `_gw_handler`，只给可滚区挂标记
        def _wheel(e):
            if not txt.winfo_exists():
                return "break"
            step = -1 * (e.delta // 120) if getattr(e, "delta", 0) else (
                1 if getattr(e, "num", 0) == 5 else -1)
            txt.yview_scroll(step, "units")
            return "break"
        txt._gw_handler = _wheel
        txt.bind("<MouseWheel>", _wheel, add="+")
        txt.bind("<Button-4>", _wheel, add="+")
        txt.bind("<Button-5>", _wheel, add="+")
        self._note_txt = txt
        self._note_box = viewport
        self._note_bar = bar
        # 高度自适应失败不该阻断弹窗（说明能滚就行），但**不能静默**：
        # 这里原来写 `except Exception: pass`，而它正好吞掉了「桩对象没有 win」
        # 这类错误——表现是说明区永远停在初始的 60px，内容被裁，
        # 而没有任何日志。补一条 warn，出问题时至少能在日志里看到。
        try:
            self.win.update_idletasks()
            self._fit_note_height(txt)
        except Exception as exc:
            try:
                app = self.app
                log = getattr(app, "log", None)
                if callable(log):
                    log("更新说明区高度自适应失败（内容仍可滚动）：%s: %s"
                        % (type(exc).__name__, exc), "dim")
            except Exception:
                pass

    def _note_palette(self):
        """分组标题的三套颜色（U06.2②，固定用主题令牌，不写死色值）。

        为什么不能直接 `pal["accent"|"ok"|"danger"]`：实测在 `dark` / `glass` /
        `one` 等主题里，这三个强色铺在说明区底 `surface2` 上对比度只有
        2.4–3.7:1，低于 WCAG AA 正文门槛 4.5:1（分组标题是 12px 加粗正文）。
        按报告允许的「通过调整令牌/字重解决」：先用原令牌，若对 `surface2`
        的对比度不足 4.5 就与正文色 `text` 按 0.7 逐步混合，直到达标或降到
        0.05 为止；`hc` 已经是纯黑白，天然空闲。返回
        `{"fix": hex, "new": hex, "security": hex}`。
        """
        pal = self._pal()
        base = pal.get("surface2") or pal.get("paper") or ""
        body = pal.get("text") or ""
        out = {}
        for key, token in (("fix", "accent"), ("new", "ok"),
                           ("security", "danger")):
            col = pal.get(token)
            if not col or not base or not body:
                out[key] = col or body
                continue
            try:
                hot = TOK.contrast_ratio(col, base) < 4.5
            except Exception:
                hot = False
            t = 0.7
            while hot and t > 0.05:
                col = TOK.lerp_color(col, body, t)
                try:
                    hot = TOK.contrast_ratio(col, base) < 4.5
                except Exception:
                    break
                t *= 0.7
            out[key] = col
        return out

    def _fill_sections(self, txt, groups):
        """把分组说明写进只读 `Text`（U06.2②）。

        结构（每组）：
            修复（3）          ← 标题：加粗 + 语义色；括号内数字用 text_muted
            · 条目一
            · 条目二
            （空行）
        组间空一行；空组不出现在 `groups` 里（`normalize_note_sections`
        已经滤掉）。标题行末加一个换行，条目行末也加换行——`Text` 的
        `spacing3` 会给每行加行距，所以不用再手工插空行来控制间距，
        组间空行只插一个 "\n" 即可。
        """
        pal = self._pal()
        p = self.app.px
        colors = self._note_palette()
        bold = app_font(self.app, 12, True)
        txt.tag_configure("ns_title", foreground=pal["text"], font=bold)
        txt.tag_configure("ns_num", foreground=pal["text_muted"], font=bold)
        txt.tag_configure("ns_item", foreground=pal["text"])
        for idx, (key, name, items) in enumerate(groups):
            if idx:
                txt.insert("end", "\n")            # 组间空一行
            txt.insert("end", name, ("ns_title",))
            txt.insert("end", "（%d）" % len(items), ("ns_num",))
            txt.insert("end", "\n")
            for it in items:
                txt.insert("end", "· " + it + "\n", ("ns_item",))

    def _fit_note_height(self, txt):
        """把说明区高度收到「内容实际高度」，上限 `_note_max_h()`（像素）。

        `count("1.0", "end", "displaylines")` 拿的是**视觉行数**（已折行），
        不是逻辑行数——原来按逻辑行截断的毛病就在这个区别上。
        """
        view = getattr(self, "_note_box", None)
        try:
            lines = txt.count("1.0", "end", "displaylines")
        except Exception:
            lines = None
        if not lines:
            lines = len(str(txt.get("1.0", "end-1c")).splitlines()) or 1
        rows = max(1, int(lines[0] if isinstance(lines, (list, tuple)) else lines))
        try:
            line_h = int(txt.tk.call("font", "metrics",
                                     str(txt.cget("font")), "-linespace"))
        except Exception:
            line_h = self.app.px(20)
        gap = self.app.px(3)                       # 与 spacing3 保持一致
        need = rows * (max(1, int(line_h)) + gap)
        cap = self._note_max_h()
        want = max(self.app.px(24), min(need + self.app.px(4), cap))
        if view is not None:
            try:
                view.configure(height=want)
            except Exception:
                pass
        txt.yview_moveto(0.0)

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
    def show_checking(self, forced=False):
        """检查中。强制态（或 `forced=True`）不给任何按钮，检查完才能继续。"""
        forced = bool(forced or self.mgr.is_mandatory())
        if forced:
            self._build("", "正在检查更新",
                        desc="当前版本低于最低支持版本，正在获取必须安装的更新。"
                             "检查完成前不能继续使用旧版本。",
                        meta="当前版本 v%s" % CFG.APP_VERSION,
                        progress_kind="indeterminate", buttons=[])
        else:
            # T03：kicker 去掉——窗口标题已经是「软件更新」，标题「正在检查更新」，
            # 再来一行「软件更新」就是第三次重复；desc 里的「核对签名」偏技术，改人话。
            self._build("", "正在检查更新",
                        desc="正在连接更新源并核对版本，请稍候。",
                        meta="当前版本 v%s" % CFG.APP_VERSION,
                        progress_kind="indeterminate",
                        buttons=[("取消", self.close, "text")])
        self._set_pct("")

    def _set_rate(self, done, total, force=False):
        """喂一个进度点到 `DownloadRate`，按 250 ms 节流刷第二行（U06.3③）。

        采样**每次都做**（否则窗口内样本不全，速度永远算不准）；只是
        `configure(text=...)` 最多 250 ms 一次，避免数字来回跳。
        `force=True` 时不看节流（首次构建 / 下载完成那一刻要立刻出结果）。
        """
        if self._rate_lbl is None:
            return
        try:
            snap = self._rate_meter.update(done, total)
        except Exception:
            return
        now = time.monotonic()
        if not force and (now - self._last_rate_at) < _RATE_MIN_INTERVAL:
            return
        self._last_rate_at = now
        try:
            self._rate_lbl.configure(text=rate_text(snap))
        except Exception:
            pass

    def _set_pct(self, text):
        if self._pct_lbl is not None:
            try:
                self._pct_lbl.configure(text=text)
            except Exception:
                pass

    def show_no_source(self):
        # T05：这段原来是写给「打包的人」看的（客户端 / 打包配置 / https 链接 /
        # 内网共享目录），最终用户既看不懂也做不了。用户口径只留「找管理员要安装包」，
        # 构建排障细节下沉到日志（下面的 log 调用由 UpdateManager 记一条）。
        self._build("", "还没有配置更新源",
                    desc="当前安装包未配置更新地址，暂时无法检查更新。"
                         "请联系管理员获取新版安装包。",
                    meta="当前版本 v%s" % CFG.APP_VERSION,
                    buttons=[("关闭", self.close, "primary")])
        try:
            self.mgr.log("更新源未配置：请检查打包时的更新清单地址"
                         "（https 链接，或可信内网共享目录 / 本地目录）", "warn")
        except Exception:
            pass

    def show_up_to_date(self, latest=""):
        # T04：标题已经说了「已是最新版本」，desc 不再重复结论；
        # 关闭动作与其余弹窗统一叫「关闭」（原来叫「知道了」）。
        detail = "当前版本 v%s。" % CFG.APP_VERSION
        if latest and latest != CFG.APP_VERSION:
            detail += " 更新源最新为 v%s。" % latest
        self._build("", "当前已是最新版本",
                    desc=detail,
                    meta="检查时间：%s" % time.strftime("%Y-%m-%d %H:%M:%S"),
                    buttons=[("关闭", self.close, "primary")])

    def show_available(self, manifest):
        cur = CFG.APP_VERSION
        new = manifest.get("version", "")
        # T09/T10：不再按 6 逻辑行截断加「…」，全量交给可滚动说明区
        notes = _format_notes(manifest.get("notes"))
        size = manifest.get("size")
        meta_bits = []
        if size:
            meta_bits.append("更新包 %s" % _fmt_bytes(size))
        else:
            # U06.3①：size 缺失或为 0 时不再静默省略——用户至少要能看出
            # 「包大小信息缺失」，而不是以为更新包没有大小这回事。
            meta_bits.append("更新包大小未知")
        mandatory = bool(manifest.get("mandatory")) or bool(self.mgr.required_min_version())
        req = self.mgr.required_min_version()
        if mandatory:
            # F0 / T01：强制态只留「立即更新」和「退出程序」，不出现稍后/取消
            btns = [("立即更新", self.mgr.install, "primary"),
                    ("退出程序", self.mgr.quit_app, "text")]
        else:
            # T02：普通更新只留一个退出动作，删掉与「稍后再说」等价的「取消」
            btns = [("立即更新", self.mgr.install, "primary"),
                    ("稍后再说", self.close, "text")]
        desc = "当前 v%s  →  v%s" % (cur, new)
        if mandatory:
            low = req or new
            desc += ("\n当前版本低于最低支持版本 v%s，必须更新后才能继续使用，"
                     "完成后将自动重启。" % low)
        if not _is_frozen():
            desc += "\n（源码模式仅支持下载，自动安装请使用打包后的 EXE。）"
        self._build("", "发现新版本 v%s" % new, desc=desc, notes=notes,
                    meta="  ·  ".join(meta_bits), buttons=btns,
                    mandatory=mandatory,
                    notes_sections=manifest.get("notes_sections"))

    def show_blocked(self, reason):
        """`_update_guard` 拦截：强制态下不许「知道了」了事，只能先导出或退出。"""
        if self.mgr.is_mandatory():
            self._build("", "请先导出未完成的稿件",
                        desc="%s\n\n强制更新会重启程序并清空当前列表，"
                             "为避免丢失已排版未导出的稿件，请先返回导出；"
                             "导出后重新启动程序会再次进入强制更新。" % reason,
                        meta="当前版本 v%s，低于最低支持版本 v%s。" % (
                            CFG.APP_VERSION, self.mgr.required_min_version() or "?"),
                        buttons=[("返回导出稿件", self.mgr.defer_update_for_export, "primary"),
                                 ("退出程序", self.mgr.quit_app, "text")])
        else:
            self._build("", "现在还不能更新",
                        desc=reason,
                        meta="当前版本 v%s" % CFG.APP_VERSION,
                        buttons=[("知道了", self.close, "primary")])

    def show_progress(self, stage, done=0, total=0):
        if stage == "checking":
            self._stage = "checking"
            self.show_checking(forced=self.mgr.is_mandatory())
            return
        if stage == self._stage and self._canvas is not None:
            if stage == "downloading":
                self._prog = (done, total)
                self._draw_bar()
                self._set_pct(pct_text(done, total))
                self._set_rate(done, total)
            return
        self._stage = stage
        self._prog = (done, total)
        if stage == "downloading":
            # 强制态也允许「取消下载」，取消后回到强制提示（不释放主界面）
            self._build("", "正在下载更新…",
                        desc="下载完成后会自动校验文件并安装。",
                        meta="当前版本 v%s  →  v%s" % (
                            CFG.APP_VERSION, self.mgr.new_version()),
                        progress_kind="determinate",
                        buttons=[("取消下载", self.mgr.cancel_download, "text")])
            self._prog = (done, total)
            self._draw_bar()
            self._set_pct(pct_text(done, total))
            self._set_rate(done, total, force=True)
        elif stage == "verifying":
            self._build("", "正在校验更新包…",
                        desc="正在校验文件完整性，请勿关闭程序。",
                        progress_kind="indeterminate",
                        buttons=[])
        elif stage == "extracting":
            self._build("", "正在解压更新包…",
                        desc="正在准备新版本文件，请勿关闭程序。",
                        progress_kind="indeterminate",
                        buttons=[])
        elif stage == "installing":
            self._build("", "正在安装更新…",
                        desc="即将重启并完成安装，请稍候。",
                        progress_kind="indeterminate",
                        buttons=[])
        elif stage == "restarting":
            self._build("", "更新已就绪，即将重启",
                        desc="程序将自动重启并完成安装。",
                        progress_kind="indeterminate",
                        buttons=[])

    def show_failed(self, msg, retry=True):
        """失败态：强制更新下只有「重试」和「退出程序」，没有关闭出口。"""
        mandatory = bool(self.mgr.is_mandatory())
        btns = []
        if retry:
            btns.append(("重试", self.mgr.retry, "primary"))
        if mandatory:
            btns.append(("退出程序", self.mgr.quit_app, "text"))
            self._build("", "更新没有完成",
                        desc=str(msg or "发生了未知错误。") +
                             "\n\n当前版本低于最低支持版本 v%s，"
                             "更新完成前不能继续使用旧版本。" % (
                                 self.mgr.required_min_version() or "?"),
                        meta="当前版本 v%s，现有程序与数据未改动。" % CFG.APP_VERSION,
                        buttons=btns, danger=True, mandatory=True)
            return
        btns.append(("关闭", self.close, "text" if retry else "primary"))
        self._build("", "更新没有完成",
                    desc=str(msg or "发生了未知错误。"),
                    meta="当前版本 v%s，现有程序与数据未改动。" % CFG.APP_VERSION,
                    buttons=btns, danger=True, mandatory=False)

    def show_cancelled(self):
        """取消下载：强制态回到强制提示，普通态给重新检查。"""
        if self.mgr.is_mandatory():
            if self.mgr._manifest:
                self.show_available(self.mgr._manifest)
            else:
                self.show_failed("已取消下载。", retry=True)
            return
        self._build("", "已取消更新",
                    desc="未完成的临时文件已清理。",
                    meta="当前版本 v%s，程序与数据未改动。" % CFG.APP_VERSION,
                    buttons=[("再次检查", self.mgr.retry, "primary"),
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
        self._size_mismatch_logged = False
        self._shutting = False
        self._required = ""

    # ------------------------------------------------------------ F0 强制更新
    def required_min_version(self):
        """已知的最低版本要求（缓存）。当前版本已满足时顺手清缓存并返回空。

        文件缺失 / 损坏 / 读取异常一律当「无缓存」处理并记日志——
        绝不让一个坏掉的缓存文件把用户永久锁在强制态。
        """
        path = _required_file()
        if not path:
            return ""
        try:
            if not os.path.isfile(path):
                self._required = ""
                return ""
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception as ex:
            self.log("最低版本要求缓存读取失败（按无缓存处理）：%s" % ex, "warn")
            self._required = ""
            return ""
        if not isinstance(data, dict):
            self.log("最低版本要求缓存格式不对（按无缓存处理）", "warn")
            self._required = ""
            return ""
        try:
            schema = int(data.get("schema_version") or 0)
        except Exception:
            schema = 0
        if schema != _REQUIRED_SCHEMA:
            if schema == 1:
                # 1 号 schema 期间存在「普通清单 version 被误当最低版本」的缺陷，
                # 存量缓存不可信：直接删掉，别再每启动一次刷一条警告。
                # 见 _REQUIRED_SCHEMA 处的说明。
                self.log("检测到旧版最低版本要求缓存（schema 1，可能被误写），已清除", "warn")
                self._clear_required()
                self._required = ""
                return ""
            self.log("最低版本要求缓存版本不识（%s，按无缓存处理）" % schema, "warn")
            self._required = ""
            return ""
        ver = _valid_version(data.get("min_version"))
        if not ver:
            self.log("最低版本要求缓存里的版本号非法（按无缓存处理）", "warn")
            self._required = ""
            return ""
        if not _version_lt(CFG.APP_VERSION, ver):
            # 已经追平或超过要求：缓存自动失效
            self._clear_required()
            return ""
        self._required = ver
        return ver

    def is_mandatory(self):
        """所有弹窗/关闭/启动分支统一用这个判定是否为强制更新。"""
        if self._manifest and self._manifest.get("mandatory"):
            return True
        return bool(self.required_min_version())

    def _save_required(self, min_version, source_version=""):
        """原子写入最低版本要求（临时文件 + os.replace，断电不留半截）。"""
        ver = _valid_version(min_version)
        if not ver:
            return False
        path = _required_file()
        if not path:
            return False
        data = {
            "schema_version": _REQUIRED_SCHEMA,
            "min_version": ver,
            "source_version": _valid_version(source_version) or ver,
            "saved_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        tmp = path + ".tmp"
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, path)
        except Exception as ex:
            try:
                if os.path.exists(tmp):
                    os.remove(tmp)
            except Exception:
                pass
            self.log("最低版本要求写入失败：%s" % ex, "warn")
            return False
        self._required = ver
        return True

    def _clear_required(self):
        """清除缓存（不存在忽略）；失败只记日志，不阻塞业务。"""
        self._required = ""
        path = _required_file()
        if not path:
            return
        try:
            if os.path.isfile(path):
                os.remove(path)
                self.log("已清除最低版本要求缓存（当前版本已满足）", "dim")
        except Exception as ex:
            self.log("最低版本要求缓存清除失败：%s" % ex, "warn")

    def _remember_manifest_mandatory(self, manifest):
        """把清单里的强制要求落盘；清单撤销强制且已满足时清盘。

        `min_version` 缺省时用 `version` 兜底——`app_updater` 把「低于
        min_version」归一成 `mandatory=True` 时不保证回填 `min_version`。
        """
        if not isinstance(manifest, dict):
            return
        if manifest.get("mandatory"):
            target = (_valid_version(manifest.get("min_version"))
                      or _valid_version(manifest.get("version")))
            if target and _version_lt(CFG.APP_VERSION, target):
                if self._save_required(target, manifest.get("version")):
                    self.log("已记录最低版本要求 v%s（断网/重启后仍会拦截）" % target, "dim")
                return
            if target:
                # 要求已被当前版本满足（清单过期），不必留缓存
                self._clear_required()
            return
        # 非强制清单：先看远端这次怎么说，再决定缓存留不留。
        #
        # 2026-12-24 修：原来只看「当前版本是否满足**缓存值**」，于是出现
        # 「厂商已撤销强制要求、用户却永久锁死」——
        #   · 旧的强制清单把 min_version=99.0.0 落了盘；
        #   · 厂商后来发一份普通清单（min_version=4.0.0，本机 4.1.9 已满足）；
        #   · 这里 `req=99.0.0` 而 `4.1.9 < 99.0.0` 仍成立 → 缓存不清；
        #   · 结果：明明远端已不强制，界面却继续显示「强制更新 v99.0.0」，
        #     按钮只剩「立即更新 / 退出程序」，用户没有任何出路。
        # 实测就是这么复现的（见 _中间产物/03-测试临时输出/f0_exe/shots/）。
        #
        # 正确口径：**清单是权威**。它这次声明的要求若已被当前版本满足
        # （或压根没声明），说明强制已撤销，缓存必须让位。
        # 只有一种情况要保缓存：清单声明的要求**仍未满足**——那种时候
        # `app_updater` 会把 `mandatory` 归一成 True，本来就进不到这个分支；
        # 万一它没归一，这里也不该替用户撤销，留着更安全（防断网绕过）。
        #
        # ── 2026-12-24 二次修（严重回归，务必看清楚）──────────────
        # 上一版这里写的是：
        #     declared = _valid_version(manifest.get("min_version")) \
        #                or _valid_version(manifest.get("version"))
        # 即 `min_version` 缺失时**用 `version` 兜底**。这个兜底是错的：
        # 任何一份普通更新清单都是「version=新版」，于是一台 4.1.9 只要
        # 检查到 4.1.10 的**非强制**清单，就会走「4.1.9 < 4.1.10 成立」→
        # `_save_required("4.1.10")` 把「最低支持版本」写进缓存，
        # 下次启动直接弹「当前版本低于最低支持版本 v4.1.10 / 强制更新」，
        # 按钮只剩「立即更新 / 退出程序」。
        # 用户实测撞上（4.1.9 首次启动即被强制）。
        #
        # 兜底当初是为了兼容「app_updater 把 mandatory 归一成 True 却不回填
        # min_version」。但那种情况 `manifest.get("mandatory")` 已经是真值，
        # 上面那个分支就处理完了，**根本走不到这里**。所以这里只该认
        # `min_version` 本身：没声明 = 没有最低版本要求 = 清缓存。
        declared = _valid_version(manifest.get("min_version"))
        if declared and _version_lt(CFG.APP_VERSION, declared):
            self._save_required(declared, manifest.get("version"))
            return
        self._clear_required()

    def _show_required_failure(self, msg):
        """强制态下的失败：只给「重试」「退出程序」，不得放行主界面。"""
        self._ensure_dialog()
        if self.dialog:
            self.dialog.show_failed(msg, retry=True)

    def quit_app(self):
        """「退出程序」：干净退出，且绝不写入任何「跳过/忽略更新」状态。"""
        self.log("用户选择退出程序（未满足最低版本要求）", "warn")
        try:
            self.shutdown()
        except Exception:
            pass
        for name in ("save_settings", "stop_polling"):
            fn = getattr(self.app, name, None)
            if callable(fn):
                try:
                    fn()
                except Exception:
                    pass
        try:
            self.root.destroy()
        except Exception:
            pass

    def defer_update_for_export(self):
        """有未导出稿件：先让用户回去导出，重启后再次进入强制流程。"""
        self.log("强制更新被未导出稿件拦下：先返回导出，导出后重启会再次要求更新", "warn")
        try:
            if self.dialog is not None:
                self.dialog.close()
        except Exception:
            pass
        try:
            self.notify("请先导出未完成的稿件；导出完成后重新启动程序会继续强制更新。", "warn")
        except Exception:
            pass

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

    def update_policy(self):
        """更新拒绝策略预设：优先读环境变量（排障用），否则取构建配置，默认 balanced。"""
        raw = (os.environ.get("GONGWEN_UPDATE_POLICY") or "").strip().lower()
        if raw in ("balanced", "strict"):
            return raw
        cfg = str(getattr(CFG, "UPDATE_POLICY", "balanced") or "balanced").strip().lower()
        return cfg if cfg in ("balanced", "strict") else "balanced"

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
            # 迭代18（质检 Q1）：备份只保留最近 N 份
            backup_keep_count=getattr(CFG, "BACKUP_KEEP_COUNT", 3),
            # 迭代20（2026-12-24）：提权自更新不再一律拒绝。改用上游 v1.5 策略（默认
            # balanced），并由 app_updater 在替换脚本写出后收窄其 DACL，
            # 真正断掉「低权限进程改写脚本 → elevated 执行」这条提权链。
            policy=self.update_policy(),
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
            # F0 启动门禁：缓存里还有未满足的最低版本要求时，主窗口一出现就被
            # 不可取消的模态窗抓住，连「等 1.6 秒再检查」的窗口都不给。
            if self.required_min_version():
                self._ensure_dialog()
                if self.dialog:
                    self.dialog.show_checking(forced=True)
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
        # F0：即使 AUTO_UPDATE=False，只要缓存里还有未满足的最低版本要求，也必须核对。
        try:
            req = self.required_min_version()
            if self.sources():
                if req or self.auto_enabled():
                    self._startup_check_pending = True
                    self._auto_job = self.root.after(1600, self._auto_tick)
            elif req:
                self._show_required_failure(
                    "当前版本低于最低支持版本 v%s，但没有可用的更新源。\n"
                    "请联系管理员获取新版安装包，或检查网络后重试。" % req)
        except Exception:
            pass

    def _auto_tick(self):
        self._auto_job = None
        if self._shutting:
            return
        force = self._startup_check_pending
        self._startup_check_pending = False
        req = self.required_min_version()
        if not self.sources():
            if req:
                self._show_required_failure(
                    "当前版本低于最低支持版本 v%s，但没有可用的更新源。\n"
                    "请联系管理员获取新版安装包，或检查网络后重试。" % req)
            return
        # 首次启动核对（force）和「有未满足要求」都不受 AUTO_UPDATE=False 影响
        if not force and not req and not self.auto_enabled():
            return
        self.check(manual=False, force=force, bypass_auto=bool(force or req))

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

    def check(self, manual=False, force=None, bypass_auto=False):
        """检查更新。manual=True 一定弹窗；自动检查仅在有新版时弹窗。

        force=True 跳过 check_interval 节流（启动后的首次自动检查用，迭代13）。
        bypass_auto=True 时不受 AUTO_UPDATE=False 限制（F0：已确认最低版本要求、
        或启动首次核对时必须核对，否则强制更新会被一个开关绕过）。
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
                    self.dialog.show_checking(forced=self.is_mandatory())
            return
        urls = self.sources()
        if manual:
            self._ensure_dialog()
            self.dialog.show_checking(forced=self.is_mandatory())
        if not urls:
            if manual and self.dialog:
                self.dialog.show_no_source()
            elif self.is_mandatory():
                self._show_required_failure(
                    "当前版本低于最低支持版本 v%s，但没有可用的更新源。\n"
                    "请联系管理员获取新版安装包，或检查网络后重试。"
                    % (self.required_min_version() or "?"))
            return
        if not manual and not bypass_auto and not self.auto_enabled():
            return
        try:
            upd = self._make_updater()
        except Exception as ex:
            self.log("更新配置有误：%s" % ex, "err")
            if self.is_mandatory():
                self._show_required_failure("更新配置有误，无法完成必须安装的更新：%s\n"
                                            "请联系管理员获取新版安装包。" % ex)
            elif manual and self.dialog:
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
            # F0：先把「必须装到哪个版本」落盘，再弹窗——即使这一刻断网/被杀进程，
            # 下次启动照样拦人。
            self._remember_manifest_mandatory(manifest)
            self._ensure_dialog()
            self.dialog.show_available(manifest)
            self.log("发现新版本 v%s" % manifest.get("version"), "ok")
            return
        st = status.get("status", "failed")
        if st == "up_to_date":
            # 权威检查确认已最新：强制缓存该清了
            self._clear_required()
            self.log("检查更新：当前已是最新版本 v%s" % CFG.APP_VERSION, "dim")
            if manual:
                self._ensure_dialog()
                self.dialog.show_up_to_date(status.get("latest", ""))
            else:
                self._schedule_auto_next()
            return
        req = self.required_min_version()
        if not manual and st in ("throttled", "backoff", "not_checked"):
            # 距上次检查还没到间隔（或刚失败在退避）：静默跳过，不算失败。
            # F0：但如果缓存里有未满足的最低版本要求，就不能静默放行。
            if req:
                self._show_required_failure(
                    "当前版本低于最低支持版本 v%s，暂时无法从更新源确认最新版本。\n"
                    "请检查网络后重试，或联系管理员获取新版安装包。" % req)
                return
            self._schedule_auto_next()
            return
        reason = status.get("reason") or "所有更新源都不可用"
        self.log("检查更新失败：%s" % reason, "warn" if not manual else "err")
        if req:
            self._show_required_failure(
                "当前版本低于最低支持版本 v%s，检查更新失败：%s\n\n"
                "请检查网络或更新源后重试，或联系管理员获取新版安装包。"
                % (req, reason))
            return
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
        self._size_mismatch_logged = False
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
        # U06.3①：HTTP 流没给 Content-Length（total=0）时回退用清单里的 size，
        # 否则界面永远显示「已下载 x MB」而算不出百分比与剩余时间。
        # 这里仍在下载线程，只改局部变量并入队——**不碰任何 Tk 控件**。
        try:
            done = int(done or 0)
            total = int(total or 0)
        except (TypeError, ValueError):
            done, total = 0, 0
        if not total:
            total = int((self._manifest or {}).get("size") or 0)
        # HTTP 实际 total 与 manifest.size 差 >1% 时记一条 warn（不改变 UI，
        # 界面以实际下载流为准）。只在首次看到 total 时记一次，免得刷屏。
        try:
            m_size = int((self._manifest or {}).get("size") or 0)
        except Exception:
            m_size = 0
        if m_size > 0 and total > 0 and abs(total - m_size) > m_size * 0.01:
            if not getattr(self, "_size_mismatch_logged", False):
                self._size_mismatch_logged = True
                try:
                    self.log("更新包大小与清单不一致：下载流 total=%d，清单 size=%d，"
                             "以实际下载流为准" % (total, m_size), "warn")
                except Exception:
                    pass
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
