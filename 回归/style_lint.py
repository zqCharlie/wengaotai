# -*- coding: utf-8 -*-
r"""防回归闸门：界面代码里不许出现写死的颜色、阴影、时长。

允许写死的只有一处：`src\gw_tokens.py`（令牌本身）。文档区的红色（红头、分隔线）
属于 docx 内容，不在界面范围内，所以 gw_engine.py / gw_check.py / gw_rules.py 不扫。

用法：
    python style_lint.py            # 逐条列出，有残留退出码 1
    python style_lint.py --count    # 只报数量（迁移期间看进度用）
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(os.path.dirname(HERE), "src")
跳过 = {"gw_tokens.py", "gw_engine.py", "gw_check.py", "gw_rules.py"}

规则 = [
    ("十六进制颜色", re.compile(r"#[0-9A-Fa-f]{6}\b")),
    ("rgb/rgba", re.compile(r"\brgba?\s*\(")),
    ("写死的圆角", re.compile(r"\bradius\s*=\s*\d")),
    ("写死的阴影", re.compile(r"\bshadow\s*=")),
    ("写死的时长", re.compile(r"\bduration\s*=\s*\d+")),
]


def 扫():
    命中 = []
    for name in sorted(os.listdir(SRC)):
        if not name.endswith(".py") or name in 跳过:
            continue
        path = os.path.join(SRC, name)
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            for i, line in enumerate(f, start=1):
                if line.lstrip().startswith("#"):
                    continue
                for label, rx in 规则:
                    for m in rx.finditer(line):
                        命中.append((name, i, label, m.group(0), line.strip()[:88]))
    return 命中


def main():
    hits = 扫()
    只数 = "--count" in sys.argv
    if 只数:
        from collections import Counter
        c = Counter(h[0] for h in hits)
        print("界面代码里的硬编码：%d 处" % len(hits))
        for name, n in c.most_common():
            print("  %-14s %d" % (name, n))
        return 0 if not hits else 1
    if not hits:
        print("干净：界面代码里没有写死的颜色/阴影/时长。")
        return 0
    print("发现 %d 处硬编码（应改走 gw_tokens）：" % len(hits))
    for name, line, label, found, src in hits:
        print("  %s:%d  [%s] %s\n      %s" % (name, line, label, found, src))
    return 1


if __name__ == "__main__":
    sys.exit(main())
