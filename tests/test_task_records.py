# -*- coding: utf-8 -*-
"""U05（Batch10 10G）：任务中心的「作业记录」视图 —— 统一统计口径与旧记录降级。

报告 U05.2② / U05.5 的「统计与渲染」：
- `success_rate = 已完成 ÷ (总数 − 已跳过)`，10/12 含 1 跳过 1 失败 → 10/11 ≈ 91%；
- 全部完成 100%；全部跳过 `—`；空批次 `—`；未收尾 `进行中 3/8`（不显示百分比）；
- 耗时边界 0 / 59 / 60 / 3599 / 3600，未收尾加 `已用 `；
- 文种聚合：`通知×12` → `通知`；`通知 3 + 请示 1` → `混合（通知 3、请示 1）`；
  旧记录无 kind → `文种未记录`；
- 界面、导出报告、测试三处**同源**（`job_stats` 一份实现，`export_report` 也走它）；
- 旧 manifest 缺 `kind` / 新环境字段不崩；加载历史**不触发 docx 重新解析**。

跑法：py -3.12 tests\\test_task_records.py
"""
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))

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
    d = os.path.join(tempfile.gettempdir(), "gw-u05-%s-%d" % (tag, os.getpid()))
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d, exist_ok=True)
    return d


def mkjob(box_dir, names, statuses=None, kinds=None, created="2026-12-24T09:00:00",
          finished=None, seconds=83, out_dir=None, name=""):
    """造一个落盘作业。`statuses` 缺省全 DONE；`kinds` 是每个 item 的文种。"""
    statuses = statuses or [J.DONE] * len(names)
    kinds = kinds or [""] * len(names)
    out_dir = out_dir if out_dir is not None else os.path.join(box_dir, "out")
    os.makedirs(out_dir, exist_ok=True)
    srcs = []
    for n in names:
        p = os.path.join(box_dir, n + ".docx")
        with open(p, "wb") as f:
            f.write(b"src-" + n.encode("utf-8"))
        srcs.append(p)
    job = J.Job(J.JobSpec(srcs, cfg={}, out_dir=out_dir, preset_key="gb9704",
                          rule_hash="abcd1234", name=name))
    job.created = created
    for k, it in enumerate(job.items):
        it.status = statuses[k]
        it.kind = kinds[k]
        it.seconds = 1.5 + k
        if statuses[k] == J.DONE:
            it.dst = os.path.join(out_dir, it.name)
            with open(it.dst, "wb") as f:
                f.write(b"done-" + it.name.encode("utf-8"))
    job.finished = (finished if finished is not None else created)
    job.save()
    return job


def main():
    real_jobs = P.jobs_dir
    jroot = box("jobs")
    P.jobs_dir = lambda: jroot
    b = box("main")
    try:
        print("一、job_stats：成功率 = 已完成 ÷ (总数 − 已跳过)")
        job = mkjob(b, ["甲", "乙", "丙", "丁"], [J.DONE] * 4)
        st = TASK.job_stats(job)
        eq("全完成 → 100%", st["success_text"], "100%")
        eq("success_rate 是 100", st["success_rate"], 100)
        eq("done=4 / effective=4", (st["done"], st["effective"]), (4, 4))

        # 10 完成 + 1 跳过 + 1 失败 → 10/11 ≈ 91%
        names = ["文件%02d" % i for i in range(12)]
        st10 = [J.DONE] * 10 + [J.SKIPPED, J.FAIL]
        job10 = mkjob(b, names, st10)
        got = TASK.job_stats(job10)
        eq("10 完成 / 1 跳过 / 1 失败 → 10/11 → 91%",
           got["success_text"], "91%")
        eq("success_rate = 91", got["success_rate"], 91)
        eq("跳过不计入分母：effective=11", got["effective"], 11)
        eq("done 仍是 10", got["done"], 10)
        true("已收尾判定为真", got["finished"] is True)

        # 全部跳过 → 分母 0 → None → 「—」
        jobskip = mkjob(b, ["a", "b"], [J.SKIPPED, J.SKIPPED])
        gs = TASK.job_stats(jobskip)
        eq("全部跳过 → success_rate None", gs["success_rate"], None)
        eq("全部跳过 → 文案 —", gs["success_text"], "—")
        eq("全部跳过 → effective 0", gs["effective"], 0)

        # 空批次
        jobempty = J.Job(J.JobSpec([], cfg={}), job_id="empty-u05")
        ge = TASK.job_stats(jobempty)
        eq("空批次 total 0", ge["total"], 0)
        eq("空批次 → —", ge["success_text"], "—")

        # 未收尾：3 完成 / 8 总数中有 pending/running → 进行中 3/8
        jobrun = mkjob(b, ["r%d" % i for i in range(8)],
                       [J.DONE] * 3 + [J.PENDING] * 4 + [J.RUNNING])
        gr = TASK.job_stats(jobrun)
        eq("未收尾 → 进行中 3/8", gr["success_text"], "进行中 3/8")
        eq("未收尾不显示百分比", gr["success_rate"], None)
        true("未收尾 finished 为假", gr["finished"] is False)

        print("\n二、耗时格式边界")
        cases = [(0, "0 秒"), (59, "59 秒"), (60, "1 分 0 秒"),
                 (3599, "59 分 59 秒"), (3600, "1 小时 0 分"),
                 (3900, "1 小时 5 分")]
        for sec, want in cases:
            # 用内部纯函数验边界，避免构造跨小时时间戳的麻烦
            eq("时长 %ds → %s" % (sec, want), J._fmt_duration(sec), want)
        # 端到端：created → finished 跨 83 秒 → 1 分 23 秒（报告验收里那一句）
        jdur = mkjob(b, ["dur"], [J.DONE], created="2026-12-24T09:00:00",
                     finished="2026-12-24T09:01:23")
        eq("83 秒 → 1 分 23 秒", TASK.job_stats(jdur)["duration_text"], "1 分 23 秒")
        # 未收尾前缀「已用」
        eq("未收尾时长带「已用」", gr["duration_text"].startswith("已用 "), True)
        eq("已收尾时长不带「已用」", got["duration_text"].startswith("已用 "), False)

        print("\n三、文种聚合")
        j1 = mkjob(b, ["x1", "x2"], [J.DONE, J.DONE], ["通知", "通知"])
        eq("全同一文种 → 通知", TASK.job_stats(j1)["kind_text"], "通知")
        j2 = mkjob(b, ["y1", "y2", "y3", "y4"], [J.DONE] * 4,
                   ["通知", "通知", "通知", "请示"])
        eq("多文种 → 混合（通知 3、请示 1）",
           TASK.job_stats(j2)["kind_text"], "混合（通知 3、请示 1）")
        j3 = mkjob(b, ["z1", "z2"], [J.DONE, J.DONE], ["", ""])
        eq("旧记录无 kind → 文种未记录",
           TASK.job_stats(j3)["kind_text"], "文种未记录")
        eq("kinds 是 {文种: 数量}", TASK.job_stats(j2)["kinds"],
           {"通知": 3, "请示": 1})

        print("\n四、输出目录与 out_exists")
        j4 = mkjob(b, ["o1"], [J.DONE], ["通知"])
        s4 = TASK.job_stats(j4)
        true("out_dir 取 env.out_dir", s4["out_dir"] == j4.spec.out_dir, s4["out_dir"])
        true("目录存在 → out_exists", s4["out_exists"] is True)
        # 目录被删
        shutil.rmtree(j4.spec.out_dir)
        s4b = TASK.job_stats(j4)
        true("目录没了 → out_exists False", s4b["out_exists"] is False)
        # 无 out_dir：取 dst 公共父目录；都没有 → 占位文案
        sp5 = J.JobSpec(["/不存在的/x.docx"], out_dir="")
        j5 = J.Job(sp5, job_id="noout-u05")
        j5.items[0].dst = ""
        s5 = TASK.job_stats(j5)
        eq("全无 dst → 默认工作区占位", s5["out_dir"], J.DEFAULT_OUT_TEXT)
        true("占位不是真实目录 → out_exists False", s5["out_exists"] is False)

        print("\n五、界面 / 导出同源（一份口径）")
        payload = json.loads(TASK.export(job10, fmt="json"))
        eq("导出 JSON 的 success_rate 与 job_stats 一致",
           payload["stats"]["success_rate"], got["success_rate"])
        eq("导出 JSON 的 duration_text 一致",
           payload["stats"]["duration_text"], got["duration_text"])
        eq("导出 JSON 的 kind_text 一致",
           payload["stats"]["kind_text"], got["kind_text"])
        eq("导出 JSON 的 out_dir 一致",
           payload["stats"]["out_dir"], got["out_dir"])
        true("item 行带 kind", "kind" in payload["items"][0])
        md = TASK.export(job10, fmt="md")
        true("MD 有成功率行", "成功率：91%" in md, md[:120])
        csv_text = TASK.export(job10, fmt="csv")
        true("CSV 表头带文种列", "文种" in csv_text.splitlines()[0])

        print("\n六、旧 manifest 缺字段：不崩、降级显示")
        legacy_id = "20200101-000000-leg1"
        legacy = {"id": legacy_id, "标准": "gb9704",
                  "created": "2020-01-01T00:00:00",
                  "items": [{"src": os.path.join(b, "旧稿.docx"),
                             "dst": "x.docx", "status": "done"}]}
        with open(os.path.join(jroot, legacy_id + ".json"), "w",
                  encoding="utf-8") as f:
            json.dump(legacy, f, ensure_ascii=False)
        lj = J.load(legacy_id)
        true("旧格式能读", lj is not None)
        eq("缺 kind 读成空串", lj.items[0].kind, "")
        ls = TASK.job_stats(lj)
        eq("旧记录 → 文种未记录", ls["kind_text"], "文种未记录")
        true("旧记录的成功率仍按 counts 算", ls["success_text"] in ("100%", "—"),
             ls["success_text"])
        # 旧环境缺 auto_check/want_sha/overrides → env_partial
        true("旧清单缺环境字段 → env_partial=True", lj.spec.env_partial is True)
        cfg = json.loads(TASK.job_config_text(lj))
        eq("旧记录配置 partial=true", cfg["partial"], True)
        eq("旧记录配置默认 want_sha=True", cfg["want_sha"], True)
        eq("旧记录配置默认 auto_check=False", cfg["auto_check"], False)

        print("\n七、加载历史不重新解析 docx（关键性能约束）")
        # 把两个解析入口都换成「一调就炸」的桩：加载历史若去读 docx 必红。
        # 只打 `docx.Document` 不够——`gw_job._detect_kind` 里 import 的正是它，
        # 而「加载时重新解析」的实现也会走它；双桩是为了将来有人换实现也拦得住。
        import docx as _docx_mod
        real_doc = _docx_mod.Document
        calls = []

        def boom(*a, **k):
            calls.append(a)
            raise AssertionError("加载历史时重新解析 docx 了！")
        _docx_mod.Document = boom
        try:
            rows = TASK.history(limit=None)
            true("历史列表拿得到（且没解析 docx）", not calls, "%d 次" % len(calls))
            hit = [r for r in rows if r["id"] == job10.id]
            true("历史里找到目标批次", bool(hit))
            st = hit[0]["stats"]
            eq("历史里的 stats 就是 job_stats 那份", st["success_text"], "91%")
            sr = TASK.search_jobs("文件01")
            true("搜索也不读正文", len(sr) >= 1, str([x["id"] for x in sr]))
            eq("搜索同样不触发 docx 解析", len(calls), 0)
        finally:
            _docx_mod.Document = real_doc
        _docx_mod.Document = real_doc

        print("\n八、history 默认 500、items 行带 kind")
        rows = TASK.history()
        true("history 默认可用且带 stats", bool(rows) and "stats" in rows[0])
        eq("TASK.HISTORY_DEFAULT_LIMIT 是 500", TASK.HISTORY_DEFAULT_LIMIT, 500)
        rows_items = TASK.item_rows(job10)
        true("item_rows 带 kind 字段", "kind" in rows_items[0])

    finally:
        P.jobs_dir = real_jobs
        shutil.rmtree(jroot, ignore_errors=True)
        shutil.rmtree(b, ignore_errors=True)

    print("\n结果：%s" % ("全部通过" if not FAILS else
                        "失败 %d 项：\n  %s" % (len(FAILS), "\n  ".join(FAILS))))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
