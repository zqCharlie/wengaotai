#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""版本号单一真相源校验（质检第五节 S4）。

背景：版本号原先手写在 10 处（main.VERSION、APP_VERSION、version_info.txt 的四组、
autoupdate.json、README、手册徽标与页脚、使用说明标题、包内源码包说明、CHANGELOG），
靠人记、靠人改。只要漏一处，就会出现「exe 自报 4.1.9、说明书封面写 4.1.8」这类
前后不一致——Q7 那 7 处文档不一致正是这么来的。

本脚本把「哪一处是真相源」定死：**src/main.py 的 VERSION**。
其余各处必须与它一致，任何一处不符即退出码 1。

用法：
  python tools/check_versions.py                  # 只校验，报告全部位置
  python tools/check_versions.py --json           # 机器可读（CI/发布脚本用）
  python tools/check_versions.py --root DIR       # 指定仓库根（默认按本文件位置推）

退出码：0 全部一致 / 1 有不一致或文件缺失 / 2 找不到真相源
"""
from __future__ import annotations

import argparse
import io
import json
import os
import re
import sys
from pathlib import Path

# 真相源：客户端配置里的 APP_VERSION 与 main.VERSION 必须同时正确，
# 但「谁是源」只能有一个。选 main.py，因为它就是程序自己报出来的那个版本号。
SOURCE_REL = "src/main.py"


def _read(path: Path) -> str:
    with io.open(path, encoding="utf-8") as f:
        return f.read()


def _find(regex: str, text: str, name: str, where: str, group: int = 1) -> tuple[str | None, str]:
    """返回 (值, 说明)。regex 用 re.M 搜索，找不到时值为 None。"""
    m = re.search(regex, text, re.M)
    if not m:
        return None, "%s：未找到版本号（正则 %s 不匹配）" % (where, regex)
    return m.group(group).strip(), "%s：%s" % (where, name)


def collect(root: Path) -> tuple[str | None, list[dict]]:
    """返回 (真相源版本, 各处版本清单)。清单每项 {where, expect, got, ok, note}。"""
    src_main = root / SOURCE_REL
    if not src_main.is_file():
        return None, []
    text = _read(src_main)
    m = re.search(r"""^VERSION\s*=\s*['"]([^'"]+)['"]""", text, re.M)
    if not m:
        return None, []
    truth = m.group(1).strip()

    out: list[dict] = []

    def add(where: str, got: str | None, note: str = "", expect: str | None = None):
        want = expect if expect is not None else truth
        out.append({"where": where, "expect": want, "got": got,
                    "ok": got is not None and got == want, "note": note})

    # 1) 客户端配置 APP_VERSION
    p = root / "src" / "wengao" / "infra" / "gw_update_config.py"
    got = None
    if p.is_file():
        mm = re.search(r"""^APP_VERSION\s*=\s*['"]([^'"]+)['"]""", _read(p), re.M)
        got = mm.group(1).strip() if mm else None
    add("src/wengao/infra/gw_update_config.py APP_VERSION", got,
        "客户端自报版本；与 main.VERSION 不一致会导致循环自更新")

    # 2) build/version_info.txt：filevers/prodvers 是四段（x.y.z.0），
    #    FileVersion/ProductVersion 两组字符串也各写一遍
    p = root / "build" / "version_info.txt"
    txt = _read(p) if p.is_file() else ""
    want4 = truth + ".0"
    for label, rx in (
        ("filevers", r"filevers=\((\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\)"),
        ("prodvers", r"prodvers=\((\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\)"),
    ):
        mm = re.search(rx, txt)
        got = ".".join(mm.groups()) if mm else None
        add("build/version_info.txt %s" % label, got, "PE 固定版本资源（四段）", expect=want4)
    for label in ("FileVersion", "ProductVersion"):
        mm = re.search(r"""['"]%s['"]\s*,\s*['"]([^'"]+)['"]""" % label, txt)
        got = mm.group(1).strip() if mm else None
        add("build/version_info.txt %s" % label, got, "资源管理器属性页看到的版本", expect=want4)

    # 3) release/autoupdate.json：app.version 与 paths.dist（dist 里带版本号目录名）
    p = root / "release" / "autoupdate.json"
    ver = dist_ver = None
    if p.is_file():
        try:
            data = json.loads(_read(p))
            ver = str((data.get("app") or {}).get("version") or "").strip() or None
            dist = str((data.get("paths") or {}).get("dist") or "")
            mm = re.search(r"(\d+\.\d+\.\d+)", dist)
            dist_ver = mm.group(1) if mm else None
        except Exception as exc:                       # JSON 坏了也要能报出来
            add("release/autoupdate.json", None, "读不动：%s" % exc)
    add("release/autoupdate.json app.version", ver, "发布工具读的版本")
    add("release/autoupdate.json paths.dist", dist_ver,
        "dist 里的版本号目录；改了版本却忘了改这里，发布会从旧目录取 exe")

    # 4) 手册：徽标 + 页脚各一处
    p = root / "manual" / "index.html"
    txt = _read(p) if p.is_file() else ""
    mm = re.search(r'<span class="badge">v?(\d+\.\d+\.\d+)</span>', txt)
    add("manual/index.html 徽标", mm.group(1) if mm else None, "手册页首版本徽标")
    mm = re.search(r"文稿台\s+v?(\d+\.\d+\.\d+)", txt)
    add("manual/index.html 页脚", mm.group(1) if mm else None, "手册页脚版本串")

    # 5) 使用说明标题
    p = root / "使用说明.md"
    txt = _read(p) if p.is_file() else ""
    mm = re.search(r"#\s*文稿台.*?（v?(\d+\.\d+\.\d+)）", txt)
    add("使用说明.md 标题", mm.group(1) if mm else None, "用户说明书封面版本")

    # 6) 包内源码包说明：标题 + 打包行 + 「本版改了什么」小节标题
    p = root / "包内源码包说明.md"
    txt = _read(p) if p.is_file() else ""
    mm = re.search(r"#\s*文稿台\s+(\d+\.\d+\.\d+)", txt)
    add("包内源码包说明.md 标题", mm.group(1) if mm else None, "源码包说明封面版本")
    mm = re.search(r"（本版\s*(\d+\.\d+\.\d+)\.0）", txt)
    add("包内源码包说明.md 打包行", mm.group(1) if mm else None,
        "build/version_info.txt 的说明文本", expect=truth)
    mm = re.search(r"##\s*本版改了什么（(\d+\.\d+\.\d+)", txt)
    add("包内源码包说明.md 改了什么", mm.group(1) if mm else None, "变更小节标题")

    # 7) CHANGELOG 首条
    p = root / "CHANGELOG.md"
    txt = _read(p) if p.is_file() else ""
    mm = re.search(r"^##\s*(\d+\.\d+\.\d+)", txt, re.M)
    add("CHANGELOG.md 首条", mm.group(1) if mm else None, "最新一条变更记录的版本")

    # 8) 仓库 README：标题 + 下载链接里的 tag + zip 名（三处共享同一个号）
    #    注意仓库根可能放的是「项目索引 README」（不带版本号标题），那是工程目录说明、
    #    不是发布首页。这种就按信息项处理、不算漂移——否则每次校验都会误报一条。
    cands = [root / "README.md", root.parent / "README.md"]
    readme = next((c for c in cands if c.is_file()), None)
    if readme is None:
        add("README.md", None, "仓库根找不到 README.md")
    else:
        txt = _read(readme)
        # 判别依据只看 H1 本身：仓库首页是「# 文稿台（WengaoTai）vX.Y.Z」，
        # 项目索引是「# 文稿台 · 项目目录」。不能拿全文里有没有 "WengaoTai" 判——
        # 索引 README 的表格里就写着 WengaoTai-4.1.9-win64.zip，会误判成首页。
        h1 = ""
        for line in txt.splitlines():
            if line.startswith("# "):
                h1 = line
                break
        is_release_readme = "WengaoTai" in h1 or "WengaoTai" in readme.name
        mm = re.search(r"v(\d+\.\d+\.\d+)", h1)
        if is_release_readme:
            add("%s 标题" % readme.name, mm.group(1) if mm else None, "仓库首页标题版本")
        else:
            out.append({"where": "%s 标题" % readme.name, "expect": "—", "got": h1 or "无 H1",
                        "ok": True, "note": "项目索引 README（非发布首页），标题不带版本号，跳过"})
        tags = [m2.group(1) for m2 in re.finditer(r"/releases/tag/v(\d+\.\d+\.\d+)", txt)]
        for t in tags:
            add("%s Release 标签" % readme.name, t, "下载链接指向的 tag")
        for m2 in re.finditer(r"WengaoTai-(\d+\.\d+\.\d+)-win64\.zip", txt):
            add("%s 资产名" % readme.name, m2.group(1), "下载链接里的 zip 名")
        if not tags and not re.search(r"WengaoTai-\d+\.\d+\.\d+-win64\.zip", txt):
            out.append({"where": "%s 下载链接" % readme.name, "expect": "—", "got": "无",
                        "ok": True, "note": "该 README 不含 Release 下载链接，跳过"})

    return truth, out


def main(argv: list | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        rc = getattr(stream, "reconfigure", None)
        if rc is not None:
            try:
                rc(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass
    ap = argparse.ArgumentParser(description="校验全仓版本号是否与 main.VERSION 一致")
    ap.add_argument("--root", default=None, help="仓库根（默认按本文件位置推）")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    args = ap.parse_args(argv)

    if args.root:
        root = Path(args.root).resolve()
    else:
        root = Path(__file__).resolve().parents[2]  # release/tools/ → 仓库根
    if not (root / SOURCE_REL).is_file():
        print("找不到真相源 %s（root=%s）" % (SOURCE_REL, root), file=sys.stderr)
        return 2

    truth, rows = collect(root)
    if truth is None:
        print("真相源 %s 里没有 VERSION 赋值" % SOURCE_REL, file=sys.stderr)
        return 2

    bad = [r for r in rows if not r["ok"]]
    if args.json:
        print(json.dumps({"truth": truth, "source": SOURCE_REL, "rows": rows,
                          "ok": not bad}, ensure_ascii=False, indent=2))
        return 0 if not bad else 1

    print("真相源：%s  VERSION = %r" % (SOURCE_REL, truth))
    print("%-46s %-12s %-12s %s" % ("位置", "期望", "实际", "结果"))
    for r in rows:
        print("%-46s %-12s %-12s %s" % (r["where"], r["expect"], r["got"] or "<缺>",
                                        "✓" if r["ok"] else "✗"))
    print()
    if bad:
        print("✗ %d 处与真相源不一致：" % len(bad))
        for r in bad:
            print("  · %s（期望 %s，实际 %s）%s"
                  % (r["where"], r["expect"], r["got"] or "<缺>", ("；" + r["note"]) if r["note"] else ""))
        print("\n改法：python tools/bump_version.py %s（会同步可自动改的那几处），"
              "其余按提示手改后重跑本脚本。" % truth)
        return 1
    print("✓ %d 处版本号全部一致" % len(rows))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
