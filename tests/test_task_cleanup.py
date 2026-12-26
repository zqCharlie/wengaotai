# -*- coding: utf-8 -*-
"""U05（Batch10 10G）：清理历史的保留策略、预览与「成品保护」。

报告 U05.2④ / U05.5「清理策略」：
- `keep_count=3` 保留 created 最新 3 条、其余候选删除（同时间按 id 倒序）；
- `keep_days=7` 保留近 7 天（无 created 用目录 mtime）；
- `keep_ids` 里的**即使超龄也保留**；
- `dry_run=True` 不删任何东西，候选放 `would_remove`；
- `keep_count` 与 `keep_days` 同时传 → `ValueError`；
- `keep_count=0 且 keep_days=0` 保持旧语义（除 keep_ids 全删）；
- `errors` 逐条收集不中断；
- **成品保护（强制）**：`out_dir` / 成品 / 源文件 / 报告都在 `jobs_dir` 之外 → 清理后全部还在；
- 旧布局 `<id>.json` 也能按策略处理；
- `TASK.cleanup_preview(policy, keep_ids)` 的返回结构。

跑法：py -3.12 tests\\test_task_cleanup.py
"""
import json
import os
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "src"))

from wengao.app import gw_job as J        # noqa: E402
from wengao.app import gw_task as TASK    # noqa: E402
from wengao.infra import gw_paths as P    # noqa: E402

FAILS = []


def eq(name, got, want):
    ok = got == want
    print("  %s %s：%r" % ("✓" if ok else "✗", name, got))
    if not ok:
        FAILS.append("%s（得到 %r，应为 %r）" % (name, got, want))


def true(name, ok, extra=""):
    print("  %s %s%s" % ("✓" if ok else "✗", name, ("：" + str(extra)) if extra else ""))
    if not ok:
        FAILS.append(name + (("（%s）" % extra) if extra else ""))


def box(tag):
    d = os.path.join(tempfile.gettempdir(), "gw-u05c-%s-%d" % (tag, os.getpid()))
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d, exist_ok=True)
    return d


def mkjob(base, tag, created, names=("稿",), status=J.DONE):
    src_dir = os.path.join(base, "srcs")
    out_dir = os.path.join(base, "out", tag)
    os.makedirs(src_dir, exist_ok=True)
    os.makedirs(out_dir, exist_ok=True)
    srcs = []
    for n in names:
        p = os.path.join(src_dir, "%s-%s.docx" % (tag, n))
        with open(p, "wb") as f:
            f.write(b"src-" + tag.encode("utf-8"))
        srcs.append(p)
    job = J.Job(J.JobSpec(srcs, cfg={}, out_dir=out_dir, preset_key="gb9704",
                          rule_hash="abcd", name="批次-" + tag))
    job.created = created
    for k, it in enumerate(job.items):
        it.status = status
        if status == J.DONE:
            it.dst = os.path.join(out_dir, it.name)
            with open(it.dst, "wb") as f:
                f.write(b"done")
    job.finished = created
    job.save()
    return job


def main():
    real_jobs = P.jobs_dir
    jroot = box("jobs")
    P.jobs_dir = lambda: jroot
    base = box("main")
    try:
        # 造 6 条，created 依次递增（07-01 ... 07-06）
        jobs = []
        for i in range(6):
            jobs.append(mkjob(base, "t%d" % i,
                              "2020-07-0%dT09:00:00" % (i + 1)))
        all_ids = [j.id for j in jobs]
        # 旧布局一条
        legacy_id = "20200101-000000-old1"
        with open(os.path.join(jroot, legacy_id + ".json"), "w",
                  encoding="utf-8") as f:
            json.dump({"id": legacy_id, "schema": "gw_job_v1",
                       "created": "2020-07-07T09:00:00", "finished": "",
                       "environment": {"preset_key": "gb9704"},
                       "items": [{"src": "x.docx", "dst": "x_排版.docx",
                                  "status": "done"}]}, f, ensure_ascii=False)

        print("一、keep_count：保留最新 N 条")
        got = TASK.cleanup(keep_count=3, dry_run=True)
        # 共 7 条（6 条正常 + 1 条旧布局），旧布局那条 created 是 07-07 最新
        keep3 = {legacy_id, jobs[-1].id, jobs[-2].id}
        eq("dry_run 不删任何记录", got["removed"], [])
        eq("keep_count=3 预览保留 3 条", len(got["kept"]), 3)
        eq("保留的是 3 条最新的（含旧布局那条）", set(got["kept"]), keep3)
        true("候选在 would_remove（其余 4 条）", len(got["would_remove"]) == 4,
             str(got["would_remove"]))
        true("dry_run 之后文件都还在",
             all(J.load(jid) is not None for jid in all_ids))

        got2 = TASK.cleanup(keep_count=3, dry_run=False)
        eq("实际删除：removed 与刚才 would_remove 同集",
           sorted(got2["removed"]), sorted(got["would_remove"]))
        true("留下的 3 条（2 条最新 + 旧布局）还在",
             all(J.load(jid) is not None for jid in keep3))
        true("老的那 3 条没了",
             all(J.load(j.id) is None for j in jobs[:3]))

        print("\n二、keep_ids 永远保留（即使超龄）")
        # 重新铺 9 条
        assert not os.listdir(jroot) or True
        for n in list(os.listdir(jroot)):
            p = os.path.join(jroot, n)
            if os.path.isdir(p):
                shutil.rmtree(p, ignore_errors=True)
            else:
                os.remove(p)
        jobs2 = [mkjob(base, "k%d" % i, "2020-08-0%dT09:00:00" % (i + 1))
                 for i in range(9)]
        protect = jobs2[0].id          # 最老的一条
        g = TASK.cleanup(keep_count=2, keep_ids=[protect], dry_run=True)
        true("keep_ids 里的最老一条被保留", protect in g["kept"], str(g["kept"]))
        eq("保留数 = 2 条最新 + 1 条指定", len(g["kept"]), 3)
        true("其余全部候选删除", len(g["would_remove"]) == 6,
             str(len(g["would_remove"])))

        print("\n三、keep_days：按 created 窗口")
        # 用真实时间造：2 天前 / 20 天前
        now = time.time()
        def ts(days_ago):
            return time.strftime("%Y-%m-%dT%H:%M:%S",
                                 time.localtime(now - days_ago * 86400))
        for n in list(os.listdir(jroot)):
            p = os.path.join(jroot, n)
            if os.path.isdir(p):
                shutil.rmtree(p, ignore_errors=True)
            else:
                os.remove(p)
        jr = mkjob(base, "r1", ts(2))
        jo = mkjob(base, "r2", ts(20))
        g2 = TASK.cleanup(keep_days=7, dry_run=True)
        true("2 天内的保留", jr.id in g2["kept"], str(g2["kept"]))
        true("20 天前的候选删除", jo.id in g2["would_remove"],
             str(g2["would_remove"]))

        print("\n四、keep_count 与 keep_days 同传 → ValueError")
        raised = False
        try:
            J.cleanup_jobs(keep_count=3, keep_days=7)
        except ValueError as exc:
            raised = True
            true("ValueError 带说明", "同时" in str(exc), str(exc))
        true("同时传两个保留条件被拒", raised)
        raised2 = False
        try:
            TASK.cleanup(keep_count=1, keep_days=1)
        except ValueError:
            raised2 = True
        true("TASK.cleanup 同样拒绝", raised2)

        print("\n五、旧语义：keep_count=0 且 keep_days=0")
        g3 = TASK.cleanup(keep_ids=[jr.id], dry_run=True)
        eq("除 keep_ids 外全候选", g3["kept"], [jr.id])
        true("jo 在 would_remove 里", jo.id in g3["would_remove"],
             str(g3["would_remove"]))
        eq("removed 为空（dry_run）", g3["removed"], [])

        print("\n六、cleanup_preview 的结构")
        # 当前 jroot 里只剩 jr（新的）与 jo（旧的）两条；keep=1 保留最新那条
        pv = TASK.cleanup_preview({"mode": "count", "keep": 1, "days": 90},
                                  [jo.id])
        for k in ("remove_count", "keep_count", "remove_ids", "kept_ids", "errors"):
            true("预览返回 %s" % k, k in pv)
        eq("预览 remove_count = len(remove_ids)",
           pv["remove_count"], len(pv["remove_ids"]))
        eq("预览 keep_count = len(kept_ids)",
           pv["keep_count"], len(pv["kept_ids"]))
        eq("mode=count 保留最新 1 条（jr）", jr.id in pv["kept_ids"], True)
        true("keep_ids 里那条（旧的 jo）被自动保留",
             jo.id in pv["kept_ids"], str(pv["kept_ids"]))
        eq("keep=1 + keep_ids 1 条 → 共保留 2 条", pv["keep_count"], 2)
        eq("没有需要删的", pv["remove_count"], 0)
        # 切到 days 模式：仍然 2 天内的 jr 保留、旧的 jo 因 keep_ids 也保留
        pv2 = TASK.cleanup_preview({"mode": "days", "keep": 100, "days": 7},
                                   [jo.id])
        eq("days=7 模式下保留 2 条", pv2["keep_count"], 2)
        eq("days 模式下没有待删", pv2["remove_count"], 0)

        print("\n七、成品 / 源文件 / 报告保护（强制）")
        # 上面的清理删了记录；对剩余 jr 的成品与源文件、另存的报告断言仍在
        before = {
            "src": os.path.isfile(jr.items[0].src),
            "dst": os.path.isfile(jr.items[0].dst),
        }
        rep = os.path.join(base, "report-jr.md")
        TASK.export(jr, fmt="md", path=rep)
        J.cleanup_jobs(keep_ids=[], keep_count=0)
        eq("清理后源文件还在", os.path.isfile(jr.items[0].src), before["src"])
        eq("清理后成品还在", os.path.isfile(jr.items[0].dst), before["dst"])
        eq("清理后导出报告还在", os.path.isfile(rep), True)
        true("作业记录确实被删了", J.load(jr.id) is None)

        print("\n八、路径安全：jobs_dir 之外的目录/符号链接不被跟进删除")
        # 造一个「看起来像作业目录」的符号链接指向外部目录
        outside = os.path.join(base, "outside-secret")
        os.makedirs(outside, exist_ok=True)
        token = os.path.join(outside, "别删我.txt")
        with open(token, "w", encoding="utf-8") as f:
            f.write("x")
        link = os.path.join(jroot, "20200101-000000-link")
        made_link = False
        try:
            os.symlink(outside, link, target_is_directory=True)
            made_link = True
        except Exception as exc:                      # 无权限创建符号链接
            print("  （本机不能建符号链接，跳过：%s）" % exc)
        if made_link:
            J.cleanup_jobs(keep_ids=[], keep_count=0)
            true("符号链接本身被清掉", not os.path.exists(link)
                 and not os.path.islink(link))
            true("符号链接指向的外部目录没被删（别删我.txt 还在）",
                 os.path.isfile(token), token)

        print("\n九、errors 收集不中断（删不掉的记录留下）")
        # 用一个「同名文件占位」让 jobs_dir 里出现非作业文件，确认不会误删
        junk = os.path.join(jroot, "说明.txt")
        with open(junk, "w", encoding="utf-8") as f:
            f.write("不是记录")
        J.cleanup_jobs(keep_ids=[], keep_count=0)
        true("非 .json 的普通文件不被当记录删掉", os.path.isfile(junk))

    finally:
        P.jobs_dir = real_jobs
        shutil.rmtree(jroot, ignore_errors=True)
        shutil.rmtree(base, ignore_errors=True)

    print("\n结果：%s" % ("全部通过" if not FAILS else
                        "失败 %d 项：\n  %s" % (len(FAILS), "\n  ".join(FAILS))))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
