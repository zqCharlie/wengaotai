# -*- coding: utf-8 -*-
"""U06 验收（Batch10 10G）：发布端 `--notes-file` / `notes_sections` 的校验与落盘。

对应报告 U06.2③：
- `load_notes_sections` / `validate_notes_sections` 指向组/项/原因；
- `notes_sections_to_notes` 按 修复→新增→安全 摊平成 `notes` 兜底；
- `--notes-file` 与 `--notes` 互斥（参数错误拒绝）；
- `build_manifest` 的 `notes_sections` 在 `signature` 之前写入（签得到）；
- 旧 `--notes` 路径不写 `notes_sections` 字段（结构不变）；
- 配置 `release.notes_sections` 走同一套校验。

直接测 make_release 模块函数，不跑真实打包（不依赖 dist / exe）。

跑法：py -3.12 tests\\test_release_notes_file.py
"""
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)                       # source/
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, os.path.join(ROOT, "release", "tools"))

import make_release as mr                          # noqa: E402
from wengao.infra import app_updater as AU         # noqa: E402

FAILS = []
OKS = 0


def ok(name, cond, detail=""):
    global OKS
    if cond:
        OKS += 1
        print("  ok   %s" % name)
    else:
        FAILS.append(name)
        print("  FAIL %s  %s" % (name, detail))


def eq(name, got, want):
    ok(name, got == want, "got=%r want=%r" % (got, want))


def _raises_systemexit(fn):
    try:
        fn()
    except SystemExit as ex:
        return str(ex)
    return ""


def _write(tmp, data, name="notes.json"):
    p = os.path.join(tmp, name)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    return p


def test_validate():
    print("[1] 发布端校验：报错要指到组/项/原因")
    msg = _raises_systemexit(lambda: mr.validate_notes_sections(["x"]))
    ok("顶层非 dict 报错", "顶层必须是对象" in msg, msg)

    msg = _raises_systemexit(lambda: mr.validate_notes_sections({"fix": "x"}))
    ok("组值非数组报 fix", "fix 组必须是数组" in msg, msg)

    msg = _raises_systemexit(lambda: mr.validate_notes_sections({"new": [123]}))
    ok("条目非字符串报 new 组第 1 项", "new 组第 1 项不是字符串" in msg, msg)

    msg = _raises_systemexit(lambda: mr.validate_notes_sections({"security": [""]}))
    ok("空条目报 security 组第 1 项", "security 组第 1 项是空字符串" in msg, msg)

    msg = _raises_systemexit(lambda: mr.validate_notes_sections({"fix": ["x" * 501]}))
    ok("超长报 fix 组第 1 项 + 字数", "fix 组第 1 项有 501 字" in msg, msg)

    msg = _raises_systemexit(
        lambda: mr.validate_notes_sections({"fix": ["甲"] * 51}))
    ok("超量报 fix 组 + 上限 50", "fix 组有 51 项" in msg, msg)

    msg = _raises_systemexit(lambda: mr.validate_notes_sections({}))
    ok("三组全空/缺失报错", "没有任何有效条目" in msg, msg)

    # 合法
    got = mr.validate_notes_sections({"fix": [" 甲 "], "new": [], "security": ["丙"]})
    eq("去空白后保留", got, {"fix": ["甲"], "security": ["丙"]})
    got = mr.validate_notes_sections({"fix": ["甲"] * 50})
    eq("50 项正好通过", len(got["fix"]), 50)
    got = mr.validate_notes_sections({"fix": ["x" * 500]})
    eq("500 字正好通过", len(got["fix"][0]), 500)
    got = mr.validate_notes_sections({"fix": ["甲"], "bogus": ["x"]})
    eq("未知键丢弃", got, {"fix": ["甲"]})


def test_flatten():
    print("[2] 摊平 notes：修复→新增→安全")
    txt = mr.notes_sections_to_notes({"security": ["丙"], "fix": ["甲", "乙"]})
    eq("顺序 + `· ` 前缀", txt, "· 甲\n· 乙\n· 丙")
    eq("空 dict → 空串", mr.notes_sections_to_notes({}), "")
    eq("None 项跳过", mr.notes_sections_to_notes({"fix": None, "new": ["乙"]}),
       "· 乙")


def test_unit_roundtrip():
    print("[3] 单元（不用打包）：--notes-file 与 --notes 互斥 / build_manifest 写字段")
    tmp = tempfile.mkdtemp(prefix="u06rel-")
    nf = _write(tmp, {"fix": ["修一"], "new": ["新一"], "security": ["安一"]})

    # --notes 单独使用：不写 notes_sections 字段
    args = type("A", (), {})()
    args.url_base = None
    args._version = "1.0.0"
    args._published_at = "2020-01-01T00:00:00Z"
    args.notes = "· 修一"
    args.notes_sections = None
    args.mandatory = False
    args.expires = None
    args.min_version = None
    args.sign_key = None
    zip_path = os.path.join(tmp, "x.zip")
    with open(zip_path, "wb") as f:
        f.write(b"zip")
    m = mr.build_manifest(args, __import__("pathlib").Path(zip_path), "x.exe")
    ok("--notes 单用不写 notes_sections", "notes_sections" not in m, str(m.keys()))
    eq("--notes 原样进 manifest.notes", m["notes"], "· 修一")

    # --notes-file：写 notes_sections，且签名在字段之后
    args2 = type("A", (), {})()
    args2.url_base = None
    args2._version = "1.0.0"
    args2._published_at = "2020-01-01T00:00:00Z"
    args2.notes = mr.notes_sections_to_notes(mr.validate_notes_sections(
        {"fix": ["修一"], "new": ["新一"], "security": ["安一"]}))
    args2.notes_sections = mr.validate_notes_sections(
        {"fix": ["修一"], "new": ["新一"], "security": ["安一"]})
    args2.mandatory = False
    args2.expires = None
    args2.min_version = None
    args2.sign_key = None
    m2 = mr.build_manifest(args2, __import__("pathlib").Path(zip_path), "x.exe")
    ok("--notes-file 写出 notes_sections",
       isinstance(m2.get("notes_sections"), dict), str(m2.get("notes_sections")))
    eq("notes 自动摊平", m2["notes"], "· 修一\n· 新一\n· 安一")
    # 用客户端校验过一遍：能通过
    try:
        AU.AutoUpdater._validate_manifest(dict(m2))
        ok("客户端 _validate_manifest 接受生成的清单", True)
    except Exception as ex:
        ok("客户端 _validate_manifest 接受生成的清单", False, repr(ex))

    # 签名覆盖 notes_sections：构造签名前后字段差异（用伪签名验证 canonical 字节含该字段）
    m2["signature"] = "00" * 64
    m2["key_id"] = "kk"
    bytes_with = AU.canonical_manifest_bytes(m2)
    m3 = dict(m2)
    m3.pop("notes_sections")
    m3["signature"] = m2["signature"]
    m3["key_id"] = m2["key_id"]
    bytes_without = AU.canonical_manifest_bytes(m3)
    ok("canonical 字节包含 notes_sections（签名覆盖）",
       bytes_with != bytes_without and b"notes_sections" in bytes_with, "")

    # --notes-file 与 --notes 互斥：走真实 main() 的 CLI 路径
    msg = _raises_systemexit(
        lambda: mr.main(["--notes-file", nf, "--notes", "复用"]))
    ok("CLI 同时给 --notes 与 --notes-file 被拒",
       "不能同时使用" in msg, msg)

    # 只给 --notes-file 时不被配置里的 release.notes 误拒（真去加载文件）
    tmp2 = tempfile.mkdtemp(prefix="u06cfg-")
    cfg = os.path.join(tmp2, "autoupdate.json")
    with open(cfg, "w", encoding="utf-8") as f:
        json.dump({"release": {"notes": "配置里本来就有的旧说明"}},
                  f, ensure_ascii=False)
    msg2 = _raises_systemexit(
        lambda: mr.main(["--config", cfg, "--notes-file", nf]))
    ok("只给 --notes-file 不被配置 notes 误拒",
       "不能同时使用" not in msg2, msg2)


def main():
    test_validate()
    test_flatten()
    test_unit_roundtrip()
    print()
    if FAILS:
        print("结果：失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        return 1
    print("全部通过（%d 项）" % OKS)
    return 0


if __name__ == "__main__":
    sys.exit(main())
