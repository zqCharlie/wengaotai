# -*- coding: utf-8 -*-
"""U05（Batch10 10G）：任务中心的搜索 —— `TASK.search_jobs` 纯服务层。

报告 U05.2② / U05.5「搜索」：
- 匹配 `job.id` / `name` / item 的 `name` / `src` / `dst` / `error` / `kind`；
- 大小写不敏感、忽略首尾空格；只读 manifest 字段，**不读 docx 正文**；
- 与状态筛选取交集（批次里至少有一项该状态才算命中）；
- 命中批次返回 `match_count` / `matched_indexes`；无命中返回空表；
- 搜索结果与 `history` 同构（带 `stats`），UI 只渲染、不自己遍历磁盘；
- 500 条记录下响应不卡（这里用 120 条做粗测：< 2 秒）。

跑法：py -3.12 tests\\test_task_search.py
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
    d = os.path.join(tempfile.gettempdir(), "gw-u05s-%s-%d" % (tag, os.getpid()))
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d, exist_ok=True)
    return d


def mkjob(box_dir, names, statuses=None, kinds=None, name="", preset="gb9704"):
    statuses = statuses or [J.DONE] * len(names)
    kinds = kinds or [""] * len(names)
    srcs = []
    for n in names:
        p = os.path.join(box_dir, n + ".docx")
        with open(p, "wb") as f:
            f.write(b"src")
        srcs.append(p)
    out = os.path.join(box_dir, "out")
    os.makedirs(out, exist_ok=True)
    job = J.Job(J.JobSpec(srcs, cfg={}, out_dir=out, preset_key=preset,
                          rule_hash="abcd", name=name))
    for k, it in enumerate(job.items):
        it.status = statuses[k]
        it.kind = kinds[k]
        if statuses[k] == J.DONE:
            it.dst = os.path.join(out, it.name)
        elif statuses[k] == J.FAIL:
            it.error = "字体缺失：方正小标宋简体"
    job.finished = job.created
    job.save()
    return job


def main():
    real_jobs = P.jobs_dir
    jroot = box("jobs")
    P.jobs_dir = lambda: jroot
    b = box("main")
    try:
        ja = mkjob(b, ["年度报告-甲",
                       "通知-乙"], [J.DONE, J.FAIL],
                   ["报告", "通知"], name="年度汇总批次")
        jb2 = mkjob(b, ["请示-丙"], [J.DONE], ["请示"], name="单独一份")

        print("一、关键词命中：文件名 / 批次名 / id / 状态")
        hit = TASK.search_jobs("报告")
        ids = [x["id"] for x in hit]
        true("中文文件名命中", ja.id in ids, str(ids))
        true("不相关批次不命中", jb2.id not in ids, str(ids))
        eq("命中数 = 1 个文件", hit[0]["match_count"], 1)
        eq("命中下标正确", hit[0]["matched_indexes"], [0])

        hit_batch = TASK.search_jobs("年度汇总")
        true("批次名命中 → 该批全部文件算命中",
             any(x["id"] == ja.id and x["match_count"] == 2 for x in hit_batch),
             str([(x["id"], x["match_count"]) for x in hit_batch]))

        hit_id = TASK.search_jobs(ja.id[:12])
        true("id 片段命中", any(x["id"] == ja.id for x in hit_id))

        print("\n二、大小写不敏感 / 首尾空格 / 空关键词")
        jc = mkjob(b, ["Annual Report.DOCX"], [J.DONE], ["报告"], name="MixedCase")
        # 之前那批 ja 的 src 尾巴也有 .docx，所以这里只比「混合大小写那批」有没有命中
        eq("小写 docx 命中了大写 .DOCX 的那批",
           any(x["id"] == jc.id for x in TASK.search_jobs("docx")), True)
        eq("带空格的词也命中", len(TASK.search_jobs("  report  ")), 1)
        eq("空关键词 → 全部批次", len(TASK.search_jobs("")), 3)
        eq("空白关键词 → 全部批次", len(TASK.search_jobs("   ")), 3)

        print("\n三、错误说明与文种也参与匹配")
        hit_err = TASK.search_jobs("字体缺失")
        true("错误说明命中失败那一项",
             any(x["id"] == ja.id and x["matched_indexes"] == [1] for x in hit_err),
             str([(x["id"], x["matched_indexes"]) for x in hit_err]))
        hit_kind = TASK.search_jobs("请示")
        true("文种名命中", any(x["id"] == jb2.id for x in hit_kind))

        print("\n四、与状态筛选取交集")
        both = TASK.search_jobs("报告", status=J.FAIL)
        # 字符串「报告」同时出现在 ja 的批次名「年度汇总批次」? 不——它出现在
        # item 0 的**文种**「报告」里；而 item 0 的状态是 DONE 不是 FAIL，
        # 逐项取交集之后匹配的是 item 1（FAIL，错误里没「报告」）——
        # 注意：item 1 的 src 是「通知-乙.docx」，不含「报告」。所以此处应为空。
        eq("关键词「报告」+ 状态失败 → 逐项取交集为空",
           [x["id"] for x in both], [])
        both2 = TASK.search_jobs("通知", status=J.FAIL)
        eq("关键词「通知」+ 状态失败 → ja", [x["id"] for x in both2], [ja.id])
        # 批次名命中 + 状态筛选 → 该状态下全部文件
        hit_bn = TASK.search_jobs("年度汇总", status=J.FAIL)
        true("批次名 + 状态失败 → 只算 FAIL 那一项",
             any(x["id"] == ja.id and x["matched_indexes"] == [1]
                 for x in hit_bn), str([(x["id"], x["matched_indexes"]) for x in hit_bn]))
        eq("仅按状态筛失败 → ja", len(TASK.search_jobs("", status=J.FAIL)), 1)
        eq("状态筛选无命中 → 空", TASK.search_jobs("", status=J.MISSING), [])

        print("\n五、无命中与结果结构")
        eq("无命中 → 空列表", TASK.search_jobs("肯定搜不到的词xyz"), [])
        one = TASK.search_jobs("报告")[0]
        for k in ("id", "name", "stats", "match_count", "matched_indexes",
                  "counts", "summary"):
            true("结果行带 %s" % k, k in one)
        eq("搜索结果里的 stats 与 job_stats 同源",
           one["stats"]["success_text"], TASK.job_stats(one["job"])["success_text"])

        print("\n六、search_jobs 不读正文（只读 manifest 字段）")
        # 把一个真实 docx 正文里塞进关键词，文件名字段里没有 → 不该命中
        import docx as _d
        dpath = os.path.join(b, "正文关键词.docx")
        doc = _d.Document()
        doc.add_paragraph("这个关键词只出现在正文里：独角兽关键词XYZ")
        doc.save(dpath)
        jd = J.Job(J.JobSpec([dpath], cfg={}, out_dir=os.path.join(b, "out2")))
        jd.items[0].status = J.DONE
        jd.finished = jd.created
        jd.save()
        eq("正文里的词搜不到（不读正文）",
           [x["id"] for x in TASK.search_jobs("独角兽关键词XYZ")], [])

        print("\n七、规模粗测：120 条批次下搜索不生硬卡死")
        many = box("many")
        for i in range(120):
            p = os.path.join(many, "批量稿%03d.docx" % i)
            with open(p, "wb") as f:
                f.write(b"s")
            jm = J.Job(J.JobSpec([p], cfg={}, out_dir=os.path.join(many, "out")))
            jm.items[0].status = J.DONE
            jm.finished = jm.created
            jm.save()
        t0 = time.time()
        got = TASK.search_jobs("批量稿05")
        dt = time.time() - t0
        true("120 条里搜到 10 条（050–059）", len(got) == 10, len(got))
        true("耗时 < 2 秒（实测 %.3fs）" % dt, dt < 2.0)

    finally:
        P.jobs_dir = real_jobs
        shutil.rmtree(jroot, ignore_errors=True)
        shutil.rmtree(b, ignore_errors=True)

    print("\n结果：%s" % ("全部通过" if not FAILS else
                        "失败 %d 项：\n  %s" % (len(FAILS), "\n  ".join(FAILS))))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
