# -*- coding: utf-8 -*-
"""版记的结构测试：不开 Word，直接看生成的段落和边框。

版记是新加的功能，没有基线可比，所以用断言把结构钉住：
两条线在哪、线多粗、抄送与印发日期怎么排、字号字号对不对。

跑法：cd 回归 && python test_tail.py
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "src"))

from docx import Document          # noqa: E402
from docx.oxml.ns import qn        # noqa: E402

from wengao.doc import gw_engine as E              # noqa: E402

FAILS = []


def eq(name, got, want):
    good = got == want
    print("  %s %s：%r" % ("✓" if good else "✗", name, got))
    if not good:
        FAILS.append("%s（得到 %r，应为 %r）" % (name, got, want))


def borders(p):
    """段落的上/下边框：(有无上线, 线粗, 有无下线, 线粗)"""
    pPr = p._p.find(qn("w:pPr"))
    if pPr is None:
        return (False, None, False, None)
    bdr = pPr.find(qn("w:pBdr"))
    if bdr is None:
        return (False, None, False, None)

    def sz_of(tag):
        el = bdr.find(qn(tag))
        return (el is not None, int(el.get(qn("w:sz"))) if el is not None else None)

    top, tsz = sz_of("w:top")
    bot, bsz = sz_of("w:bottom")
    return (top, tsz, bot, bsz)


def cfg_with(**kw):
    cfg = dict(E.PRESETS["gb9704"])
    bj = dict(cfg["版记"])
    bj.update(kw)
    cfg["版记"] = bj
    return cfg


def main():
    fonts = E.installed_fonts()

    # 1 默认关闭：什么都不加
    doc = Document()
    doc.add_paragraph("正文")
    n = E.build_tail(doc, cfg_with(), fonts, log=lambda *a: None)
    eq("默认不生成版记", (n, len(doc.paragraphs)), (0, 1))

    # 2 抄送 + 印发机关 + 日期：两段、上线在抄送、下线在印发行
    doc = Document()
    doc.add_paragraph("正文")
    cfg = cfg_with(启用=True, 抄送="市委办公室，市人大常委会办公室",
                   印发机关="XX集团有限公司办公室", 印发日期="2026年12月15日")
    n = E.build_tail(doc, cfg, fonts, log=lambda *a: None)
    eq("生成两段", (n, len(doc.paragraphs)), (2, 3))
    p1, p2 = doc.paragraphs[-2], doc.paragraphs[-1]
    eq("抄送段文字", p1.text, "抄送：市委办公室，市人大常委会办公室")
    eq("抄送段上线", borders(p1), (True, 6, False, None))
    eq("印发段下线", borders(p2), (False, None, True, 6))
    eq("印发行文字", p2.text.replace("\t", "|"), "XX集团有限公司办公室|2026年12月15日")
    eq("字号（磅）", p1.runs[0].font.size.pt, 14)
    rpr = p1.runs[0]._r.find(qn("w:rPr"))
    ea = rpr.find(qn("w:rFonts")).get(qn("w:eastAsia")) if rpr is not None else None
    eq("中文字体", ea, E.pick_font(cfg["font_body"], fonts))
    eq("日期右对齐制表位", len(p2.paragraph_format.tab_stops), 1)

    # 3 只有印发机关和日期：一段，上下各一条线
    doc = Document()
    doc.add_paragraph("正文")
    n = E.build_tail(doc, cfg_with(启用=True, 印发机关="XX集团有限公司办公室",
                                   印发日期="2026年12月15日"), fonts, log=lambda *a: None)
    p = doc.paragraphs[-1]
    eq("只有印发段：一段", n, 1)
    eq("上下都有线", borders(p), (True, 6, True, 6))

    # 4 只有抄送：一段，只有上线
    doc = Document()
    doc.add_paragraph("正文")
    n = E.build_tail(doc, cfg_with(启用=True, 抄送="市委办公室"), fonts, log=lambda *a: None)
    eq("只有抄送：一段", n, 1)
    eq("只有上线", borders(doc.paragraphs[-1]), (True, 6, False, None))

    # 5 打开了但内容全空：不生成，免得多两条线
    doc = Document()
    doc.add_paragraph("正文")
    n = E.build_tail(doc, cfg_with(启用=True), fonts, log=lambda *a: None)
    eq("空内容不生成", n, 0)

    # 6 线粗细与字号可调
    doc = Document()
    doc.add_paragraph("正文")
    n = E.build_tail(doc, cfg_with(启用=True, 抄送="某单位", 线粗_八分之一磅=8, 字号_磅=12),
                     fonts, log=lambda *a: None)
    eq("线粗 8", borders(doc.paragraphs[-1])[1], 8)
    eq("字号 12", doc.paragraphs[-1].runs[0].font.size.pt, 12)

    print("\n结果：%s" % ("全部通过" if not FAILS else "失败 %d 项：\n  %s" % (len(FAILS), "\n  ".join(FAILS))))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
