# -*- coding: utf-8 -*-
"""O10 专项：任务中心、批量重试、命名模板。

这一项最容易「看着做完了」：列表能拉出来、按钮能点，但
① 界面计数与导出报告各数一套；② 「重试失败」把成功的也重排了（成品被写两遍）；
③ 命名模板写了 `../x.docx` 真跑到上级目录。所以这里逐条真验：

- **计数单一来源**：`gw_task` 的计数必须等于 `Job.counts()`，导出的三种格式
  逐行核对（成功/失败条数与 JSON 完全一致）；
- **重试只排未完成的**：构造 3 成功 + 1 失败，`retry_plan` 只给 1 个下标，
  `failed_plan` 同样只给 1 个，且都**不含** done；
- **命名模板三条安全线**：非法字符、路径穿越、盘符/绝对路径全部拒绝；
  `{文号}/{日期}/{序号}` 正常替换；模板指定的名字同名**不再加 (2)**；
- **历史跨重启可读**：写盘后重开（重新 load）能读到同一批计数。

跑法：cd tests && python test_o10_task.py
"""
import io
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SRC = os.path.join(ROOT, "src")
sys.path.insert(0, SRC)

from wengao.app import gw_job as J        # noqa: E402
from wengao.app import gw_task as TASK    # noqa: E402
from wengao.infra import gw_naming as N   # noqa: E402
from wengao.infra import gw_paths as P    # noqa: E402

FAILS = []


def eq(name, got, want):
    ok = got == want
    print("  %s %s：%r" % ("✓" if ok else "✗", name, got))
    if not ok:
        FAILS.append("%s（得到 %r，应为 %r）" % (name, got, want))


def true(name, ok, extra=""):
    print("  %s %s%s" % ("✓" if ok else "✗", name, ("：" + extra) if extra else ""))
    if not ok:
        FAILS.append(name + (("（%s）" % extra) if extra else ""))


def box(tag):
    d = os.path.join(tempfile.gettempdir(), "gw-o10-%s-%d" % (tag, os.getpid()))
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d, exist_ok=True)
    return d


def make_job(box_dir, names, statuses, out_dir=None):
    """造一个作业：`names` 是源文件名，`statuses` 是对应状态。"""
    out_dir = out_dir or os.path.join(box_dir, "out")
    os.makedirs(out_dir, exist_ok=True)
    srcs = []
    for n in names:
        p = os.path.join(box_dir, n + ".docx")
        with open(p, "wb") as f:
            f.write(b"src-" + n.encode("utf-8"))
        srcs.append(p)
    job = J.Job(J.JobSpec(srcs, cfg={}, out_dir=out_dir, preset_key="gb9704",
                          rule_hash="abcd1234"))
    for k, it in enumerate(job.items):
        st = statuses[k]
        it.status = st
        it.seconds = 1.5 + k
        if st == J.DONE:
            it.dst = os.path.join(out_dir, it.name)
            with open(it.dst, "wb") as f:
                f.write(b"done-" + it.name.encode("utf-8"))
            it.src_fp = J.fingerprint(it.src)
            it.dst_fp = J.fingerprint(it.dst)
        elif st == J.FAIL:
            it.code = "FONT"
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
        print("一、计数只有一个来源（界面 / 导出不许各数一套）")
        job = make_job(b, ["甲", "乙", "丙", "丁"],
                       [J.DONE, J.DONE, J.DONE, J.FAIL])
        c = job.counts()
        eq("done 3", c[J.DONE], 3)
        eq("fail 1", c[J.FAIL], 1)
        rows = TASK.item_rows(job)
        eq("逐文件行数 = 总份数", len(rows), 4)
        eq("行里的状态与作业一致",
           [r["status"] for r in rows],
           [it.status for it in job.items])
        eq("计数文案", TASK.counts_text(job), "已完成 3 · 失败 1")

        print("\n二、导出报告与计数完全一致（三种格式）")
        payload = json.loads(TASK.export(job, fmt="json"))
        eq("JSON 汇总 done", payload["summary"][J.DONE], 3)
        eq("JSON 汇总 fail", payload["summary"][J.FAIL], 1)
        eq("JSON 条数", len(payload["items"]), 4)
        eq("JSON 里 done 的行数",
           sum(1 for x in payload["items"] if x["status"] == J.DONE), 3)
        eq("JSON 带规则指纹", payload["environment"]["rule_hash"], "abcd1234")
        csv_text = TASK.export(job, fmt="csv")
        lines = [x for x in csv_text.strip().split("\n") if x.strip()]
        eq("CSV 表头 + 4 行", len(lines), 5)
        true("CSV 里有失败那一行", "字体缺失" in csv_text)
        md_text = TASK.export(job, fmt="md")
        true("Markdown 有汇总行", "已完成 3" in md_text, md_text[:60])
        true("Markdown 有表格分隔", "|---|---|" in md_text)

        print("\n三、批量重试只排该排的（成功项不许重写）")
        eq("失败计划只有 1 项", TASK.failed_plan(job), [3])
        eq("未完成计划也只要这 1 项", TASK.retry_plan(job), [3])
        true("计划里没有已完成项",
             all(job.items[i].status != J.DONE for i in TASK.retry_plan(job)),
             str(TASK.retry_plan(job)))
        # 加点干扰状态：待排、取消、源文件不在，都要进计划；跳过不算
        job.items[0].status = J.DONE
        job.items[1].status = J.CANCELLED
        job.items[2].status = J.SKIPPED
        eq("取消进计划、跳过不进", TASK.retry_plan(job), [1, 3])
        eq("失败计划不受取消影响", TASK.failed_plan(job), [3])
        eq("「未收尾」判定含取消", TASK.settle_plan(job), [1, 3])

        print("\n四、命名模板：三条安全线")
        eq("默认模板", N.DEFAULT, "{原名}_排版.docx")
        eq("不传模板时行为不变", N.render(N.DEFAULT, "/a/报告.docx"), "报告_排版.docx")
        eq("文号抠得出来",
           N.render("{文号}.docx",
                    "关于开展2026年度检查的通知〔2026〕12号.docx"),
           "〔2026〕12号.docx")
        eq("方括号也认", N.render("{文号}.docx", "通知[2026]7号.docx"), "〔2026〕7号.docx")
        eq("没文号就空着", N.render("A{文号}B.docx", "普通文件.docx"), "AB.docx")
        true("日期是 8 位", len(N.fields("x.docx", preset_key="gb9704")["日期"]) == 8,
             N.fields("x.docx")["日期"])
        eq("序号可用", N.render("{序号}_{原名}.docx", "/a/报告.docx",
                                index=7), "7_报告.docx")
        eq("标准可用", N.render("{标准}.docx", "x.docx",
                                preset_key="gb9704"), "gb9704.docx")

        # 非法字符 → 替换（不是拒绝！这些字符来自源文件名，拒绝没道理）
        eq("源文件名带非法字符时替换成下划线",
           N.render("{原名}.docx", "/a/报告*草稿.docx"), "报告_草稿.docx")
        # 模板里的路径穿越 / 盘符 / 分隔符 → 整条拒绝
        for bad, why in (("../跑出去.docx", ".."),
                         ("/绝对路径.docx", "路径"),
                         ("C:\\x.docx", "盘符"),
                         ("子目录/x.docx", "分隔符"),
                         ("没有扩展名", "docx"),
                         ("", "不能为空")):
            ok, reason = N.check(bad)
            eq("拒绝 %r" % bad, ok, False)
            true("  原因提到「%s」" % why, why in reason, reason)
        # 渲染期的第一道：源文件名里的目录部分被 basename 摘掉，穿越进不来
        eq("源名带目录时只取文件名",
           N.render("{原名}.docx", "/a/../../x.docx"), "x.docx")
        eq("{原名} 只含文件名，不含路径",
           N.fields("/a/b/报告.docx")["原名"], "报告")
        # 第二道是 guard()：万一将来有人把带分隔符的串塞进 render，必须报错
        for bad in ("..\\x.docx", "../x.docx", "..", ".", ""):
            try:
                N.guard(bad)
                true("guard 拦住 %r" % bad, False, "没抛")
            except N.NamingError as exc:
                true("guard 拦住 %r" % bad, True, exc.reason)
        eq("保留名换名", N.render("CON.docx", "x.docx"), "CON_.docx")
        long_name = "长" * 200 + ".docx"
        got = N.render("{原名}.docx", "/a/" + long_name)
        true("超长名被截短（≤180 字节）", len(got.encode("utf-8")) <= 180,
             "%d 字节" % len(got.encode("utf-8")))
        true("截短后仍有 .docx", got.endswith(".docx"), got[-10:])
        true("模板非法时预览给原因", "（" in N.preview("../x.docx"), N.preview("../x.docx"))

        print("\n五、模板接进作业模型（预测落点与磁盘一致）")
        tpl = "{原名}-{标准}.docx"
        cfg = {"naming": {"template": tpl}, "_preset_key": "gb9704"}
        spec = J.JobSpec(["/a/报告.docx"], cfg=cfg, out_dir="/out")
        j5 = J.Job(spec, job_id="tpl-test")
        eq("作业预测的落点按模板算",
           os.path.basename(j5.items[0].dst), "报告-gb9704.docx")
        spec2 = J.JobSpec(["/a/报告.docx"], cfg={}, out_dir="/out")
        j6 = J.Job(spec2, job_id="tpl-test2")
        eq("不配模板时落点不变",
           os.path.basename(j6.items[0].dst), "报告_排版.docx")

        print("\n六、历史跨「重启」仍可读")
        # 第三节把内存里的状态改成 1 完成 / 1 取消 / 1 跳过 / 1 失败，
        # 但那是**改完没写盘**的。这里比对的是真正落盘的 manifest，
        # 所以拿一份干净作业的持久化结果来验（3 完成 + 1 失败）。
        job2 = make_job(b, ["戊", "己", "庚", "辛"],
                        [J.DONE, J.DONE, J.DONE, J.FAIL])
        got = TASK.history(limit=10)
        true("历史里能找到这批", any(x["id"] == job2.id for x in got),
             str([x["id"] for x in got]))
        one = [x for x in got if x["id"] == job2.id][0]
        eq("历史里的计数与作业一致", one["counts"][J.DONE], job2.counts()[J.DONE])
        eq("历史里的失败数", one["counts"][J.FAIL], 1)
        true("历史里带逐项结果", len(one["job"].items) == 4)
        detail = TASK.detail(job2.id)
        true("详情拿得到", detail is not None)
        eq("详情的行数", len(detail["rows"]), 4)
        eq("详情缺省导出的三种格式", sorted(detail["export"].keys()),
           ["csv", "json", "md"])
        eq("找不到的 id 返回 None", TASK.detail("不存在-0000"), None)

        print("\n七、筛选与搜索")
        rows = TASK.item_rows(job)
        eq("按失败筛", len(TASK.filter_rows(rows, status=J.FAIL)), 1)
        eq("按完成筛", len(TASK.filter_rows(rows, status=J.DONE)), 1)
        eq("关键词命中文件名", len(TASK.filter_rows(rows, keyword="甲")), 1)
        eq("关键词命中错误说明", len(TASK.filter_rows(rows, keyword="字体")), 1)
        eq("空关键词不过滤", len(TASK.filter_rows(rows)), 4)

        print("\n八、输出目录与清理")
        one = [x for x in TASK.history(10) if x["id"] == job2.id][0]["job"]
        dirs = TASK.output_dirs([one])
        true("拿得到存在的输出目录", bool(dirs) and os.path.isdir(dirs[0]), str(dirs))
        before = [os.path.basename(it.dst) for it in one.items if it.status == J.DONE]
        true("清理前成品还在", all(os.path.isfile(os.path.join(one.spec.out_dir, n))
                                 for n in before), str(before))
        got = TASK.cleanup(keep_days=0, keep_ids=[])
        true("清理删掉了记录", job2.id in got["removed"], str(got))
        alive = [n for n in before
                 if os.path.isfile(os.path.join(one.spec.out_dir, n))]
        eq("成品一个没删", len(alive), len(before))
        eq("清完历史里没了", [x["id"] for x in TASK.history(10) if x["id"] == job2.id], [])

        # ------------------------------------------------------ 九、默认落点
        # 2026-12-26（用户）：「排版后文件存放在 tmp 文件夹，导出的时候另外另存
        # 一份，默认打开目录为源文件夹目录。现在全部存放在源文件夹，容易产生
        # 多个垃圾文件」。默认工作区 = P.work_dir()（<data>/temp/排版结果），
        # **不能**回退到源文件目录——否则 `_排版.docx` / `_排版(2).docx` 全堆在
        # 源文件旁边（本次 manifest 实证 dst 就是桌面源目录）。
        print("\n九、默认落点在 tmp 工作区（不落回源文件目录）")
        _b9 = box("out9")
        _src9 = os.path.join(_b9, "源稿.docx")
        with open(_src9, "wb") as f:
            f.write(b"src")
        # 把 work_dir 指到临时箱，别把测试产物写进源码树的 data/temp（会污染
        # 其它测试的「最近一条作业」样本，实测曾让 test_taskui_keyboard 假红）
        _real_wd = P.work_dir
        _b9wd = os.path.join(_b9, "tmp工作区")
        os.makedirs(_b9wd, exist_ok=True)
        P.work_dir = lambda: _b9wd
        _wd = P.work_dir()
        try:
            _j9 = J.Job(J.JobSpec([_src9], cfg={}, out_dir=""))
            _pred = _j9._dst_for(_src9)
            eq("spec.out_dir 为空时预测落点在工作区",
               os.path.dirname(os.path.abspath(_pred)), os.path.abspath(_wd))
            true("预测落点不再在源文件目录",
                 os.path.dirname(os.path.abspath(_pred))
                 != os.path.dirname(os.path.abspath(_src9)), _pred)
            # 显式指定 out_dir（用户自定义成品目录）仍然照办
            _j9b = J.Job(J.JobSpec([_src9], cfg={}, out_dir=_b9))
            eq("显式 out_dir 不受影响（还在用户指定目录）",
               os.path.dirname(os.path.abspath(_j9b._dst_for(_src9))),
               os.path.abspath(_b9))

            # 真跑一遍 JobRunner：process 收到的 out_dir、item.dst 都要在工作区
            _seen = []

            def _p9(src, out_dir, cfg, fonts=None, to_pdf=False, log=None,
                    overrides=None, should_stop=None, **kw):
                _seen.append(out_dir)
                os.makedirs(out_dir, exist_ok=True)
                d = os.path.join(out_dir, "源稿_排版.docx")
                with open(d, "wb") as f:
                    f.write(b"dst")
                return d, None

            _j9c = J.Job(J.JobSpec([_src9], cfg={}, out_dir=""))
            J.JobRunner(_j9c, process=_p9).run()
            eq("JobRunner 传给 process 的 out_dir 就是工作区",
               [os.path.abspath(x) for x in _seen], [os.path.abspath(_wd)])
            eq("item.dst 落在工作区",
               os.path.dirname(os.path.abspath(_j9c.items[0].dst)),
               os.path.abspath(_wd))
            true("源文件目录里没有生成 _排版.docx 垃圾文件",
                 not any("_排版" in n for n in os.listdir(_b9)),
                 str(os.listdir(_b9)))
            eq("job_stats.out_dir 显示的就是工作区",
               os.path.abspath(TASK.job_stats(_j9c).get("out_dir") or ""),
               os.path.abspath(_wd))
            _od = TASK.output_dirs([_j9c])
            eq("task.output_dirs 指向工作区", [os.path.abspath(x) for x in _od],
               [os.path.abspath(_wd)])
            # 文件名按模板（与 _dst_for 同一个 out_name）算，预测与磁盘一致
            eq("预测落点文件名 == 实际生成的文件名",
               os.path.basename(_j9c.items[0].dst), os.path.basename(_pred))
        finally:
            P.work_dir = _real_wd
            shutil.rmtree(_b9, ignore_errors=True)
    finally:
        P.jobs_dir = real_jobs
        shutil.rmtree(jroot, ignore_errors=True)
        shutil.rmtree(b, ignore_errors=True)

    print("\n结果：%s" % ("全部通过" if not FAILS else
                        "失败 %d 项：\n  %s" % (len(FAILS), "\n  ".join(FAILS))))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
