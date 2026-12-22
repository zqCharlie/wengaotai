# -*- coding: utf-8 -*-
"""PDF 后端（不依赖 Word/WPS，纯 Python 出 PDF）。

v2.30 之前导出 PDF 走 `to_pdf()` → Word COM，等于"没装 Office 就出不了片"。
这一层用 reportlab + 系统 TrueType 直接画：行盒与分页全部复用 `gw_paginate`，
所以 **PDF 的页数、每页首行、每行字位置与 docx 同源**，不是另排一遍。

字体策略：优先用规则里写的字体（Windows 装上就有）；找不到就按降级链退到本机可用
中文字体，并把"用了替代字体"写进返回值与日志——不许悄悄换字体还说自己排对了。
"""

import io
import os

from reportlab.lib.units import mm as MM
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

from wengao.doc import gw_paginate as PAG

WIN = "C:/Windows/Fonts/"
# 规则里的字体名 → 可能的文件（先 Windows，再本机替代）
FONT_FILES = {
    "仿宋_GB2312": ["simfang.ttf"], "仿宋": ["simfang.ttf"], "FangSong": ["simfang.ttf"],
    "方正小标宋简体": ["FZXBSJW.TTF", "STZHONGS.TTF"], "方正小标宋_GBK": ["FZXBSJW.TTF"],
    "宋体": ["simsun.ttc"], "SimSun": ["simsun.ttc"], "黑体": ["simhei.ttf"],
    "SimHei": ["simhei.ttf"], "楷体_GB2312": ["simkai.ttf"], "楷体": ["simkai.ttf"],
}
LOCAL_CN = [
    ("/usr/share/fonts/truetype/arphic/uming.ttc", 0),      # 宋体骨架，TrueType 轮廓，reportlab 可嵌
    ("/usr/share/fonts/truetype/arphic/ukai.ttc", 0),
]


def pick_pdf_font(cfg, log=None):
    """返回 (字体名, 是否替代, 说明)。规则字体装了就直用，没装退本机替代并明说。"""
    want = (cfg.get("font_body") or ["仿宋_GB2312"])[0]
    for name in (cfg.get("font_body") or []):
        for fn in FONT_FILES.get(name, []):
            p = os.path.join(WIN, fn)
            if os.path.exists(p):
                try:
                    pdfmetrics.registerFont(TTFont("CN-" + name, p))
                    return "CN-" + name, False, "用规则字体 %s" % name
                except Exception:
                    pass
    for path, idx in LOCAL_CN:
        if os.path.exists(path):
            try:
                pdfmetrics.registerFont(TTFont("CN-local", path, subfontIndex=idx))
                note = "规则字体「%s」本机没有，PDF 用替代字体 %s（形状接近，字宽可能差 1–2%%）" % (
                    want, os.path.basename(path))
                if log:
                    log("  " + note)
                return "CN-local", True, note
            except Exception:
                continue
    raise RuntimeError("找不到任何可嵌入的中文字体，PDF 无法生成")


def _draw_table(c, data, x, y_top, width_pt, size_pt, font):
    """把表格画成规整网格（首行居中、0.5 磅框线）"""
    from reportlab.platypus import Table, TableStyle
    ncol = max([len(r) for r in data] or [1])
    if not data:
        return
    for r in data:
        while len(r) < ncol:
            r.append("")
    col_w = [width_pt / ncol] * ncol
    t = Table(data, colWidths=col_w)
    t.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (-1, -1), font),
        ("FONTSIZE", (0, 0), (-1, -1), size_pt),
        ("GRID", (0, 0), (-1, -1), 0.5, (0, 0, 0)),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("ALIGN", (0, 0), (-1, 0), "CENTER"),
        ("FONTNAME", (0, 0), (-1, 0), font),
    ]))
    tw, th = t.wrapOn(c, width_pt, 2000)
    t.drawOn(c, x, y_top - th)


def export(doc, cfg, out_path, log=print):
    """把已排好版的 docx 结构画成 PDF；页数/行位置与 docx 同源"""
    a = PAG.analyse_doc(doc, cfg)
    w_pt, h_pt, lh, per, _ = PAG.geometry(cfg)
    mg = cfg.get("margins_mm") or {}
    left = float(mg.get("left", 28)) * MM
    top = float(mg.get("top", 37)) * MM
    pw = float(cfg.get("paper_w_mm", 210)) * MM
    ph = float(cfg.get("paper_h_mm", 297)) * MM
    font, subst, note = pick_pdf_font(cfg, log)

    c = canvas.Canvas(out_path, pagesize=(pw, ph))
    c.setTitle("公文导出")
    blocks = a["blocks"]

    # 重新切页（analyse_doc 已算过，这里只要页面归属）
    pages = PAG.layout(blocks, cfg)

    rel = {rid: r.target_part.blob for rid, r in doc.part.rels.items()
           if "image" in getattr(r, "reltype", "")}
    emu = 12700.0                                  # 1 pt = 12700 EMU

    for pno, pg in enumerate(pages, 1):
        row = 0                                   # 页内行号，必须自己累计（不能只用段内行号）
        for bi, ln in pg:
            b = blocks[bi]
            if b["kind"] == "table":
                rows = b.get("tbl_rows")
                if rows and ln == 0:
                    _draw_table(c, rows, left, ph - top - row * lh, w_pt,
                                float(cfg.get("size_table") or 12), font)
                row += 1
                continue
            size = float(b.get("size") or cfg["size_body"])
            ind = float(b.get("indent_chars") or 0) * size if ln == 0 else 0.0
            line = b["lines"][ln]
            # 基线落在本行框内：上下各留 (行距−字号)/2，再压 0.26 字做视觉居中。
            # 直接用 size*0.88 会让 22 磅红头把上一行压掉（字形高超出 29 磅行框）
            base_off = max(1.0, (lh - size) / 2.0 + size * 0.26)
            y = ph - top - row * lh - base_off
            # 浮动图片（印章/红头）跟着它所在的那一行贴上去
            for im in (b.get("images") or []):
                blob = rel.get(im.get("rid"))
                if not blob:
                    continue
                wpt = (im.get("cx") or 0) / emu
                hpt = (im.get("cy") or 0) / emu
                if not wpt:
                    continue
                if im.get("align") == "right":
                    ix = pw - left - wpt + (im.get("offx") or 0) / emu
                else:
                    ix = left + (im.get("offx") or 0) / emu
                iy = y + (im.get("offy") or 0) / emu
                try:
                    c.drawImage(ImageReader(io.BytesIO(blob)), ix, iy, width=wpt, height=hpt,
                                mask="auto", preserveAspectRatio=True)
                except Exception as exc:
                    if log:
                        log("  图片跳过（%s）：%s" % (im.get("rid"), exc))
            row += 1
            col = b.get("color")
            if col:
                try:
                    c.setFillColorRGB(int(col[0:2], 16) / 255.0, int(col[2:4], 16) / 255.0,
                                      int(col[4:6], 16) / 255.0)
                except Exception:
                    c.setFillColorRGB(0, 0, 0)
            else:
                c.setFillColorRGB(0, 0, 0)
            c.setFont(font, size)
            kind = b["kind"]
            al = b.get("align") or "left"
            if kind in ("sign", "date"):
                # 右空口径与 docx 同源：署名/日期按右缩进靠右
                rch = float((cfg.get("_sign_right") if kind == "sign" else cfg.get("_date_right"))
                            or (cfg.get("sign_right_chars", 4) if kind == "sign"
                                else cfg.get("date_right_chars", 2)))
                c.drawRightString(pw - left - rch * size, y, line)
            elif al == "center" or kind in ("title", "title_cont", "attach_title"):
                c.drawCentredString(pw / 2.0, y, line)
            else:
                c.drawString(left + ind, y, line)
        # 页码：奇右偶左（与 docx 页脚同口径）
        if cfg.get("page_numbers", True):
            c.setFont(font, float(cfg.get("size_pagenum") or 14))
            txt = "— %d —" % pno
            if cfg.get("page_pos") == "odd_even" and pno % 2 == 0:
                c.drawString(left, 20 * MM, txt)
            else:
                c.drawRightString(pw - left, 20 * MM, txt)
        c.setFillColorRGB(0, 0, 0)
        c.showPage()
    c.save()
    return dict(pages=len(pages), font=font, substituted=subst, note=note, out=out_path)
