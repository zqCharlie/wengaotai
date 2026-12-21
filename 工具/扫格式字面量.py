# -*- coding: utf-8 -*-
"""扫源码里的格式字面量。

规则：`Mm(...)` / `Pt(...)` 括号里直接写死的、大于 1 的数字都算违规——
纸张、页边距、字号、行距这类数只能来自 规则\\出厂规则.json。
0 和 1 放行：那是「零间距」「单倍行距」这类结构值，不是格式量。

用法：
    python 工具\\扫格式字面量.py            # 扫 src
    python 工具\\扫格式字面量.py 路径 ...    # 扫指定文件或目录
有命中时退出码 1。
"""

import io
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PAT = re.compile(r"\b(Mm|Pt)\(\s*([0-9]+(?:\.[0-9]+)?)\s*\)")
ALLOW = (0.0, 1.0)


def files_of(paths):
    out = []
    for p in paths:
        if os.path.isdir(p):
            for name in sorted(os.listdir(p)):
                if name.endswith(".py"):
                    out.append(os.path.join(p, name))
        elif os.path.isfile(p):
            out.append(p)
    return out


def main(argv):
    paths = argv[1:] or [os.path.join(ROOT, "src")]
    hits = []
    for path in files_of(paths):
        with io.open(path, "r", encoding="utf-8") as f:
            for no, line in enumerate(f, 1):
                if line.lstrip().startswith("#"):
                    continue
                for m in PAT.finditer(line):
                    val = float(m.group(2))
                    if val in ALLOW:
                        continue
                    hits.append((os.path.relpath(path, ROOT), no, m.group(1), val, line.strip()))
    if not hits:
        print("格式字面量扫描：0 命中（%d 个文件）" % len(files_of(paths)))
        return 0
    print("格式字面量扫描：%d 处命中，应改为读规则" % len(hits))
    for rel, no, fn, val, line in hits:
        print("  %s:%d  %s(%g)  %s" % (rel, no, fn, val, line[:90]))
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
