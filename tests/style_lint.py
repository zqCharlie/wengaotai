# -*- coding: utf-8 -*-
r"""防回归闸门：界面代码里不许出现写死的颜色、阴影、时长。

允许写死的只有一处：`src\gw_tokens.py`（令牌本身）。文档区的红色（红头、分隔线）
属于 docx 内容，不在界面范围内，所以 gw_engine.py / gw_check.py / gw_rules.py 不扫。
gw_paint.py 是离线预览的纸面绘制（黑字、白纸、灰虚线分节线），颜色对应
gw_tokens.DOC_* 内容色，同样不在主题范围内，故跳过。

放行标准（迭代18 质检 Q4）：
  - 默认：命中数不得高于 `style_lint_baseline.json` 里的数值（棘轮，只许降不许升）；
  - `--strict`：一处命中即失败（清完历史欠账后切换到这档）；
  - `--count`：只报数量，始终退出码 0（看进度用）。

用法：
    python style_lint.py            # 对照基线
    python style_lint.py --strict   # 零容忍
    python style_lint.py --count    # 只报数量
"""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(os.path.dirname(HERE), "src")
基线文件 = os.path.join(HERE, "style_lint_baseline.json")
跳过 = {"gw_tokens.py", "gw_engine.py", "gw_check.py", "gw_rules.py", "gw_paint.py"}

规则 = [
    ("十六进制颜色", re.compile(r"#[0-9A-Fa-f]{6}\b")),
    ("rgb/rgba", re.compile(r"\brgba?\s*\(")),
    ("写死的圆角", re.compile(r"\bradius\s*=\s*\d")),
    ("写死的阴影", re.compile(r"\bshadow\s*=")),
    ("写死的时长", re.compile(r"\bduration\s*=\s*\d+")),
]


def _源文件():
    """列出要扫的界面源码。

    v4.1.9 分包后模块在 src/wengao/<层>/ 下，只 listdir(src) 会只剩 main.py——
    扫了个空，然后报告「0 处硬编码」并把基线下调成 {}。这种绿比红危险得多，
    所以这里递归走整个 src/，按文件名过滤。
    """
    out = []
    for dirpath, dirnames, filenames in os.walk(SRC):
        dirnames[:] = sorted(d for d in dirnames if d != "__pycache__")
        for name in sorted(filenames):
            if not name.endswith(".py") or name in 跳过:
                continue
            rel = os.path.relpath(os.path.join(dirpath, name), SRC).replace(os.sep, "/")
            out.append((rel, os.path.join(dirpath, name)))
    return out


def 扫():
    命中 = []
    files = _源文件()
    if not files:
        raise SystemExit("style_lint 没扫到任何源码（SRC=%s），扫描路径可能写错了" % SRC)
    for rel, path in files:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            for i, line in enumerate(f, start=1):
                if line.lstrip().startswith("#"):
                    continue
                for label, rx in 规则:
                    for m in rx.finditer(line):
                        命中.append((rel, i, label, m.group(0), line.strip()[:88]))
    return 命中


def main():
    hits = 扫()
    只数 = "--count" in sys.argv
    严格 = "--strict" in sys.argv
    if 只数:
        from collections import Counter
        c = Counter(h[0] for h in hits)
        print("界面代码里的硬编码：%d 处" % len(hits))
        for name, n in c.most_common():
            print("  %-14s %d" % (name, n))
        return 0

    from collections import Counter
    c = Counter(h[0] for h in hits)

    if 严格:
        if not hits:
            print("干净：界面代码里没有写死的颜色/阴影/时长。")
            return 0
        print("发现 %d 处硬编码（应改走 gw_tokens）：" % len(hits))
        for name, line, label, found, src in hits:
            print("  %s:%d  [%s] %s\n      %s" % (name, line, label, found, src))
        return 1

    # 棘轮：对照基线，只许降不许升
    基线 = {}
    if os.path.exists(基线文件):
        with open(基线文件, "r", encoding="utf-8") as f:
            基线 = json.load(f)
    if not 基线:
        # 首次接入：把当前命中写成基线，后续不许再涨
        基线 = dict(c)
        os.makedirs(os.path.dirname(基线文件), exist_ok=True)
        with open(基线文件, "w", encoding="utf-8") as f:
            json.dump(基线, f, ensure_ascii=False, indent=1)
        print("已写入初始基线 %s（%d 处）：后续只许降不许升。" % (基线文件, len(hits)))
        return 0

    超标 = []
    for name, n in sorted(c.items()):
        允许 = int(基线.get(name, 0))
        if n > 允许:
            超标.append("%s：%d 处 > 基线 %d" % (name, n, 允许))
    新增文件 = [n for n in c if n not in 基线]
    for n in 新增文件:
        超标.append("%s：%d 处（基线里没有这个文件，应改走 gw_tokens）" % (n, c[n]))

    if 超标:
        print("硬编码超过基线，按下面的条目改回 gw_tokens：")
        for line in 超标:
            print("  " + line)
        print("（明细：python style_lint.py --strict）")
        return 1

    合计 = sum(c.values())
    基线合计 = sum(int(v) for v in 基线.values())
    if 合计 < 基线合计:
        # 允许把基线往下调，避免下次误报
        with open(基线文件, "w", encoding="utf-8") as f:
            json.dump(dict(c), f, ensure_ascii=False, indent=1)
        print("通过：硬编码 %d 处（基线 %d，已下调基线）。" % (合计, 基线合计))
    else:
        print("通过：硬编码 %d 处 ≤ 基线 %d。" % (合计, 基线合计))
    for name, n in c.most_common():
        print("  %-14s %d / %d" % (name, n, int(基线.get(name, 0))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
