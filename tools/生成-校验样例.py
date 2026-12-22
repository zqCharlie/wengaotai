# -*- coding: utf-8 -*-
"""生成「示例-校验补项.docx」并打印校验结果（批次 13 证据）"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))

import docx
from docx.oxml.ns import qn
from docx.oxml import OxmlElement

from wengao.check import gw_check as C

out = os.path.join(ROOT, "samples", "示例-校验补项.docx")


def top_line(p, sz=6):
    pPr = p._p.get_or_add_pPr()
    bdr = OxmlElement("w:pBdr")
    el = OxmlElement("w:top")
    el.set(qn("w:val"), "single")
    el.set(qn("w:sz"), str(sz))
    el.set(qn("w:space"), "1")
    el.set(qn("w:color"), "000000")
    bdr.append(el)
    pPr.append(bdr)


doc = docx.Document()
doc.add_paragraph("关于加强公文格式管理的通知")
doc.add_paragraph("各区人民政府：")
doc.add_paragraph("为进一步规范公文格式，现就有关事项通知如下。")
doc.add_paragraph("深圳市人民政府办公厅")
doc.add_paragraph("2026年12月05日")
doc.add_paragraph("联系人：张三，电话 12345678")
p = doc.add_paragraph("抄送：市财政局")
top_line(p)
doc.add_paragraph("深圳市人民政府办公厅\t2026年12月15日")
doc.save(out)
print("已生成：%s" % out)

rep = C.check_docx(out, preset_key="gb9704")
for it in rep.items:
    if it["level"] in ("warn", "err"):
        print("[%s] %s｜%s｜%s" % (it["level"], it["title"], it["detail"], it["fix"]))
print(rep.verdict)
