# -*- coding: utf-8 -*-
"""U05（Batch10 10G）：任务中心「复制本次命令」/「复制本次配置」的文本口径。

报告 U05.3 ③ 的两个验收点：
1. 命令文本：`"<exe>" --cli "<src1>" ... -o "<out>" --preset <k> [--pdf] --resume <id>`；
   - 带空格/中文的路径有引号且能原样还原（不是把整串丢进一个引号里）；
   - **不拼 `--rules`**（8B 的 O07 明确不做规则快照）；
   - 超过 Windows 命令行长度上界时 `too_long=True` 且不返回半条命令；
   - 源码模式、源文件缺失、已完成、有 overrides、有 rule_hash 都要有对应 warning。
2. 配置文本：JSON 可 `json.loads`、schema 固定 `gw_job_config_v1`、
   **不含源文件列表 / 源文件绝对路径**（overrides 的路径键降级成 `001:报告.docx`）、
   旧记录 `partial=true`、新作业 `partial=false`。

跑法：py -3.12 tests\\test_task_copy.py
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
    d = os.path.join(tempfile.gettempdir(), "gw-u05copy-%s-%d" % (tag, os.getpid()))
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d, exist_ok=True)
    return d


def mkjob(b, names, out_dir=None, preset="gb9704", to_pdf=False, rule_hash="abcd1234",
          overrides=None, auto_check=True, want_sha=True, env_partial=False,
          statuses=None, job_id=None, src_override=None):
    statuses = statuses or [J.DONE] * len(names)
    out_dir = out_dir if out_dir is not None else os.path.join(b, "输出 目录")
    os.makedirs(out_dir, exist_ok=True)
    srcs = []
    for i, n in enumerate(names):
        p = os.path.join(b, n + ".docx")
        if src_override and i in src_override:
            p = src_override[i]
        else:
            with open(p, "wb") as f:
                f.write(b"src-" + n.encode("utf-8"))
        srcs.append(p)
    spec = J.JobSpec(srcs, cfg={}, out_dir=out_dir, preset_key=preset,
                     to_pdf=to_pdf, rule_hash=rule_hash, auto_check=auto_check,
                     want_sha=want_sha, overrides=dict(overrides or {}),
                     env_partial=env_partial)
    job = J.Job(spec, job_id=job_id)
    job.created = "2026-12-24T09:00:00"
    for k, it in enumerate(job.items):
        it.status = statuses[k]
        it.kind = "通知"
        if statuses[k] == J.DONE:
            it.dst = os.path.join(out_dir, it.name)
            with open(it.dst, "wb") as f:
                f.write(b"done")
    job.finished = "2026-12-24T09:00:10"
    return job


def tokens(cmd):
    """按 Windows 规则把命令行还原成参数表（只做本测试需要的引号处理）。

    这里刻意**不用** `subprocess.list2cmdline` 的逆运算（没有官方的），
    而是自己写一个够用的解析器：双引号包住的段整体算一个参数（`\"` 是转义），
    引号外的空白分段。用它来验证「路径里有空格/中文也没被切碎」。
    """
    out, cur, in_q = [], [], False
    i = 0
    while i < len(cmd):
        ch = cmd[i]
        if ch == '"':
            if in_q and i + 1 < len(cmd) and cmd[i + 1] == '"':
                cur.append('"')
                i += 2
                continue
            if not in_q and i + 1 < len(cmd) and cmd[i + 1] == '"':
                # 空参数 ""
                cur.append('')
                i += 2
                in_q = True
                out.append("".join(cur))
                cur = []
                continue
            in_q = not in_q
            i += 1
            continue
        if ch == " " and not in_q:
            if cur:
                out.append("".join(cur))
                cur = []
            i += 1
            continue
        cur.append(ch)
        i += 1
    if cur:
        out.append("".join(cur))
    return out


def main():
    real_jobs = P.jobs_dir
    jroot = box("jobs")
    P.jobs_dir = lambda: jroot
    b = box("main")
    exe = "C:\\Program Files\\文字工作台\\wg.exe"
    try:
        print("一、cli_command：基本形状与引号")
        job = mkjob(b, ["报告 一", "请示二"])
        r = TASK.cli_command(job, exe)
        eq("too_long 为假", r["too_long"], False)
        tk = tokens(r["text"])
        eq("首段是可执行文件（带空格要走引号）", tk[0], exe)
        eq("第二段 --cli", tk[1], "--cli")
        eq("随后两个源文件原样还原", tk[2:4], [job.items[0].src, job.items[1].src])
        eq("-o 后面是输出目录（含中文与空格）",
           tk[4:6], ["-o", job.spec.out_dir])
        eq("--preset 后是标准键", tk[6:8], ["--preset", "gb9704"])
        eq("结尾 --resume <job_id>", tk[-2:], ["--resume", job.id])
        eq("整条命令段数（exe + --cli + 2 源 + -o 目录 + --preset 键 + --resume id）",
           len(tk), 10)
        true("源文件路径带引号（空格路径没被切碎）",
             ('"' in r["text"]) and ("报告 一.docx" in r["text"]))
        true("命令里不含 --rules", "--rules" not in tk)
        true("默认不带 --pdf", "--pdf" not in tk)

        print("二、--pdf 与选项缺省")
        jobpdf = mkjob(b, ["甲"], to_pdf=True, preset="", rule_hash="",
                       overrides={})
        rp = TASK.cli_command(jobpdf, exe)
        tp = tokens(rp["text"])
        true("to_pdf=True → 带 --pdf", "--pdf" in tp)
        true("preset 为空 → 不带 --preset", "--preset" not in tp)

        print("三、源码模式")
        rs = TASK.cli_command(job, exe, script_path="D:\\仓库\\src\\main.py")
        ts = tokens(rs["text"])
        eq("源码模式：解释器 + 脚本 + --cli", ts[:3], [exe, "D:\\仓库\\src\\main.py", "--cli"])
        true("源码模式给 warning",
             any("源码模式" in w for w in rs["warnings"]), rs["warnings"])

        print("四、warnings：缺失源文件 / 已完成 / overrides / rule_hash")
        ghost = os.path.join(b, "已经不在了.docx")
        jmiss = mkjob(b, ["有", "没"], statuses=[J.DONE, J.FAIL],
                      src_override={1: ghost}, rule_hash="")
        rm = TASK.cli_command(jmiss, exe)
        true("缺源文件给 warning",
             any("源文件已不存在" in w for w in rm["warnings"]), rm["warnings"])
        for i, it in enumerate(jmiss.items):
            if it.src == ghost:
                jmiss.items[i].src = ghost
        # 全部完成 → 提示续跑会跳过
        jdone = mkjob(b, ["全完"], statuses=[J.DONE], rule_hash="")
        rd = TASK.cli_command(jdone, exe)
        true("已完成给 warning",
             any("已全部完成" in w for w in rd["warnings"]), rd["warnings"])
        # overrides
        jov = mkjob(b, ["甲"], rule_hash="", overrides={"x": {"font": "宋体"}})
        ro = TASK.cli_command(jov, exe)
        true("overrides 给 warning（并指向复制配置）",
             any("覆盖" in w and "复制本次配置" in w for w in ro["warnings"]),
             ro["warnings"])
        # rule_hash
        jrh = mkjob(b, ["甲"], rule_hash="deadbeef")
        rr = TASK.cli_command(jrh, exe)
        true("rule_hash 给 warning 并带上指纹",
             any("deadbeef" in w for w in rr["warnings"]), rr["warnings"])
        true("rule_hash 的 warning 说明不传 --rules",
             any("--rules" in w for w in rr["warnings"]), rr["warnings"])

        print("五、命令行过长")
        many = ["很长的文件名-%03d-用来把命令行撑过上限" % i for i in range(120)]
        jobig = mkjob(b, many, rule_hash="")
        rl = TASK.cli_command(jobig, exe)
        true("超过 7000 字符 → too_long", rl["too_long"] is True, len(rl["text"]))
        eq("过长时不返回半条命令", rl["text"], "")
        true("过长时仍保留 warnings 数组", isinstance(rl["warnings"], list))

        print("六、没有 exe 路径")
        rn = TASK.cli_command(job, "")
        eq("无 exe → 空文本", rn["text"], "")
        true("无 exe → 说明原因", any("可执行文件" in w for w in rn["warnings"]),
             rn["warnings"])
        eq("无 exe → too_long False", rn["too_long"], False)

        print("七、job_config_text：可解析、schema、字段齐全")
        jc = mkjob(b, ["报告 一", "请示二"], overrides=None)
        cfg_txt = TASK.job_config_text(jc)
        cfg = json.loads(cfg_txt)
        eq("schema 固定", cfg["schema"], "gw_job_config_v1")
        eq("schema 常量与文本一致", TASK.CONFIG_SCHEMA, cfg["schema"])
        eq("job_id", cfg["job_id"], jc.id)
        eq("preset_key", cfg["preset_key"], "gb9704")
        eq("out_dir 保留", cfg["out_dir"], jc.spec.out_dir)
        eq("to_pdf False", cfg["to_pdf"], False)
        eq("auto_check True", cfg["auto_check"], True)
        eq("want_sha True", cfg["want_sha"], True)
        eq("新作业 partial False", cfg["partial"], False)
        true("文本是缩进的可读 JSON", "\n  " in cfg_txt)
        true("ensure_ascii=False（中文不转成 \\uXXXX）", "\\u" not in cfg_txt)
        true("输出目录里的中文原样保留", "输出 目录" in cfg_txt)
        # 不含源文件路径：源文件在 b 下、输出目录在 b/output 下，所以不能整段 b
        # 都不出现——要查的是「源文件的绝对路径」本身，以及源文件夹名。
        true("不含任何源文件绝对路径",
             all(it.src not in cfg_txt for it in jc.items))
        true("不含源文件名（.docx）",
             ".docx" not in cfg_txt and "报告 一" not in cfg_txt)
        true("配置里不含源文件列表这个键",
             "items" not in json.loads(cfg_txt))

        print("八、配置里 overrides 的绝对路径键被降级")
        # 以源文件绝对路径为键的 overrides（main._new_job 的真实写法）
        real_src = jc.items[0].src
        jc2 = mkjob(b, ["报告 一"], overrides={real_src: {"font": "仿宋", "size": 16}},
                    rule_hash="abcd1234")
        cfg2 = json.loads(TASK.job_config_text(jc2))
        keys = list(cfg2["overrides"].keys())
        eq("键数不变", len(keys), 1)
        eq("键降级成「序号:文件名」", keys[0], "001:报告 一.docx")
        eq("值原样保留", cfg2["overrides"][keys[0]], {"font": "仿宋", "size": 16})
        true("降级后的键里没有目录分隔符",
             os.sep not in keys[0] and "/" not in keys[0], keys[0])
        true("整段配置文本里没有那个源文件绝对路径",
             real_src not in TASK.job_config_text(jc2))

        print("九、旧记录 partial=true")
        jold = mkjob(b, ["旧记录"], env_partial=True, auto_check=False, want_sha=True)
        cfg3 = json.loads(TASK.job_config_text(jold))
        eq("旧记录 partial True", cfg3["partial"], True)
        eq("旧记录 auto_check 保默认 False", cfg3["auto_check"], False)

        print("十、旧字段与新字段并存（历史调用不破）")
        # `overrides` 里值不是 dict 的脏数据 -> 不写进去，但不崩
        jdirty = mkjob(b, ["脏"], overrides={jc.items[0].src: "不是字典"})
        cfg4 = json.loads(TASK.job_config_text(jdirty))
        eq("脏 overrides 被丢弃", cfg4["overrides"], {})
        true("仍能解析", isinstance(cfg4, dict))
    finally:
        P.jobs_dir = real_jobs

    print()
    if FAILS:
        print("结果：%d 项失败" % len(FAILS))
        for f in FAILS:
            print("  ✗ " + f)
        sys.exit(1)
    print("结果：全部通过")


if __name__ == "__main__":
    main()
