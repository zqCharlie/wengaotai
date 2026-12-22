# -*- coding: utf-8 -*-
"""批次 09 的测试：附注 / 附件起页 / 标题梯形回行。

跑法：cd 回归 && python test_elements.py
"""
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(os.path.dirname(HERE), "src")
sys.path.insert(0, SRC)

from docx import Document                       # noqa: E402
from wengao.doc import gw_engine as E                           # noqa: E402
from wengao.doc import gw_rules as R                            # noqa: E402

FAILS = []
OUT = os.path.join(tempfile.gettempdir(), "gw_elements_test")


def eq(name, got, want):
    ok = got == want
    print("  %s %s：%r" % ("✓" if ok else "✗", name, got))
    if not ok:
        FAILS.append("%s（得到 %r，应为 %r）" % (name, got, want))


def approx(name, got, want, tol=0.05):
    ok = got is not None and abs(float(got) - float(want)) <= tol
    print("  %s %s：%r" % ("✓" if ok else "✗", name, got))
    if not ok:
        FAILS.append("%s（得到 %r，应为 %r）" % (name, got, want))


def _fmt(src, name):
    os.makedirs(OUT, exist_ok=True)
    dst = os.path.join(OUT, name)
    cfg = dict(E.PRESETS["gb9704"])
    E.format_docx(src, dst, cfg, log=lambda *a: None)
    return Document(dst), cfg


def test_note_and_attachment():
    src = os.path.join(HERE, "样稿", "11-带附注与附件正文.docx")
    doc, cfg = _fmt(src, "11.docx")
    ps = doc.paragraphs
    texts = [p.text.strip() for p in ps]

    i_note = texts.index("（此件公开发布）")
    p = ps[i_note]
    ind = p._p.find(".//{http://schemas.openxmlformats.org/wordprocessingml/2006/main}ind")
    eq("附注左空 2 字", ind.get(
        "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}leftChars"), "200")
    run = p.runs[0]
    approx("附注字号 跟随正文（16 磅）", run.font.size.pt, cfg["size_body"])
    eq("附注文字原样带括号", p.text.strip(), "（此件公开发布）")
    approx("附注紧接日期不空行", p.paragraph_format.space_before.pt, 0.0, 0.1)

    i_ap = texts.index("附件")
    eq("附件页首标识另起一页",
       bool(ps[i_ap].paragraph_format.page_break_before), True)
    title = ps[i_ap + 1]
    eq("附件标题居中", int(title.alignment), 1)
    approx("附件标题字号 22", title.runs[0].font.size.pt, cfg["size_title"])

    # 附件正文里的段落仍是普通正文（首行缩进 2 字）
    body = ps[i_ap + 2]
    eq("附件正文按正文排", body.text.strip(), "一、工作目标")

    # 附注出现在成文日期之后
    i_date = [k for k, t in enumerate(texts) if t.endswith("2026年12月14日")][-1]
    eq("附注在日期之后", i_note > i_date, True)


def test_title_wrap():
    src = os.path.join(HERE, "样稿", "04-超长标题.docx")
    doc, cfg = _fmt(src, "04.docx")
    p = doc.paragraphs[0]
    raw = Document(src).paragraphs[0].text.strip()
    joined = p.text.strip()
    eq("标题文字一字不改", joined.replace("\n", ""), raw.replace("\n", ""))

    brs = p._p.findall(".//{http://schemas.openxmlformats.org/wordprocessingml/2006/main}br")
    eq("标题插了软换行", len(brs) >= 1, True)

    # 用同一套算法复算行数，检查逐行递减、末行不少于首行一半
    lines = E.title_lines(raw, cfg)
    eq("算出多行", len(lines) >= 2, True)
    eq("行数逐行递减", all(len(lines[i]) > len(lines[i + 1]) for i in range(len(lines) - 1)), True)
    eq("末行不少于首行一半", len(lines[-1]) * 2 >= len(lines[0]), True)


def test_title_short_untouched():
    """短标题（21 字以内按版心算）不该被拆"""
    src = os.path.join(HERE, "样稿", "05-带表格.docx")
    doc, _ = _fmt(src, "05.docx")
    p = doc.paragraphs[0]
    brs = p._p.findall(".//{http://schemas.openxmlformats.org/wordprocessingml/2006/main}br")
    eq("短标题不插换行", len(brs), 0)


def test_ascii_not_split():
    cfg = dict(E.PRESETS["gb9704"])
    text = "关于2026年度GB/T标准化工作考核结果的通报"
    lines = E.title_lines(text, cfg)
    eq("拼回去等于原文", "".join(lines), text)
    for a, b in zip(lines, lines[1:]):
        eq("断点不在西文串中间(%s|%s)" % (a[-3:], b[:3]),
           bool(E._ascii(a[-1]) and E._ascii(b[0])), False)


def test_rule_switch():
    """规则里关掉就不回行"""
    cfg = dict(E.PRESETS["gb9704"])
    cfg = {**cfg, "要素": {**cfg["要素"],
                           "标题回行": dict(cfg["要素"]["标题回行"], 启用=False)}}
    txt = "关于印发《关于进一步加强全市固定资产投资项目全生命周期管理服务工作的若干措施（试行）》的通知"
    eq("关掉后不回行", E.title_lines(txt, cfg), None)
    cfg2 = {**cfg, "要素": {**cfg["要素"],
                            "标题回行": dict(cfg["要素"]["标题回行"], 启用=True, 每行最多_字=12)}}
    lines = E.title_lines(txt, cfg2)
    eq("钉死每行 12 字", len(lines[0]) <= 12, True)


def main():
    print("== 附注与附件")
    test_note_and_attachment()
    print("== 标题回行")
    test_title_wrap()
    print("== 短标题不动")
    test_title_short_untouched()
    print("== 西文不劈开")
    test_ascii_not_split()
    print("== 规则开关")
    test_rule_switch()
    print("\n结果：%s" % ("全部通过" if not FAILS else
                        "失败 %d 项：\n  %s" % (len(FAILS), "\n  ".join(FAILS))))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
