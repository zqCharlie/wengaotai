# -*- coding: utf-8 -*-
"""造一份「文字毛病齐全」的示例稿，给校验器演示与截图用。

跑法：cd 工具 && python 造-文字毛病.py   （写到 示例\示例-文字毛病.docx）
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))

from docx import Document                            # noqa: E402
from docx.enum.text import WD_ALIGN_PARAGRAPH as AL  # noqa: E402
from docx.shared import Pt                           # noqa: E402

ROWS = [
    ("关于进一步加强全区公文格式规范管理工作的通知", "title"),
    ("深府〔2025〕15号", "wen"),
    ("各区人民政府", "zs"),
    ("一、总体要求", "h1"),
    ("各单位要按本标准执行。(一)先自查，再报本单位办公室。", "body"),
    ("二、主要任务", "h1"),
    ("四、工作要求", "h1"),
    ("任务要落地。。不得推诿、。", "body"),
    ("附件：任务分工表", "attach"),
    ("深圳市×××人民政府办公室", "sign"),
    ("2026年12月15日", "date"),
    ("（联系人：张××，电话：0755-12345678）", "note"),
]


def main():
    doc = Document()
    for text, kind in ROWS:
        p = doc.add_paragraph()
        r = p.add_run(text)
        r.font.size = Pt(22 if kind == "title" else 16)
        if kind == "title":
            p.alignment = AL.CENTER
    out = os.path.join(ROOT, "samples", "示例-文字毛病.docx")
    doc.save(out)
    print("已生成：%s" % out)


if __name__ == "__main__":
    main()
