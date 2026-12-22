# -*- coding: utf-8 -*-
"""批次 13 / REQ-13：校验补项 + 判据跟规则走。

跑法：cd 回归 && python test_checks13.py
"""
import os
import sys
import shutil
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))

import docx                              # noqa: E402
from docx.oxml.ns import qn              # noqa: E402
from docx.oxml import OxmlElement        # noqa: E402

from wengao.check import gw_check as C                     # noqa: E402
from wengao.doc import gw_rules as R                     # noqa: E402

FAILS = []


def ok(name, cond, note=""):
    print("  %s %s%s" % ("✓" if cond else "✗", name, ("（%s）" % note) if note else ""))
    if not cond:
        FAILS.append(name + ("（%s）" % note if note else ""))


def top_line(p, sz=6):
    """给段落加一条上边框线（版记第一条线）"""
    pPr = p._p.get_or_add_pPr()
    bdr = OxmlElement("w:pBdr")
    el = OxmlElement("w:top")
    el.set(qn("w:val"), "single")
    el.set(qn("w:sz"), str(sz))
    el.set(qn("w:space"), "1")
    el.set(qn("w:color"), "000000")
    bdr.append(el)
    pPr.append(bdr)


def build(path, date="2026年12月05日", tail="抄送：市财政局",
          note="（联系人：张三，电话 12345678）"):
    doc = docx.Document()
    doc.add_paragraph("关于加强公文格式管理的通知")
    doc.add_paragraph("各区人民政府：")
    doc.add_paragraph("为进一步规范公文格式，现就有关事项通知如下。")
    doc.add_paragraph("深圳市人民政府办公厅")
    doc.add_paragraph(date)
    if note:
        doc.add_paragraph(note)
    if tail:
        p = doc.add_paragraph(tail)
        top_line(p)
    doc.add_paragraph("深圳市人民政府办公厅\t2026年12月15日")
    doc.save(path)


def titles(rep):
    return [i["title"] for i in rep.items]


def find(rep, title):
    for i in rep.items:
        if i["title"] == title:
            return i
    return None


def main():
    tmp = tempfile.mkdtemp(prefix="gw13_")
    try:
        good = os.path.join(tmp, "ok.docx")
        build(good, date="2026年12月5日", tail="抄送：市财政局。")
        bad = os.path.join(tmp, "bad.docx")
        build(bad, date="2026年12月05日", tail="抄送：市财政局", note="联系人：张三")
        no_note = os.path.join(tmp, "no_note.docx")
        build(no_note, note="")

        rep = C.check_docx(good, preset_key="gb9704")
        ok("合规稿没有「日期编了虚位」", "日期编了虚位" not in titles(rep), str(titles(rep)[:8]))
        ok("合规稿没有「抄送行末尾缺句号」", "抄送行末尾缺句号" not in titles(rep))
        ok("合规稿没有「附注没加圆括号」", "附注没加圆括号" not in titles(rep))

        rep = C.check_docx(bad, preset_key="gb9704")
        t = titles(rep)
        ok("虚位日期被判出", "日期编了虚位" in t, str(t))
        it = find(rep, "日期编了虚位")
        ok("提示里带上原日期", it is not None and "2026年12月05日" in it["detail"],
           it["detail"] if it else "")
        ok("抄送缺句号被判出", "抄送行末尾缺句号" in t)
        it = find(rep, "抄送行末尾缺句号")
        ok("提示里给出段号", it is not None and "第" in it["detail"], it["detail"] if it else "")
        ok("附注缺圆括号被判出", "附注没加圆括号" in t)

        rep = C.check_docx(no_note, preset_key="gb9704")
        ok("没有附注时不误报", "附注没加圆括号" not in titles(rep))

        # 规则一改，提示跟着变：每页行数
        old = R.CHECK.get("每页行数")
        try:
            R.CHECK["每页行数"] = 25
            rep = C.check_docx(good, preset_key="gb9704")
            hit = [i for i in rep.items if "每页" in i["title"]]
            ok("每页行数改规则后提示跟进",
               any("25" in (i["title"] + i["detail"] + i["fix"]) for i in hit),
               "；".join(i["title"] + "｜" + i["detail"] + "｜" + i["fix"] for i in hit))
        finally:
            R.CHECK["每页行数"] = old

        # 规则一改，提示跟着变：版记线粗
        cfg = dict(C.check_docx(bad, preset_key="gb9704").cfg)
        cfg["版记"] = dict(cfg.get("版记") or {})
        cfg["版记"]["线粗_八分之一磅"] = 12
        rep = C.check_docx(bad, cfg=cfg, preset_key="gb9704")
        it = find(rep, "上线粗细不符")
        ok("版记线粗改规则后提示跟进",
           it is not None and "12" in it["detail"], it["detail"] if it else "缺这条")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("\n结果：%s" % ("全部通过" if not FAILS else
                        "失败 %d 项：\n  %s" % (len(FAILS), "\n  ".join(FAILS))))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
