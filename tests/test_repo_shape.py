# -*- coding: utf-8 -*-
"""仓库结构守卫（质检第五节 S1–S6 的整改成果不许回退）。

这几条都是「当时修好了、但很容易被下一次无意间破坏」的结构性约束，
单独写成测试，跑 `tests/跑回归.ps1` 就会自动带上它。

v4.1.9 起目录全改英文工程布局（用户 2026-12-22 指示）：
    打包/ → build/   回归/ → tests/   工具/ → tools/   文档/ → docs/
    更新发布/ → release/   规则/ → rules/   手册/ → manual/   示例/ → samples/
老的八套中文目录名一个都不许再长出来，否则运行时的资源查找链会重新分叉。

跑法：cd tests && python test_repo_shape.py
"""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, HERE)

# 旧目录名 → 新目录名。搬迁后旧名必须彻底消失，避免两套并行。
LEGACY_DIRS = {
    "打包": "build", "回归": "tests", "工具": "tools", "文档": "docs",
    "更新发布": "release", "规则": "rules", "手册": "manual", "示例": "samples",
}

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


def main():
    print("一、S1 测试目录唯一：不能再长出第二套基线目录")
    # 历史上仓库根还有一个孤儿 tests/，只剩一个零引用的 JSON，几何基准还停在
    # 56 高（实际 92）。这种「看起来像基线、其实早过期」的文件比没有更危险。
    true("仓库根没有第二套基线目录",
         not os.path.isdir(os.path.join(ROOT, "回归")))
    eq("自测评审/ 空壳已清", os.path.isdir(os.path.join(ROOT, "自测评审")), False)
    true("tests/baseline 存在（唯一基线目录）",
         os.path.isfile(os.path.join(HERE, "baseline", "ui_geometry.json")))
    stray = []
    for dirpath, dirnames, filenames in os.walk(ROOT):
        if any(s in dirpath for s in ("__pycache__", "docs", "release" + os.sep + "out",
                                      "data", "tools")):
            continue
        for fn in filenames:
            if fn == "stepper_geometry.json":
                stray.append(os.path.relpath(os.path.join(dirpath, fn), ROOT))
    eq("没有第二份节点条基准 JSON", stray, [])

    print("\n二、目录名全部英文（旧中文名一个都不许回来）")
    for legacy, new in LEGACY_DIRS.items():
        true("%s/ 已改名 %s/" % (legacy, new),
             not os.path.isdir(os.path.join(ROOT, legacy)),
             "" if os.path.isdir(os.path.join(ROOT, new)) else "新目录也缺")
    for new in LEGACY_DIRS.values():
        true("%s/ 存在" % new, os.path.isdir(os.path.join(ROOT, new)))

    print("\n三、S2 发版链只有一个 app_updater")
    # 副本与正本曾经字节一致、但靠人工同步且无任何脚本校验；分叉时
    # 会导致「工具按 A 版规则判定、exe 用 B 版逻辑升级」。
    true("src/wengao/infra/app_updater.py 存在（唯一来源）",
         os.path.isfile(os.path.join(ROOT, "src", "wengao", "infra", "app_updater.py")))
    eq("release/updater 副本已删",
       os.path.isdir(os.path.join(ROOT, "release", "updater")), False)
    tools_dir = os.path.join(ROOT, "release", "tools")
    offenders = []
    for fn in sorted(os.listdir(tools_dir)) if os.path.isdir(tools_dir) else []:
        if not fn.endswith(".py"):
            continue
        with open(os.path.join(tools_dir, fn), encoding="utf-8") as f:
            txt = f.read()
        # 只允许指向 src/；出现 "updater" 目录拼接就是又开了一条副本路径
        if '"updater"' in txt or "'updater'" in txt:
            offenders.append(fn)
    eq("发版工具不再引用 updater 副本目录", offenders, [])

    print("\n四、S3 示例目录只放源稿")
    ex_dir = os.path.join(ROOT, "samples")
    if os.path.isdir(ex_dir):
        junk = [fn for fn in sorted(os.listdir(ex_dir))
                if fn.lower().endswith((".pdf", ".png"))
                or "_排版" in fn or fn.startswith("_")]
        eq("samples/ 无 PDF / PNG / 排版结果", junk, [])
        eq("samples/ 只有 docx", [fn for fn in sorted(os.listdir(ex_dir))
                              if not fn.lower().endswith(".docx")], [])
    true("samples/ 目录存在", os.path.isdir(ex_dir))

    print("\n五、S4 版本号有单一真相源且全部一致")
    cv = os.path.join(ROOT, "release", "tools", "check_versions.py")
    true("check_versions.py 存在", os.path.isfile(cv))
    if os.path.isfile(cv):
        r = subprocess.run([sys.executable, cv, "--json"], capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
        import json as _json
        try:
            data = _json.loads(r.stdout or "{}")
        except Exception:
            data = {}
        rows = data.get("rows") or []
        bad = [x for x in rows if not x.get("ok")]
        true("版本校验器能跑出结果", bool(rows), "%d 处" % len(rows))
        eq("全部位置与 main.VERSION 一致", [(x["where"], x["got"]) for x in bad], [])
        eq("真相源是 src/main.py", data.get("source"), "src/main.py")

    print("\n六、S6 根目录不留杂物与过期脚本")
    for name in ("ux_verify.py", "ux_verify2.py", "ux_verify3.py",
                 "文稿台数据目录.txt"):
        true("仓库根/tests 无 %s" % name,
             not os.path.exists(os.path.join(ROOT, name))
             and not os.path.exists(os.path.join(HERE, name)))
    for name in ("BUGS.md", "LOOP.md", "METRICS.md"):
        eq("%s 已移入 docs/开发过程" % name,
           os.path.isfile(os.path.join(ROOT, "docs", "开发过程", name)), True)
    # 数据目录覆盖文件一旦入库，别人拉下来跑源码就会把 data 写到他机器上的那个绝对路径
    gi = os.path.join(ROOT, ".gitignore")
    txt = open(gi, encoding="utf-8").read() if os.path.isfile(gi) else ""
    true(".gitignore 覆盖数据目录文件", "文稿台数据目录.txt" in txt)
    true(".gitignore 覆盖回归结果目录", "tests/结果/" in txt)
    true(".gitignore 覆盖发布产物目录", "release/out/" in txt)

    print("\n七、打包规则按白名单（避免 *.bak 进 exe）")
    spec = os.path.join(ROOT, "build", "文稿台.spec")
    stxt = open(spec, encoding="utf-8").read() if os.path.isfile(spec) else ""
    true("build/文稿台.spec 存在", os.path.isfile(spec))
    true("spec 用 RULE_FILES 白名单", "RULE_FILES" in stxt)
    eq("spec 不再整目录塞规则", "('rules', 'rules')" in stxt, False)
    for frag in ("'rules/出厂规则.json'", "'manual'", "'tests', 'baseline'"):
        true("spec datas 指向 %s" % frag, frag in stxt)

    print("\n八、spec 的 WENGAO_MODULES 与磁盘一一对应（2026-12-26 补）")
    # 少列一个 → exe 里 ModuleNotFound（源码跑得通、exe 跑不通）；
    # 多列一个 → 构建日志报 `ERROR: Hidden import 'xxx' not found`，但 PyInstaller
    # 仍继续产出 exe，这条 ERROR 极易被当噪声忽略（gw_job 已搬到 app/ 层，ui/ 那份早没了）。
    import glob
    import re as _re
    m = _re.search(r"WENGAO_MODULES\s*=\s*\[(.*?)\]", stxt, _re.S)
    listed = set(_re.findall(r"'([\w.]+)'", m.group(1))) if m else set()
    on_disk = set()
    for layer in ("infra", "doc", "check", "app", "ui"):
        for p in glob.glob(os.path.join(ROOT, "src", "wengao", layer, "*.py")):
            name = os.path.splitext(os.path.basename(p))[0]
            if name != "__init__":
                on_disk.add("wengao.%s.%s" % (layer, name))
    eq("清单里没有不存在的模块", sorted(listed - on_disk), [])
    eq("磁盘上的模块都进了清单", sorted(on_disk - listed), [])
    eq("清单条数与磁盘一致", len(listed), len(on_disk))

    print("\n结果：%s" % ("全部通过" if not FAILS else
                        "失败 %d 项：\n  %s" % (len(FAILS), "\n  ".join(FAILS))))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
