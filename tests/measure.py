# -*- coding: utf-8 -*-
"""体检实测：把排完的 docx 的页面/网格/字体/行距量出来，打印成可引用的数值。

用法：
    python measure.py [产物目录]
默认读 compare.py 的输出目录 %TEMP%\\gw_regression_out。
只读，不改任何文件。
"""
import glob
import os
import sys
import tempfile

from docx import Document
from docx.shared import Mm

EMU_MM = 36000.0


def mm(v):
    return round(v / EMU_MM, 2) if v is not None else None


def grid(doc):
    out = []
    for sec in doc.sections:
        for g in sec._sectPr.findall(
                '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}docGrid'):
            out.append({k.split('}')[-1]: v for k, v in g.attrib.items()})
    return out


def has_page_field(sec):
    try:
        xml = sec.footer._element.xml
    except Exception:
        return False
    return 'PAGE' in xml


def para_info(p):
    pf = p.paragraph_format
    r = p.runs[0] if p.runs else None
    ea = None
    size = None
    if r is not None:
        size = r.font.size.pt if r.font.size else None
        rpr = r._element.rPr
        if rpr is not None and rpr.rFonts is not None:
            ea = rpr.rFonts.get('{http://schemas.openxmlformats.org/wordprocessingml/2006/main}eastAsia')
    # 首行缩进（字符口径）
    chars = None
    ind = p._element.find(
        '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}pPr')
    if ind is not None:
        i = ind.find('{http://schemas.openxmlformats.org/wordprocessingml/2006/main}ind')
        if i is not None:
            chars = i.get(
                '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}firstLineChars')
    return {
        'text': (p.text or '').strip()[:18],
        'align': str(pf.alignment).split('.')[-1].split(' ')[0] if pf.alignment is not None else None,
        'first_line_chars': chars,
        'line_rule': str(pf.line_spacing_rule).split('.')[-1].split(' ')[0] if pf.line_spacing_rule else None,
        'font': ea,
        'size_pt': size,
    }


def one(path):
    doc = Document(path)
    sec = doc.sections[0]
    print('=' * 70)
    print(os.path.basename(path))
    print('  纸张 %.2f × %.2f mm' % (mm(sec.page_width), mm(sec.page_height)))
    print('  页边距 上%.2f 下%.2f 左%.2f 右%.2f mm' % (
        mm(sec.top_margin), mm(sec.bottom_margin), mm(sec.left_margin), mm(sec.right_margin)))
    body_w = mm(sec.page_width) - mm(sec.left_margin) - mm(sec.right_margin)
    body_h = mm(sec.page_height) - mm(sec.top_margin) - mm(sec.bottom_margin)
    print('  版心实测 %.2f × %.2f mm（156 × 225 为准）' % (body_w, body_h))
    print('  docGrid %s' % (grid(doc),))
    print('  页脚 PAGE 域 %s' % has_page_field(sec))
    print('  段落数 %d，表格数 %d' % (len(doc.paragraphs), len(doc.tables)))
    for i, p in enumerate(doc.paragraphs[:6]):
        info = para_info(p)
        print('  [%d] %-20s align=%-8s 缩进字符=%-4s 行距=%s %s号%.1fpt' % (
            i, info['text'], info['align'], info['first_line_chars'],
            info['line_rule'], info['font'], info['size_pt'] or 0))
    fonts = {}
    for p in doc.paragraphs:
        for r in p.runs:
            rpr = r._element.rPr
            if rpr is not None and rpr.rFonts is not None:
                k = (rpr.rFonts.get('{http://schemas.openxmlformats.org/wordprocessingml/2006/main}eastAsia'),
                     r.font.size.pt if r.font.size else None)
                fonts[k] = fonts.get(k, 0) + 1
    print('  字体分布 %s' % sorted(fonts.items(), key=lambda x: -x[1])[:6])


def main():
    d = sys.argv[1] if len(sys.argv) > 1 else os.path.join(tempfile.gettempdir(), 'gw_regression_out')
    files = sorted(glob.glob(os.path.join(d, '*.docx')))
    files = [f for f in files if not os.path.basename(f).startswith('~$')]
    if not files:
        print('没有产物：先跑 python compare.py')
        return 2
    for f in files:
        try:
            one(f)
        except Exception as ex:
            print('读取失败 %s：%r' % (os.path.basename(f), ex))
    return 0


if __name__ == '__main__':
    sys.exit(main())
