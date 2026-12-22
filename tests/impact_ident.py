# -*- coding: utf-8 -*-
"""识别阈值改动的影响面：同一份稿子，按两套阈值各排一遍，逐段比差异。

用来看清「把『标题可带句末标点』打开」到底动了哪些段，而不是只看一个总差异数。
跑法：cd 回归 && python impact_ident.py
"""

import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))

from docx import Document          # noqa: E402

from wengao.doc import gw_engine as E              # noqa: E402
from wengao.infra import gw_config as CFG            # noqa: E402
from wengao.doc import gw_rules as R               # noqa: E402

SAMPLE_DIR = os.path.join(ROOT, "tests", "样稿")


def para_sig(p):
    """一段的排版指纹：谁、什么字体、多大、缩进多少、行距多少"""
    r = p.runs[0] if p.runs else None
    return (
        (p.text or "").strip()[:40],
        (r.font.name if r is not None else None),
        round(float(r.font.size.pt), 1) if (r is not None and r.font.size) else None,
        bool(r.font.bold) if r is not None else None,
        round(p.paragraph_format.first_line_indent.mm, 1) if p.paragraph_format.first_line_indent else None,
        str(p.alignment),
    )


def format_once(src, cfg, outdir, tag):
    dst = os.path.join(outdir, tag + "-" + os.path.basename(src))
    E.format_docx(src, dst, cfg, log=lambda *a: None)
    doc = Document(dst)
    return [para_sig(p) for p in doc.paragraphs]


def main():
    if not os.path.isdir(SAMPLE_DIR):
        print("没有 示例 目录")
        return 1
    rules = R.effective()
    cfg = rules["标准"]["gb9704"]
    cfg = E.PRESETS["gb9704"]
    tmp = tempfile.mkdtemp(prefix="gw_impact_")
    total = 0
    try:
        for name in sorted(os.listdir(SAMPLE_DIR)):
            if not name.lower().endswith(".docx") or name.startswith("~$"):
                continue
            src = os.path.join(SAMPLE_DIR, name)
            CFG.IDENT["标题可带句末标点"] = False
            old = format_once(src, cfg, tmp, "old")
            CFG.IDENT["标题可带句末标点"] = True
            new = format_once(src, cfg, tmp, "new")
            changed = [(i, a, b) for i, (a, b) in enumerate(zip(old, new)) if a != b]
            if not changed:
                print("%-28s 无变化" % name)
                continue
            total += len(changed)
            print("%-28s %d 段变化" % (name, len(changed)))
            for i, a, b in changed:
                print("    第 %d 段「%s」" % (i + 1, a[0][:30] or "（空段）"))
                print("      改前：字体 %s / %s 磅 / 粗体 %s / 缩进 %s" % (a[1], a[2], a[3], a[4]))
                print("      改后：字体 %s / %s 磅 / 粗体 %s / 缩进 %s" % (b[1], b[2], b[3], b[4]))
    finally:
        CFG.IDENT["标题可带句末标点"] = False
        shutil.rmtree(tmp, ignore_errors=True)
    print("\n合计 %d 段受影响" % total)
    return 0


if __name__ == "__main__":
    sys.exit(main())
