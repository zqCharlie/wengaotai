# -*- coding: utf-8 -*-
"""确规则外置真的生效：改规则文件里的数，产物的属性必须跟着变。

这条测试不比对 docx，直接读内存里的段落/节属性。跑法：
    cd 回归 && python test_rules_wired.py
四项都过才打印 OK；任何一项不过退出码 1。
"""

import copy
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "src"))

from docx import Document                       # noqa: E402
from docx.enum.text import WD_ALIGN_PARAGRAPH   # noqa: E402
from docx.oxml.ns import qn                     # noqa: E402

from wengao.doc import gw_engine as E                           # noqa: E402
from wengao.doc import gw_rules as R                            # noqa: E402
from wengao.infra import gw_config as C                           # noqa: E402
from wengao.check import gw_check as K                            # noqa: E402

FAILS = []


class _P(object):
    """假段落：gw_parse 只用到 .text"""

    def __init__(self, text):
        self.text = text


def ok(name, got, want, tol=0.01):
    good = abs(float(got) - float(want)) <= tol
    print("  %s %s：%s（规则 %s）" % ("✓" if good else "✗", name, got, want))
    if not good:
        FAILS.append(name)


def eqs(name, got, want):
    good = got == want
    print("  %s %s：%s（应为 %s）" % ("✓" if good else "✗", name, got, want))
    if not good:
        FAILS.append(name)


def main():
    print("规则文件：%s" % C.PATH)
    base = copy.deepcopy(E.PRESETS["gb9704"])

    # 1 行距：把固定行距改成 31 磅，段落行距应跟着变
    cfg = copy.deepcopy(base)
    cfg["line_value"] = 31
    doc = Document()
    p = doc.add_paragraph("测试")
    E.set_para(p, cfg, 0, 0, WD_ALIGN_PARAGRAPH.LEFT)
    ok("正文固定行距", p.paragraph_format.line_spacing.pt, 31)

    # 2 页面：纸张、页边距、页眉距都改成非默认值
    cfg = copy.deepcopy(base)
    cfg["paper_w_mm"], cfg["paper_h_mm"] = 215, 305
    cfg["margins_mm"] = {"top": 40, "bottom": 33, "left": 30, "right": 25}
    cfg["header_mm"], cfg["footer_mm"] = 18, 22
    doc = Document()
    sec = doc.sections[0]
    E.setup_section(sec, cfg)
    ok("纸张宽", sec.page_width.mm, 215)
    ok("纸张高", sec.page_height.mm, 305)
    ok("上边距", sec.top_margin.mm, 40)
    ok("下边距", sec.bottom_margin.mm, 33)
    ok("左边界", sec.left_margin.mm, 30)
    ok("右边界", sec.right_margin.mm, 25)
    ok("页眉距", sec.header_distance.mm, 18)
    ok("页脚距", sec.footer_distance.mm, 22)

    # 3 版头：红线粗细、五角星行距、上留白都来自规则
    cfg = copy.deepcopy(base)
    cfg["header"] = {"enabled": True, "org": "某某市人民政府", "wen": "某政发〔2026〕1号",
                     "star": True, "pad_top_mm": None}
    cfg["版头"] = copy.deepcopy(base["版头"])
    cfg["版头"]["红线粗_八分之一磅"] = 8
    cfg["版头"]["五角星行距_磅"] = 13
    cfg["版头"]["上留白_mm"] = 42
    doc = Document()
    fonts = E.installed_fonts()
    made = E.build_header(doc, cfg, fonts, log=lambda *a: None)
    szs = [int(el.get(qn("w:sz"))) for el in doc.element.body.iter(qn("w:bottom"))]
    ok("红线粗（八分之一磅）", max(szs or [0]), 8)
    star_p = [p for p in doc.paragraphs if "★" in p.text]
    ok("五角星行距", star_p[0].paragraph_format.line_spacing.pt if star_p else -1, 13)
    pads = [p.paragraph_format.space_before.pt for p in doc.paragraphs[:6]
            if p.paragraph_format.space_before is not None]
    ok("机关标志上留白（磅）", max(pads or [0]), 42 * 72 / 25.4, tol=0.5)
    print("  （版头共生成 %s 段）" % made)

    # 4 校验判据：改容差与每页行数，_tol() 应即时反映
    saved = R.CHECK
    R.CHECK = dict(saved, 页边距容差_mm=1.5, 字号容差_磅=0.8, 每页行数=26)
    t = K._tol()
    ok("页边距容差", t[0], 1.5)
    ok("字号容差", t[1], 0.8)
    ok("每页行数", t[4], 26)
    R.CHECK = saved

    # 5 识别阈值：把「标题短句字数」压到 5，原本算一级标题的句子应退回正文
    from wengao.doc import gw_parse as P
    saved_head = C.IDENT["标题短句字数"]
    try:
        cfg = copy.deepcopy(base)
        ctx = P.build_context([_P("关于某事的通知"), _P("各有关单位："), _P("一、总体要求")])
        eqs("标题短句（默认 42 字内）", P.classify(2, "一、总体要求", ctx, None, cfg), "h1")
        C.IDENT["标题短句字数"] = 5
        eqs("标题短句（压到 5 字）", P.classify(2, "一、总体要求", ctx, None, cfg), "body")
        # 阈值收窄后，短行也不再算附件说明
        C.IDENT["短行字数"] = 5
        eqs("附件说明（短行压到 5 字）",
            P.classify(0, "附件：任务分工表",
                       {"title_idx": None, "title_cont": set(), "zhu_idx": None, "sign_idx": {}},
                       None, cfg), "body")
    finally:
        C.IDENT["标题短句字数"] = saved_head
        C.IDENT["短行字数"] = C.FACTORY["识别"]["短行字数"]

    print("\n结果：%s" % ("全部通过" if not FAILS else "失败 %d 项：%s" % (len(FAILS), "、".join(FAILS))))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
