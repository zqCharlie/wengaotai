# -*- coding: utf-8 -*-
"""O11 专项：CLI 自动化入口。

CLI 是最容易被「看起来能跑」骗过去的一块：目录参数被当文件、成品被重复排、
`--quiet` 时连 JSON 都吞掉、退出码把「配置错」和「稿件有问题」混成一个 1。
所以这里全部**真跑子进程**，验退出码与 stdout 的实际内容。

跑法：cd tests && python test_o11_cli.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SRC = os.path.join(ROOT, "src")
MAIN = os.path.join(SRC, "main.py")
SAMPLES = os.path.join(ROOT, "samples")
sys.path.insert(0, SRC)


def _app_version():
    """从真相源 `main.py` 的 VERSION 取版本号。

    原来这条断言写成 `"4.1.9" in so`，每升一版必红——而它不是「产品坏了」，
    是这个测试自己没跟着升。一条只在旧版本上为真的断言，等于给每次发版都埋一颗
    定时炸弹，且报错文字（「打印了版本号」）会把人往「--version 挂了」上带。
    改成读 main.py，版本换了自动跟着走。
    """
    try:
        with open(MAIN, encoding="utf-8") as f:
            for line in f:
                s = line.strip()
                if s.startswith("VERSION") and "=" in s:
                    return s.split("=", 1)[1].strip().strip('"').strip("'")
    except OSError:
        pass
    return ""


APP_VERSION = _app_version()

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


def run(args, cwd=None):
    r = subprocess.run([sys.executable, MAIN] + args, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", cwd=cwd or ROOT)
    return r.returncode, r.stdout or "", r.stderr or ""


def box(tag):
    d = os.path.join(tempfile.gettempdir(), "gw-o11-%s-%d" % (tag, os.getpid()))
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d, exist_ok=True)
    return d


def copy_sample(name, dst_dir, newname=None):
    src = None
    for fn in os.listdir(SAMPLES):
        if name in fn:
            src = os.path.join(SAMPLES, fn)
            break
    if not src:
        return None
    dst = os.path.join(dst_dir, newname or os.path.basename(src))
    shutil.copy2(src, dst)
    return dst


def main():
    d = box("cli")
    out = os.path.join(d, "out")

    print("一、--help / --version 在建窗口之前就能答")
    code, so, se = run(["--version"])
    eq("--version 退出码 0", code, 0)
    true("打印了版本号", bool(APP_VERSION) and APP_VERSION in so,
         "%s（期望含 %s）" % (so.strip()[:60], APP_VERSION or "读不到 main.py VERSION"))
    code, so, se = run(["--help"])
    eq("--help 退出码 0", code, 0)
    for kw in ("--cli", "--outdir", "--report", "--resume", "--quiet", "--pdf"):
        true("帮助里提到 %s" % kw, kw in so)
    true("帮助里写明退出码三档", "0 " in so and "2 " in so, "退出码段缺失")
    eq("--help 不弹 Tk（stderr 无 Tk 报错）", "tkinter" in se.lower(), False)

    print("\n二、目录递归 + 三类跳过")
    copy_sample("下行文", d)
    sub = os.path.join(d, "sub")
    os.makedirs(sub, exist_ok=True)
    copy_sample("上行文", sub)
    # 造三类该跳过的东西
    open(os.path.join(d, "~$锁定.docx"), "wb").close()
    shutil.copy2(os.path.join(d, "示例-下行文.docx"),
                 os.path.join(d, "已经排过_排版.docx"))
    with open(os.path.join(d, "笔记.txt"), "w", encoding="utf-8") as f:
        f.write("不是 Word")
    code, so, se = run(["--cli", d, "-o", out, "--report", os.path.join(d, "rep.json")])
    eq("退出码 0", code, 0)
    rep_path = os.path.join(d, "rep.json")
    true("报告落了盘", os.path.isfile(rep_path))
    rep = json.load(open(rep_path, encoding="utf-8"))
    eq("schema 正确", rep["schema"], "gw_cli_v1")
    eq("只处理 2 份（子目录也收了）", rep["summary"]["total"], 2)
    eq("成功 2 份", rep["summary"]["done"], 2)
    whys = {os.path.basename(x["path"]): x["why"] for x in rep["skipped"]}
    true("跳过 ~$ 锁定文件", any(k.startswith("~$") for k in whys), str(whys))
    eq("~$ 的原因", whys.get("~$锁定.docx"), "Office 临时锁定文件")
    eq("跳过的原因", whys.get("已经排过_排版.docx"), "已是排版成品")
    eq("非 Word 的原因", whys.get("笔记.txt"), "不支持的格式")
    eq("成品落到输出目录", len([n for n in os.listdir(out) if n.endswith("_排版.docx")]), 2)

    print("\n三、输出目录里的成品不会被再排一遍")
    code, so, se = run(["--cli", out])
    eq("只跑成品目录 → 无可处理文件 → 2", code, 2)
    true("说明了为什么跳过", "已是排版成品" in so, so.strip()[:80])

    print("\n四、重名不覆盖（同一目录多份同名源）")
    d2 = box("dup")
    a_dir = os.path.join(d2, "a")
    b_dir = os.path.join(d2, "b")
    os.makedirs(a_dir)
    os.makedirs(b_dir)
    copy_sample("下行文", a_dir, "同名.docx")
    copy_sample("上行文", b_dir, "同名.docx")
    out2 = os.path.join(d2, "out")
    code, so, se = run(["--cli", a_dir, b_dir, "-o", out2])
    eq("退出码 0", code, 0)
    got = sorted(n for n in os.listdir(out2) if n.endswith(".docx"))
    eq("同名不覆盖，自动加 (2)", len(got), 2)
    true("有 (2) 版本", any("(2)" in n for n in got), str(got))

    print("\n五、--report 的 JSON 能被 json.tool 读（纯 JSON 文件，不掺日志）")
    raw = open(rep_path, encoding="utf-8").read()
    try:
        json.loads(raw)
        true("报告是合法 JSON", True)
    except Exception as exc:
        true("报告是合法 JSON", False, str(exc))
    rep = json.loads(raw)
    for k in ("schema", "tool_version", "generated_at", "preset_key",
              "rule_hash", "files", "skipped", "summary"):
        true("报告有字段 %s" % k, k in rep)
    eq("files 项字段齐", sorted(rep["files"][0].keys()),
       sorted(["src", "name", "dst", "status", "seconds", "error", "code"]))
    eq("summary 字段齐", sorted(rep["summary"].keys()),
       sorted(["total", "done", "fail", "skipped", "seconds"]))

    print("\n六、--quiet：stdout 安静，但退出码与报告照旧")
    out3 = os.path.join(d2, "out3")
    rep3 = os.path.join(d2, "rep3.json")
    code, so, se = run(["--cli", a_dir, "-o", out3, "--quiet", "--report", rep3])
    eq("退出码 0", code, 0)
    eq("stdout 只有结尾那一行", len([x for x in so.splitlines() if x.strip()]), 1)
    true("结尾那行还在（不能全哑）", "结束" in so, so.strip()[:40])
    true("报告仍然写了", os.path.isfile(rep3))

    print("\n七、--manifest：另存一份清单")
    man = os.path.join(d2, "m.json")
    code, so, se = run(["--cli", a_dir, "-o", os.path.join(d2, "out4"), "--manifest", man])
    eq("退出码 0", code, 0)
    true("清单落了盘", os.path.isfile(man))
    eq("清单与报告同构", json.load(open(man, encoding="utf-8"))["schema"], "gw_cli_v1")

    print("\n八、退出码：参数/环境错误 = 2")
    code, so, se = run(["--cli"])
    eq("没有输入 → 2", code, 2)
    code, so, se = run(["--cli", "/不存在的路径/abc.docx"])
    eq("路径不存在 → 2", code, 2)
    true("说清了原因", "路径不存在" in so, so.strip()[:80])
    code, so, se = run(["--cli", d, "--preset", "不存在的标准"])
    true("未知标准不崩（降级 gb9704）", code in (0, 1), "code=%d" % code)

    print("\n九、--resume：按指纹只跑变了的那份")
    # 先建一个作业，再改其中一份源稿
    d3 = box("resume")
    f1 = copy_sample("下行文", d3, "甲.docx")
    f2 = copy_sample("上行文", d3, "乙.docx")
    out5 = os.path.join(d3, "out")
    code, so, se = run(["--cli", d3, "-o", out5, "--report", os.path.join(d3, "r1.json")])
    eq("首轮 2 份成功", code, 0)
    # 造一份「跑过」的作业清单。
    # 注意：`--resume` 是在**子进程**里执行的，子进程是全新的解释器，
    # 这里 monkeypatch `P.jobs_dir` 对它一点作用都没有——清单必须真的落在
    # 真实作业目录里，否则子进程找不到作业，会把两份全部重排，
    # 而断言又「看着对」（done + 无 error），假绿。
    from wengao.app import gw_job as J
    from wengao.infra import gw_paths as P
    jroot = P.jobs_dir()
    spec = J.JobSpec([f1, f2], cfg={}, out_dir=out5)
    job = J.Job(spec)
    try:
        true("清单落在真实作业目录（子进程才读得到）",
             os.path.abspath(job.dir).startswith(os.path.abspath(jroot)), job.dir)
        for it in job.items:
            it.status = J.DONE
            it.dst = os.path.join(out5, os.path.splitext(os.path.basename(it.src))[0] + "_排版.docx")
            it.src_fp = J.fingerprint(it.src)
            it.dst_fp = J.fingerprint(it.dst)
        true("清单真写下去了", os.path.isfile(job.save() or ""))
        # 改第二份源稿（只动内容也够：指纹比 sha）
        with open(f2, "ab") as fh:
            fh.write(b"x")
        code, so, se = run(["--cli", d3, "-o", out5, "--resume", job.id,
                            "--report", os.path.join(d3, "r2.json")])
        true("子进程认出了这个作业", ("续跑作业 %s" % job.id) in so, so.strip()[:100])
        rep2 = json.load(open(os.path.join(d3, "r2.json"), encoding="utf-8"))
        eq("报告带上作业号", rep2["job_id"], job.id)
        st = {x["name"]: x["status"] for x in rep2["files"]}
        eq("没改的那份被跳过", st.get("甲.docx"), "skipped")
        eq("改过的那份重跑", st.get("乙.docx"), "done")
        true("跳过原因说清了", any("没动" in (x["error"] or "")
                              for x in rep2["files"] if x["status"] == "skipped"),
             str([x["error"] for x in rep2["files"]]))
    finally:
        shutil.rmtree(job.dir, ignore_errors=True)

    print("\n十、CLI 的参数解析器是纯函数，可单测")
    import main as M
    files, skipped = M.expand_inputs([d3], out5)
    eq("目录里的源稿都收到", len(files), 2)
    eq("输出目录整棵跳过", [f for f in files if out5 in f], [])
    files, skipped = M.expand_inputs([], "")
    eq("空输入不炸", files, [])
    eq("--help 文本非空", bool(M.CLI_HELP.strip()), True)

    shutil.rmtree(d, ignore_errors=True)
    shutil.rmtree(d2, ignore_errors=True)
    shutil.rmtree(d3, ignore_errors=True)

    print("\n结果：%s" % ("全部通过" if not FAILS else
                        "失败 %d 项：\n  %s" % (len(FAILS), "\n  ".join(FAILS))))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
