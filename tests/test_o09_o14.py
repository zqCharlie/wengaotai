# -*- coding: utf-8 -*-
"""O09 / O14 专项：作业模型、状态机、指纹续跑。

这几条最容易「测起来全绿、用起来全错」，所以全部用**真实文件 + 真实落盘**：
- 状态枚举与转换由领域层判定，界面不参与；
- manifest.json / events.jsonl 两个文件都在，且内容对得上；
- 续跑核验要能分辨「源改了」「成品被删」「成品被改」三种情况——
  老实现只看 `done && dst 存在`，改稿再继续会被错误跳过。

跑法：cd tests && python test_o09_o14.py
"""
import json
import os
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SRC = os.path.join(ROOT, "src")
sys.path.insert(0, SRC)

from wengao.infra import gw_paths as P      # noqa: E402
from wengao.app import gw_job as J          # noqa: E402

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
    d = os.path.join(P.temp_dir(), "gw-o09test-%s-%s" % (tag, os.getpid()))
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d, exist_ok=True)
    return d


def fake_files(d, names):
    out = []
    for n in names:
        p = os.path.join(d, n)
        with open(p, "w", encoding="utf-8") as f:
            f.write("源稿 %s" % n)
        out.append(p)
    return out


def fake_process(record=None, fail_on=(), slow=False):
    """假的执行函数：写出一个文本产物，记录被调用了几次。"""
    def run(src, out_dir, cfg, fonts=None, to_pdf=False, log=None, overrides=None,
            should_stop=None):
        if record is not None:
            record.append(src)
        if should_stop is not None and callable(should_stop) and should_stop():
            from wengao.doc import gw_engine as E
            raise E.Cancelled("测试取消")
        base = os.path.splitext(os.path.basename(src))[0]
        if base in fail_on:
            raise RuntimeError("故意失败：%s" % base)
        dst = os.path.join(out_dir, base + "_排版.docx")
        with open(dst, "w", encoding="utf-8") as f:
            f.write("产物 %s %s" % (base, time.time()))
        return dst, None
    return run


def main():
    d = box("job")
    real_jobs = P.jobs_dir
    jroot = box("jobs")
    P.jobs_dir = lambda: jroot

    try:
        print("一、模块位置与分层：作业服务在 app 层，不认 Tk")
        eq("模块文件在 app/", os.path.isfile(
            os.path.join(SRC, "wengao", "app", "gw_job.py")), True)
        import io
        src = io.open(os.path.join(SRC, "wengao", "app", "gw_job.py"),
                      encoding="utf-8").read()
        eq("不 import tkinter", "import tkinter" in src or "from tkinter" in src, False)
        eq("不 import main", "import main" in src, False)

        print("\n二、状态枚举只有一套")
        eq("七个状态", sorted(J.ALL_STATES),
           sorted(["pending", "running", "done", "fail", "cancelled", "skipped", "missing"]))
        eq("有结局的三种", sorted(J.SETTLED), ["cancelled", "done", "skipped"])
        eq("该重跑的四种", sorted(J.NEEDS_RUN),
           ["fail", "missing", "pending", "running"])
        for st in J.ALL_STATES:
            true("状态 %s 有中文名" % st, bool(J.STATE_CN.get(st)), J.STATE_CN.get(st))

        print("\n三、JobItem 既能当对象又能当字典（界面不用全改）")
        it = J.JobItem(src="a.docx", dst="a_排版.docx")
        eq("取 src", it["src"], "a.docx")
        eq("get 不存在的键不炸", it.get("nope", "x"), "x")
        eq("包含判断", "status" in it, True)
        eq("name 取 basename", it.name, "a.docx")
        it.update(status=J.DONE)
        eq("update 走字典协议", it.status, J.DONE)
        back = J.JobItem.from_dict(it.to_dict())
        eq("序列化往返", back.to_dict(), it.to_dict())
        eq("中文状态", it.status_cn, "已完成")

        print("\n四、跑一批：真落盘，manifest 与 events 对得上")
        files = fake_files(d, ["a.docx", "b.docx", "c.docx"])
        spec = J.JobSpec(files, cfg={}, out_dir=d, preset_key="gb9704",
                         rule_hash="abcdef123456", app_version="4.1.9")
        job = J.Job(spec)
        job.save()
        eq("job_id 是时间戳+短码", len(job.id), len("20261223-123456-1a2b"))
        true("manifest 落了盘", os.path.isfile(job.manifest_path), job.manifest_path)
        true("目录在 jobs/<id>/", os.path.basename(job.dir) == job.id, job.dir)
        eq("初始全 pending", job.counts()[J.PENDING], 3)

        calls = []
        events = []
        runner = J.JobRunner(job, process=fake_process(calls),
                             on_event=lambda k, p: events.append(k))
        s = runner.run()
        eq("三份都完成", s["done"], 3)
        eq("执行了三次", len(calls), 3)
        eq("作业 finished 有值", bool(job.finished), True)
        eq("阶段是 done", job.stage, "done")
        # 重新读盘，确认不是只在内存里对
        reloaded = J.load(job.id)
        eq("从盘上读回来还是 done", reloaded.counts()[J.DONE], 3)
        eq("environment 保留了规则指纹", reloaded.spec.rule_hash, "abcdef123456")
        eq("manifest 里有 schema", reloaded.to_dict()["schema"], J.SCHEMA)
        ev = reloaded.events()
        kinds = [e.get("kind") for e in ev]
        eq("事件里有 start", kinds.count("start"), 1)
        eq("事件里有 3 次 item_done", kinds.count("item_done"), 3)
        eq("事件里有 finish", kinds.count("finish"), 1)
        true("事件带 job id", all(e.get("job") == job.id for e in ev))
        eq("事件序号递增", [e["seq"] for e in ev], list(range(len(ev))))
        eq("on_event 收到 item_done", events.count("item_done"), 3)
        eq("on_event 收到 finish", events.count("finish"), 1)
        # 每项都记了源与成品的指纹
        it0 = reloaded.items[0]
        true("记了源稿指纹", bool(it0.src_fp.get("sha256")), str(it0.src_fp))
        true("记了成品指纹", bool(it0.dst_fp.get("sha256")), str(it0.dst_fp))

        print("\n五、取消：不是失败，未完成的回 pending")
        job2 = J.Job(J.JobSpec(files, cfg={}, out_dir=d))
        job2.save()
        stop = {"v": False}
        calls2 = []

        def proc2(*a, **kw):
            """干完活之后才要求停：模拟用户在第一份跑完的那一刻点了「停止」。"""
            got = fake_process()(*a, **kw)
            calls2.append(1)
            stop["v"] = True
            return got
        s2 = J.JobRunner(job2, process=proc2, should_stop=lambda: stop["v"]).run()
        eq("标记为取消", s2["cancelled"], 1)
        eq("只跑了 1 份", s2["done"], 1)
        eq("失败数为 0（取消不算失败）", s2["fail"], 0)
        eq("未完成的是 pending", job2.counts()[J.PENDING], 2)
        eq("阶段是 cancelled", job2.stage, "cancelled")
        true("事件里有 stop", "stop" in [e.get("kind") for e in
                                    J.load(job2.id).events()])

        print("\n六、失败：记错误码与说明，不影响其它文件")
        job3 = J.Job(J.JobSpec(files, cfg={}, out_dir=d))
        job3.save()
        s3 = J.JobRunner(job3, process=fake_process(fail_on=("b",))).run()
        eq("2 成 1 败", (s3["done"], s3["fail"]), (2, 1))
        bad = [x for x in job3.items if x.status == J.FAIL][0]
        eq("失败项记了 b", bad.name, "b.docx")
        true("失败原因有内容", "故意失败" in bad.error, bad.error)
        eq("阶段标了有失败", job3.stage, "done_with_failures")

        print("\n七、续跑核验：老实现只看 done+dst，会错误跳过")
        # 先正常跑完
        job4 = J.Job(J.JobSpec(files, cfg={}, out_dir=d))
        job4.save()
        J.JobRunner(job4, process=fake_process()).run()
        plan = dict((i, a) for i, a, _w in J.resume_plan(job4))
        eq("全部可跳过", sorted(plan.values()), ["skip"] * 3)

        # 1) 改源稿 → 必须重跑
        with open(files[0], "w", encoding="utf-8") as f:
            f.write("改过的源稿")
        plan = J.resume_plan(job4)
        eq("源稿改了要重跑", plan[0][1], "run")
        true("原因说清了", "改过" in plan[0][2], plan[0][2])
        eq("其它两项仍可跳过", [plan[1][1], plan[2][1]], ["skip", "skip"])

        # 2) 删成品 → 必须重跑
        os.remove(job4.items[1].dst)
        plan = J.resume_plan(job4)
        eq("成品没了要重跑", plan[1][1], "run")
        true("原因说清了", "成品" in plan[1][2], plan[1][2])

        # 3) 改成品（模拟手工改过或因磁盘坏截断）→ 必须重跑
        with open(job4.items[2].dst, "w", encoding="utf-8") as f:
            f.write("被人改过的成品")
        plan = J.resume_plan(job4)
        eq("成品被改要重跑", plan[2][1], "run")

        # 4) 删源稿 → missing，不自动删记录
        os.remove(files[0])
        plan = J.resume_plan(job4)
        eq("源稿不在标 missing", plan[0][1], "missing")
        eq("missing 单独计数", J.mark_missing(job4), 1)
        eq("记录改成 missing 状态", job4.items[0].status, J.MISSING)

        print("\n八、续跑真的只跑该跑的那几项")
        # 重建干净的三份文件与作业
        files2 = fake_files(d, ["p.docx", "q.docx", "r.docx"])
        job5 = J.Job(J.JobSpec(files2, cfg={}, out_dir=d))
        job5.save()
        calls5 = []
        J.JobRunner(job5, process=fake_process(calls5)).run()
        eq("首轮跑 3 次", len(calls5), 3)
        # 改第二份再续跑
        with open(files2[1], "w", encoding="utf-8") as f:
            f.write("第二份改过")
        calls5b = []
        J.JobRunner(job5, process=fake_process(calls5b)).run(resume=True)
        eq("续跑只重跑第二份", len(calls5b), 1)
        true("重跑的正是第二份", calls5b[0].endswith("q.docx"), str(calls5b))

        print("\n九、only 参数：重试失败项不碰已完成项")
        job6 = J.Job(J.JobSpec(files2, cfg={}, out_dir=d))
        job6.save()
        calls6 = []
        J.JobRunner(job6, process=fake_process(calls6, fail_on=("q",))).run()
        eq("首轮 3 次", len(calls6), 3)
        fail_idx = [i for i, x in enumerate(job6.items) if x.status == J.FAIL]
        eq("恰好一份失败", len(fail_idx), 1)
        calls6b = []
        J.JobRunner(job6, process=fake_process(calls6b)).run(only=fail_idx, resume=False)
        eq("重试只跑失败那份", len(calls6b), 1)
        eq("失败项已转完成", job6.items[fail_idx[0]].status, J.DONE)

        print("\n十、未收尾检测（O14 的启动提示用）")
        job7 = J.Job(J.JobSpec(files2[:2], cfg={}, out_dir=d))
        job7.save()                    # 建完就不管，模拟「中途被杀」
        got = [j.id for j in J.unsettled_jobs()]
        true("找得到未收尾作业", job7.id in got, str(got[:4]))
        true("已收尾的不会被找出来", job5.id not in got, str(got[:4]))
        eq("unsettled 不自动开跑", job7.counts()[J.PENDING], 2)

        print("\n十一、列表与汇总")
        ids = J.list_jobs()
        true("能列出 id", len(ids) >= 5, "%d 个" % len(ids))
        eq("新的在前", ids[0] >= ids[-1], True)
        rec = J.recent_jobs(limit=3)
        true("recent_jobs 最多给 3 个", len(rec) <= 3, str(len(rec)))
        true("summary_line 有人话", "份" in job5.summary_line(), job5.summary_line())

        print("\n十二、报告导出三种格式")
        js = J.export_report(job5, "json")
        parsed = json.loads(js)
        eq("json 可解析", parsed["schema"], J.SCHEMA)
        eq("json 条数", len(parsed["items"]), 3)
        csv = J.export_report(job5, "csv")
        eq("csv 有表头", csv.splitlines()[0].startswith("文件名"), True)
        eq("csv 行数=1+3", len(csv.strip().splitlines()), 4)
        md = J.export_report(job5, "md")
        true("md 有标记标题", md.startswith("# 作业报告"), md[:30])
        out_json = os.path.join(d, "job_report.json")
        J.export_report(job5, "json", out_json)
        true("落盘成功", os.path.isfile(out_json))
        eq("落盘是合法 JSON", json.load(open(out_json, encoding="utf-8"))["id"], job5.id)

        print("\n十三、旧格式兼容（jobs/<id>.json 扁平布局）")
        legacy_id = "20200101-000000-abcd"
        legacy = {"id": legacy_id, "标准": "gb9704", "created": "2020-01-01T00:00:00",
                  "items": [{"src": files2[0], "dst": "x.docx", "status": "done",
                             "error": ""}]}
        with open(os.path.join(jroot, legacy_id + ".json"), "w", encoding="utf-8") as f:
            json.dump(legacy, f, ensure_ascii=False)
        got = J.load(legacy_id)
        true("旧格式能读", got is not None)
        eq("旧格式条数", got.total(), 1)
        eq("旧格式状态", got.items[0].status, J.DONE)
        eq("旧格式的「标准」映射成 preset_key", got.spec.preset_key, "gb9704")
        true("旧格式也在列表里", legacy_id in J.list_jobs())

        print("\n十四、清理记录不碰成品")
        before = os.path.isfile(job5.items[0].dst)
        r = J.cleanup_jobs(keep_ids=[job5.id])
        true("删掉了别的作业", job5.id not in r["removed"], str(r["removed"][:3]))
        true("keep_ids 里的还在", J.load(job5.id) is not None)
        eq("成品一个没少", os.path.isfile(job5.items[0].dst), before)

    finally:
        P.jobs_dir = real_jobs
        shutil.rmtree(d, ignore_errors=True)
        shutil.rmtree(jroot, ignore_errors=True)

    print("\n结果：%s" % ("全部通过" if not FAILS else
                        "失败 %d 项：\n  %s" % (len(FAILS), "\n  ".join(FAILS))))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
