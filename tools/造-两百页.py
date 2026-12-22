"""造一份 200 页量级的稿子，专供 REQ-23 边界用例。

正文 3 号仿宋、每行 28 字、每页 22 行 → 一页约 616 字。
标题 2 行 + 主送 1 行 + 成文要素各占几行，正文按「段 2 行」切，
段数 = (200 页 × 22 行 − 固定占位) / 2。
用法：python 工具\造-两百页.py [页数]
"""
import os
import sys

from docx import Document
from docx.shared import Pt

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

LINE = "为进一步规范全市政务服务事项办理流程提升窗口服务质效现将有关工作通知如下"
CHARS = 28          # 每行 28 字（三号仿宋、156mm 版心）
LINES_PER_PAGE = 22


def build(pages=200, dst=None):
    dst = dst or os.path.join(ROOT, "samples", "示例-两百页.docx")
    per_page = CHARS * LINES_PER_PAGE
    total_lines = pages * LINES_PER_PAGE
    fixed = 4 + 3 + 4          # 标题 2 行 + 主送 1 行 + 空行/署名/日期 ~ 固定占位
    body_lines = total_lines - fixed - pages * 2     # 每页留 2 行给段间空行与页码感
    n_para = max(1, body_lines // 2)

    doc = Document()
    st = doc.styles["Normal"]
    st.font.name = "仿宋"
    st.font.size = Pt(16)

    doc.add_paragraph("关于进一步规范全市政务服务事项办理流程的通知")
    doc.add_paragraph("各县（市、区）人民政府，市直各部门：")

    pool = [LINE[i:i + CHARS] for i in range(0, len(LINE) - CHARS + 1, 1)]
    for i in range(n_para):
        head = "（%d）" % (i + 1) if i < 400 else ""
        frag = pool[i % len(pool)]
        doc.add_paragraph(head + frag + "，请遵照执行。")
    doc.add_paragraph("")
    doc.add_paragraph("市人民政府办公室")
    doc.add_paragraph("2026年12月15日")
    doc.save(dst)
    return dst, n_para


if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 200
    p, np_ = build(n)
    print("已生成：%s（%d 段正文，目标 %d 页）" % (p, np_, n))
