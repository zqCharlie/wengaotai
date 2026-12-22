# -*- coding: utf-8 -*-
"""批次 10 的测试：结构列表（outline）与改判（overrides）。

跑法：cd 回归 && python test_outline.py
"""
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(os.path.dirname(HERE), "src")
sys.path.insert(0, SRC)

from docx import Document                       # noqa: E402
from wengao.doc import gw_engine as E                           # noqa: E402

FAILS = []
OUT = os.path.join(tempfile.gettempdir(), "gw_outline_test")
SAMPLE = os.path.join(HERE, "样稿", "07-无结构纯文本.docx")


def eq(name, got, want):
    ok = got == want
    print("  %s %s：%r" % ("✓" if ok else "✗", name, got))
    if not ok:
        FAILS.append("%s（得到 %r，应为 %r）" % (name, got, want))


def cfg():
    return dict(E.PRESETS["gb9704"])


def test_outline():
    rows = E.outline(SAMPLE, cfg(), log=lambda *a: None)
    eq("段数", len(rows), 9)
    eq("首段是标题", rows[0]["kind"], "title")
    eq("「各位同事」被判成标题续行", rows[1]["kind"], "title_cont")
    eq("末段是成文日期", rows[-1]["kind"], "date")
    eq("默认没有改判", any(r["fixed"] for r in rows), False)
    eq("序号从 0 起且连续", [r["i"] for r in rows], list(range(len(rows))))


def test_override_outline():
    rows = E.outline(SAMPLE, cfg(), log=lambda *a: None, overrides={1: "zhusong"})
    eq("改判生效", rows[1]["kind"], "zhusong")
    eq("标成已改", rows[1]["fixed"], True)
    eq("其他段不动", rows[2]["kind"], "body")


def _fmt(overrides, name):
    os.makedirs(OUT, exist_ok=True)
    dst = os.path.join(OUT, name)
    E.format_docx(SAMPLE, dst, cfg(), log=lambda *a: None, overrides=overrides)
    return Document(dst)


def test_override_output():
    doc = _fmt({1: "zhusong"}, "改判-主送.docx")
    p = doc.paragraphs[1]
    eq("改判段文字不变", p.text.strip(), "各位同事")
    eq("改判成主送：左对齐", int(p.alignment), 0)
    ind = p._p.find(".//{http://schemas.openxmlformats.org/wordprocessingml/2006/main}ind")
    eq("改判成主送：首行不缩进（无 firstLineChars）",
       ind.get("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}firstLineChars"), None)

    # 同一段不改判时是标题续行：居中、二号字
    doc2 = _fmt({}, "不改判.docx")
    p2 = doc2.paragraphs[1]
    eq("不改判：居中", int(p2.alignment), 1)
    eq("不改判：二号字", round(p2.runs[0].font.size.pt), 22)


def test_text_fingerprint():
    """改判只改格式，一个字都不能变"""
    src = [p.text.strip() for p in Document(SAMPLE).paragraphs if p.text.strip()]
    for ov, name in (({}, "指纹-自动.docx"), ({1: "zhusong"}, "指纹-改判.docx")):
        out = [p.text.strip() for p in _fmt(ov, name).paragraphs if p.text.strip()]
        eq("文字指纹一致（%s）" % name, out, src)


def test_reclass_any_kind():
    """任意一段改成正文，应当按正文排（首行缩进 2 字、两端对齐）"""
    doc = _fmt({0: "body"}, "改判-正文.docx")
    p = doc.paragraphs[0]
    ind = p._p.find(".//{http://schemas.openxmlformats.org/wordprocessingml/2006/main}ind")
    eq("标题改正文：首行缩进 2 字", ind.get(
        "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}firstLineChars"), "200")
    eq("标题改正文：两端对齐", int(p.alignment), 3)


def main():
    print("== 结构列表")
    test_outline()
    print("== 改判（结构层）")
    test_override_outline()
    print("== 改判（产物层）")
    test_override_output()
    print("== 文字指纹")
    test_text_fingerprint()
    print("== 任意段改正文")
    test_reclass_any_kind()
    print("\n结果：%s" % ("全部通过" if not FAILS else
                        "失败 %d 项：\n  %s" % (len(FAILS), "\n  ".join(FAILS))))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
