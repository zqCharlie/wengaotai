# -*- coding: utf-8 -*-
"""任务中心的服务端逻辑（O10）：历史列表、逐项操作计划、汇总导出。

**为什么不是 UI 代码**：「点『重试失败』应该重跑哪几项」「历史上这一批的计数
到底对不对」「导出 CSV 的列是什么」——这些是业务判断，与 Tk 无关。
放进 UI 就会变成「界面上看着 3 成功 1 失败，导出的报告写 4 成功」这类谁都不认账
的偏差。所以判断全在这里，界面只负责把结果画出来。

**边界**（`test_layers` 守）：app 层，只用 infra / doc / check / app，
**不 import tkinter、不 import main**。

三条硬规则，对应报告 O10 的验证项：

1. **计数只有一个来源**：`Job.counts()`。以前界面自己数 `self.files` 里
   `status == "已完成"` 的行，作业清单另数一遍 item.status，两者对不上时
   （比如取消后界面把行标「已取消」）导出报告和界面显示就会互相打脸。
2. **重试只排队，不动已完成**：`retry_plan()` 只返回 `fail / missing / pending`
   的下标；`done / skipped` 一个都不进去。对应验证项②「成功项不重复写文件」。
3. **导出字段与 `check_report_v1` 同风格**：显式列名、显式单位，不做嵌套。

依赖：`gw_job`（同层）、`gw_paths`（infra）。
"""

import json
import os
import subprocess

from wengao.app import gw_job as J


# ---------------------------------------------------------------- 统一统计（U05）

def job_stats(job):
    """U05 的统一统计口径：界面、导出报告、测试三处共用这一份。

    实现落在 `gw_job.job_stats`（`export_report` 也要用同样的字段，
    它不能反向 import 本模块），这里只做转发——保证「只有一个实现」。
    """
    return J.job_stats(job)


# ---------------------------------------------------------------- 历史列表

# U05：默认最多加载 500 条（原来固定截断 60）。`limit=None` 表示「全部保留记录」。
HISTORY_DEFAULT_LIMIT = 500


def history(limit=None):
    """任务中心左栏：[{id, created, name, summary, counts, total, seconds,
    preset_key, rule_hash, out_dir, finished, items, stats}]，新的在前。

    每项带上 `items` 是刻意的：右栏要立刻显示逐文件结果，再点一次去读盘
    会让「点一下历史」出现可见延迟。作业项本身不含正文，几十条无所谓。

    U05：每条加 `stats`（`job_stats` 的返回值）；默认上限从 60 提到 500，
    `limit=None` 表示「不截断」。旧字段一个都没删（兼容既有测试与调用）。
    """
    cap = HISTORY_DEFAULT_LIMIT if limit is None else limit
    out = []
    for job in J.recent_jobs(limit=cap):
        c = job.counts()
        out.append({
            "id": job.id,
            "created": job.created,
            "finished": job.finished,
            "name": job.spec.name or _auto_name(job),
            "summary": job.summary_line(),
            "counts": c,
            "total": job.total(),
            "seconds": job.duration(),
            "preset_key": job.spec.preset_key,
            "rule_hash": job.spec.rule_hash,
            # 迭代24：导出过的批次以导出目录为准（与 stats.out_dir 同一口径）
            "out_dir": getattr(job.spec, "export_dir", "") or job.spec.out_dir,
            "stage": job.stage,
            "stats": job_stats(job),
            "job": job,
        })
    return out


def _auto_name(job):
    """没起名字的历史：用「日期 + 份数」自动标一个，总比空着强。"""
    day = (job.created or "")[:10].replace("-", "/")
    first = ""
    if job.items:
        first = os.path.splitext(os.path.basename(job.items[0].src or ""))[0]
    return "%s · %d 份%s" % (day or "历史批次", job.total(),
                            ("（" + first + "…）") if first else "")


def detail(job_id):
    """单个作业的完整视图；找不到返回 None（界面据此显示「记录已不在」）。"""
    job = J.load(job_id)
    if job is None:
        return None
    return {"job": job, "rows": item_rows(job), "summary": job.summary_line(),
            "export": {fmt: J.export_report(job, fmt) for fmt in ("json", "csv", "md")}}


def item_rows(job):
    """逐文件结果，字段与导出报告同构（界面和 CSV 不会各说一套）。"""
    rows = []
    for i, it in enumerate(job.items):
        rows.append({
            "i": i,
            "name": it.name,
            "src": it.src,
            "dst": it.dst,
            "status": it.status,
            "status_cn": it.status_cn,
            "seconds": it.seconds,
            "code": it.code,
            "error": it.error,
            "kind": getattr(it, "kind", "") or "",
            "verdict": (it.check or {}).get("verdict", "") if it.check else "",
            "can_retry": it.status in (J.FAIL, J.MISSING, J.PENDING, J.CANCELLED),
            "can_open": bool(it.dst) and os.path.isfile(it.dst),
        })
    return rows


# ---------------------------------------------------------------- 筛选

STATUS_FILTERS = (("", "全部"), (J.DONE, "已完成"), (J.FAIL, "失败"),
                  (J.PENDING, "待排"), (J.SKIPPED, "已跳过"),
                  (J.CANCELLED, "已取消"), (J.MISSING, "源文件不在"))


def filter_rows(rows, status="", keyword=""):
    """按状态与关键词筛。关键词匹配文件名、错误说明与成品名（不搜正文）。"""
    out = list(rows or [])
    if status:
        out = [r for r in out if r["status"] == status]
    kw = (keyword or "").strip().lower()
    if kw:
        out = [r for r in out
               if kw in (r["name"] or "").lower()
               or kw in (r["error"] or "").lower()
               or kw in (r["dst"] or "").lower()]
    return out


# ---------------------------------------------------------------- 搜索（U05）

def _job_hit(job, kw, status=""):
    """一条历史命中哪些文件：只看 manifest 元数据与 item 文本字段，不读正文。

    `status` 非空时**逐项取交集**：命中项必须同时满足「状态 = status」与
    「关键词命中」——与右栏 `filter_rows(rows, status, keyword)` 是同一口径。
    关键词命中批次本身（id/名称/标准/输出目录）时，退化为「该状态下的全部项」。
    """
    hits = []
    meta = " ".join([
        job.id or "", job.spec.name or "",
        job.spec.preset_key or "", job.spec.out_dir or "",
        getattr(job.spec, "export_dir", "") or "",
    ]).lower()
    for i, it in enumerate(job.items):
        if status and it.status != status:
            continue
        hay = " ".join([it.name or "", it.src or "", it.dst or "",
                        it.error or "", getattr(it, "kind", "") or ""]).lower()
        if kw in hay:
            hits.append(i)
    if hits:
        return hits
    if kw in meta:
        # 命中批次本身：该状态（或全部）的文件都算命中
        return [i for i, it in enumerate(job.items)
                if not status or it.status == status]
    return []


def search_jobs(keyword="", status="", limit=HISTORY_DEFAULT_LIMIT, rows=None):
    """U05 ②：按关键词找批次。返回
    `[{job 摘要同 history, match_count, matched_indexes}]`。

    只匹配 manifest 的元数据与 item 文本字段（文件名/路径/错误/文种），
    **不读 docx 正文**——搜索要的是「谁」不是「内容里有」；
    读正文会把一次搜索拖成几十秒的磁盘扫描。大小写不敏感、忽略首尾空格。
    关键词与状态**逐项取交集**（见 `_job_hit`）。

    `rows` 给界面用：任务中心已经把 `history()` 的结果拿在手里了，每敲一个字
    都重新扫一遍磁盘没必要（500 条记录 × 每次按键 = 明显卡顿）。传进来就
    不再读盘；不传则照旧自己 `history(limit=limit)`。
    """
    kw = (keyword or "").strip().lower()
    out = []
    pool = rows if rows is not None else history(limit=limit)
    for row in pool:
        job = row.get("job") or J.load(row.get("id") or "")
        if job is None:
            continue
        idx = _job_hit(job, kw, status) if (kw or status) \
            else list(range(len(job.items)))
        if not idx and (kw or status):
            continue
        out.append(dict(row, job=job, match_count=len(idx), matched_indexes=idx))
    return out


# ---------------------------------------------------------------- 批量操作

def retry_plan(job):
    """该重跑哪些项：只挑 `fail / missing / pending / cancelled`。

    **绝不包含 done/skipped**——这是 O10 验证项②「成功项不重复写文件」的实现点。
    `missing` 也放进来：用户在别处把源稿放回来了，点重试就该跑；
    源稿真没了的话 `JobRunner` 会把它的状态改回 `missing` 并在事件里说清。
    """
    plan = []
    for i, it in enumerate(job.items):
        if it.status in (J.FAIL, J.PENDING, J.MISSING):
            plan.append(i)
        elif it.status == J.CANCELLED:
            plan.append(i)
    return plan


def failed_plan(job):
    """只重试失败项（「重试全部失败」那颗按钮）。"""
    return [i for i, it in enumerate(job.items) if it.status == J.FAIL]


def settle_plan(job):
    """还有没有「未收尾」：有就允许显示「继续未完成」。

    口径与 `retry_plan` **必须一致**：任务中心那颗按钮既叫「继续未完成」，
    点下去就该把这批所有还没排出来的项都排掉。`Job.NEEDS_RUN` 不含
    `cancelled`（领域层的意思是「取消是用户主动的终点」），但界面上
    「取消了还没排完」与「失败了」对用户是同一件事——都得能再点一次。
    所以这里用 `retry_plan` 的结果，不直接读 NEEDS_RUN。
    """
    return retry_plan(job)


def counts_text(job):
    """一句话计数，给界面标题右侧与导出报告共用。"""
    c = job.counts()
    bits = []
    for k in (J.DONE, J.FAIL, J.CANCELLED, J.SKIPPED, J.PENDING, J.MISSING):
        if c.get(k):
            bits.append("%s %d" % (J.STATE_CN[k], c[k]))
    return " · ".join(bits) or "（空批次）"


# ---------------------------------------------------------------- 导出与清理

def export(job, fmt="json", path=None):
    """导出报告。`path` 为空时返回文本，否则落盘（原子写）并返回路径。"""
    return J.export_report(job, fmt=fmt, path=path)


def cleanup(keep_days=0, keep_ids=None, keep_count=0, dry_run=False):
    """清历史（只删记录，不删成品）。`keep_ids` 里的永不删。

    U05：透传 `keep_count` 与 `dry_run`；`keep_count>0` 与 `keep_days>0`
    同时传会抛 `ValueError`（见 `J.cleanup_jobs`）。
    """
    return J.cleanup_jobs(keep_days=keep_days, keep_ids=keep_ids,
                          keep_count=keep_count, dry_run=dry_run)


def cleanup_preview(policy=None, keep_ids=None, keep_count=0, keep_days=0):
    """U05 ④：清理弹窗的实时预览（**只算不删**）。

    `policy` 可以是 `{"mode": "count", "keep": 100, "days": 90}` 这种设置原样
    传进来（弹窗直接给设置里的 `task_history`），也可以不传、改给
    `keep_count` / `keep_days`。返回
    `{remove_count, keep_count, remove_ids, kept_ids, errors}`。
    """
    mode, kc, kd = "", keep_count, keep_days
    if isinstance(policy, dict):
        mode = str(policy.get("mode") or "count")
        try:
            if mode == "count":
                kc = int(policy.get("keep") or 0)
                kd = 0
            else:
                kd = int(policy.get("days") or 0)
                kc = 0
        except (TypeError, ValueError):
            kc, kd = 0, 0
    got = cleanup(keep_days=kd, keep_ids=list(keep_ids or []),
                  keep_count=kc, dry_run=True)
    return {
        "remove_count": len(got["would_remove"]),
        "keep_count": len(got["kept"]),
        "remove_ids": list(got["would_remove"]),
        "kept_ids": list(got["kept"]),
        "errors": list(got["errors"]),
    }


# ---------------------------------------------------------------- 复制命令 / 配置（U05）

# U05 ⑤：Windows 命令行长度上界。cmd.exe 整行 8191，PyInstaller 启动器再吃一点，
# 留 7000 的余量 —— 超了就明确说「请改用复制本次配置」，不贴一条注定跑不起来的命令。
_CMD_MAX_CHARS = 7000


def _q(s):
    """Windows 命令行参数引号（`subprocess.list2cmdline` 同款规则）。"""
    return subprocess.list2cmdline([str(s)])


def cli_command(job, exe_path, script_path=None):
    """U05 ③：生成「续跑/复现本次作业」的命令行。返回
    `{text, warnings, too_long}`；**不 import Tk**，界面只拿文本去写剪贴板。

    形如
        "<exe>" --cli "<src1>" "<src2>" -o "<out_dir>" --preset gb9704 [--pdf] --resume <job_id>

    为什么不拼 `--rules`：8B 的 O07 明确不做规则快照，这里没有「当时的规则文件」
    可给；`rule_hash` 只能当提示用。要不要加，见返回的 warnings。
    """
    warnings = []
    parts = []
    if script_path:
        # 源码模式：python "<repo>/src/main.py" --cli ...
        parts.append(_q(exe_path))
        parts.append(_q(script_path))
        warnings.append("源码模式命令需在仓库根目录执行")
    else:
        if not exe_path:
            return {"text": "", "warnings": ["找不到可执行文件路径，无法生成命令"],
                    "too_long": False}
        parts.append(_q(exe_path))
    parts.append("--cli")
    for it in job.items:
        parts.append(_q(it.src))
    if job.spec.out_dir:
        parts.append("-o")
        parts.append(_q(job.spec.out_dir))
    if job.spec.preset_key:
        parts.append("--preset")
        parts.append(_q(job.spec.preset_key))
    if job.spec.to_pdf:
        parts.append("--pdf")
    parts.append("--resume")
    parts.append(_q(job.id))

    missing = [it for it in job.items if it.src and not os.path.exists(it.src)]
    if missing:
        warnings.append("%d 个源文件已不存在，续跑时会标记失败" % len(missing))
    c = job.counts()
    if job.total() and c.get(J.DONE, 0) == job.total():
        warnings.append("本批已全部完成，续跑会跳过已完成项")
    if job.spec.overrides:
        warnings.append("本次有界面参数覆盖，命令行仅按标准预设复现，"
                        "完整参数见「复制本次配置」")
    if job.spec.rule_hash:
        warnings.append("规则指纹 %s（命令行不传 --rules，按当前规则执行）"
                        % job.spec.rule_hash)

    text = " ".join(parts)
    if len(text) > _CMD_MAX_CHARS:
        return {"text": "", "warnings": warnings, "too_long": True}
    return {"text": text, "warnings": warnings, "too_long": False}


CONFIG_SCHEMA = "gw_job_config_v1"


def _safe_overrides(job):
    """配置文本里的 `overrides`：**把源文件绝对路径换成序号+文件名**。

    manifest 里 `overrides` 的键是源文件的绝对路径（`main._new_job` 就是拿
    `files[i]["path"]` 当键写的），原样复制出去等于把稿件路径带给了收件人——
    与 U05「配置文本不含源文件列表/源文件绝对路径」直接冲突。
    所以要展示覆盖参数时不丢信息，只把「哪个文件」降级成 `001:报告.docx`
    这种不含目录的形式；真正要路径走「复制本次命令」。
    """
    ov = job.spec.overrides or {}
    if not ov:
        return {}
    index = {}
    for i, it in enumerate(job.items):
        index[os.path.abspath(it.src)] = "%03d:%s" % (i + 1, it.name)
    out = {}
    for k, v in ov.items():
        key = index.get(os.path.abspath(str(k)), os.path.basename(str(k)) or str(k))
        if isinstance(v, dict) and v:
            out[key] = dict(v)
    return out


def job_config_text(job):
    """U05 ③：本次作业的参数摘要 JSON 文本（schema `gw_job_config_v1`）。

    **不含源文件列表 / 源文件绝对路径**（要发同事或贴 issue，不能把稿件路径带出去）；
    也不含全局设置/凭据/日志。要路径请用「复制本次命令」。
    旧记录缺 `auto_check/want_sha/overrides` 时 `partial=true`
    （见 `JobSpec.env_partial`）。
    """
    payload = {
        "schema": CONFIG_SCHEMA,
        "job_id": job.id,
        "name": job.spec.name or "",
        "created": job.created or "",
        "finished": job.finished or "",
        "app_version": job.spec.app_version or "",
        "preset_key": job.spec.preset_key or "",
        "rule_hash": job.spec.rule_hash or "",
        "out_dir": job.spec.out_dir or "",
        # 迭代24：节点3 导出目录（未导出时为空串，与 out_dir 分开两个键）
        "export_dir": getattr(job.spec, "export_dir", "") or "",
        "to_pdf": bool(job.spec.to_pdf),
        "auto_check": bool(job.spec.auto_check),
        "want_sha": bool(job.spec.want_sha),
        "overrides": _safe_overrides(job),
        "partial": bool(getattr(job.spec, "env_partial", False)),
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)


def unsettled():
    """启动提示用：未收尾的作业列表（只找不跑，必须用户点）。"""
    return J.unsettled_jobs()


def output_dirs(jobs):
    """这批历史涉及到的输出目录（去重、只留存在的），给「打开输出目录」用。

    迭代24：导出过的批次优先返回导出目录（用户节点3 选的位置），
    没导出过的旧批次仍按原规则（spec.out_dir → 首项 dst/src 的目录）。
    """
    seen, out = set(), []
    for job in jobs or []:
        d = getattr(job.spec, "export_dir", "") or ""
        if not d:
            d = job.spec.out_dir or ""
        if not d and job.items:
            d = os.path.dirname(os.path.abspath(job.items[0].dst or
                                               job.items[0].src or ""))
        if d and d not in seen and os.path.isdir(d):
            seen.add(d)
            out.append(d)
    return out
