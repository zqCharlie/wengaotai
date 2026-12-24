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

import os

from wengao.app import gw_job as J


# ---------------------------------------------------------------- 历史列表

def history(limit=50):
    """任务中心左栏：[{id, created, name, summary, counts, total, seconds,
    preset_key, rule_hash, out_dir, finished, items}]，新的在前。

    每项带上 `items` 是刻意的：右栏要立刻显示逐文件结果，再点一次去读盘
    会让「点一下历史」出现可见延迟。作业项本身不含正文，几十条无所谓。
    """
    out = []
    for job in J.recent_jobs(limit=limit):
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
            "out_dir": job.spec.out_dir,
            "stage": job.stage,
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


def cleanup(keep_days=0, keep_ids=None):
    """清历史（只删记录，不删成品）。`keep_ids` 里的永不删。"""
    return J.cleanup_jobs(keep_days=keep_days, keep_ids=keep_ids)


def unsettled():
    """启动提示用：未收尾的作业列表（只找不跑，必须用户点）。"""
    return J.unsettled_jobs()


def output_dirs(jobs):
    """这批历史涉及到的输出目录（去重、只留存在的），给「打开输出目录」用。"""
    seen, out = set(), []
    for job in jobs or []:
        d = job.spec.out_dir or ""
        if not d and job.items:
            d = os.path.dirname(os.path.abspath(job.items[0].dst or
                                               job.items[0].src or ""))
        if d and d not in seen and os.path.isdir(d):
            seen.add(d)
            out.append(d)
    return out
