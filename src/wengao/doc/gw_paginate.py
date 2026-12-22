# -*- coding: utf-8 -*-
"""分页自控：不靠 Word，自己算"哪一行落在哪一页"。

v2.30 之前分页 100% 交给 Word，于是四件事做不了：标题孤悬页末、表格跨页断行、
孤行、以及"此页无正文"。这一层用 PIL 的 FreeType 量字宽，按版心宽/固定行距做行盒，
再按页高切页，得到每段的"落在第几页第几行"。

口径（与 gb9704 预设对齐，数值一律从规则来，不写死）：
- 版心宽 = 纸宽 − 左右边距；行距固定 29 磅；每页行数 = 版心高 ÷ 行距（向下取整）
- 中文按 1em、西文按实测字宽；行首禁标点、行尾禁开括号（借用 gw_title 的禁则表）

**这不是排版器，是"分页预测器"**：它只回答"够不够放、要不要提前换页"，
真正的落字仍由 python-docx 写进 docx，Word 打开时按同样行距自然对齐。
两边差一行是可接受的（字体度量不同），差一页就是 bug。
"""

import os

from docx.oxml.ns import qn
from PIL import ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
FONT_CANDIDATES = [
    "/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc",
    "/usr/share/fonts/truetype/arphic/uming.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
    "C:/Windows/Fonts/simsun.ttc",
    "C:/Windows/Fonts/msyh.ttc",
]

NO_START = "，。、；：？！）》」』】〕%，.!?;:)]}"
NO_END = "（《「『【〔([{"
_CACHE = {}


def _font(pt):
    key = round(pt, 2)
    if key in _CACHE:
        return _CACHE[key]
    px = max(8, int(round(pt * 4)))          # 4 倍采样，字宽误差 <0.3%
    for path in FONT_CANDIDATES:
        if os.path.exists(path):
            try:
                f = ImageFont.truetype(path, px)
                _CACHE[key] = (f, px)
                return _CACHE[key]
            except Exception:
                continue
    _CACHE[key] = (None, px)
    return _CACHE[key]


def char_w(ch, pt):
    """单个字符宽度（磅）"""
    f, px = _font(pt)
    if f is None:
        return pt if ord(ch) > 0x2E7F else pt * 0.5
    return f.getlength(ch) * pt / px


def text_w(s, pt):
    f, px = _font(pt)
    if f is None:
        return sum(pt if ord(c) > 0x2E7F else pt * 0.5 for c in s)
    return f.getlength(s) * pt / px


def wrap(text, width_pt, pt, first_indent_pt=0.0):
    """按宽度折行，带行首/行尾禁则。返回行列表。"""
    text = text.replace("\t", "　")
    if not text:
        return [""]
    lines, cur, cur_w, limit = [], "", 0.0, width_pt - first_indent_pt
    for ch in text:
        w = char_w(ch, pt)
        if cur and cur_w + w > limit + 0.01:
            # 行首禁则：下一个字符不能打头 → 把上一字一起带下去
            if ch in NO_START and len(cur) > 1:
                lines.append(cur[:-1])
                cur, cur_w = cur[-1] + ch, char_w(cur[-1], pt) + w
                limit = width_pt
                continue
            if cur[-1] in NO_END and len(cur) > 1:
                lines.append(cur[:-1])
                cur, cur_w = cur[-1] + ch, char_w(cur[-1], pt) + w
                limit = width_pt
                continue
            lines.append(cur)
            cur, cur_w, limit = ch, w, width_pt
        else:
            cur += ch
            cur_w += w
    if cur:
        lines.append(cur)
    return lines


def geometry(cfg):
    mm = 72.0 / 25.4
    mg = cfg.get("margins_mm") or {}
    pw = float(cfg.get("paper_w_mm") or cfg.get("paper_w"))
    ph = float(cfg.get("paper_h_mm") or cfg.get("paper_h"))
    w = (pw - float(mg.get("left", cfg.get("margin_left", 28)))
         - float(mg.get("right", cfg.get("margin_right", 26)))) * mm
    h = (ph - float(mg.get("top", cfg.get("margin_top", 37)))
         - float(mg.get("bottom", cfg.get("margin_bottom", 35)))) * mm
    lh = float(cfg["line_value"]) if cfg.get("line_mode") == "fixed" else float(cfg["size_body"]) * 1.6
    return w, h, lh, max(1, int(round(h / lh))), lh      # 637.8/29 → 22 行，与 docGrid lines=22 对齐


def layout(blocks, cfg):
    """blocks: [{kind,text,size,indent_chars,lines(可空)}] → pages[[(bidx,line)]]"""
    w, h, lh, per, _ = geometry(cfg)
    pages, page, used = [], [], 0
    for bi, b in enumerate(blocks):
        pt = float(b.get("size") or cfg["size_body"])
        ind = float(b.get("indent_chars") or 0) * pt
        lines = b.get("lines")
        if lines is None:
            lines = wrap(b.get("text") or "", w, pt, ind)
        b["lines"] = lines
        need = len(lines)
        # 标题不落页末：本页剩余放不下"标题 + 至少 2 行正文"就提前换页
        keep = b.get("kind") in ("title", "title_cont", "h1", "h2", "h3", "h4", "attach_title")
        if b.get("kind") == "table" and page and used + need > per:
            pages.append(page)                     # 表格块整块换页，绝不跨页切断
            page, used = [], 0
        if keep and used + need + 2 > per and page:
            pages.append(page)
            page, used = [], 0
        for ln in range(need):
            if used >= per:
                pages.append(page)
                page, used = [], 0
            page.append((bi, ln))
            used += 1
        b["page"] = len(pages)
    if page:
        pages.append(page)
    return pages


def build_blocks(paras, kinds, cfg):
    out = []
    for p, k in zip(paras, kinds):
        t = (p.text or "").strip()
        if not t:
            continue
        size = float(cfg["size_title"]) if k in ("title", "title_cont", "attach_title") else float(cfg["size_body"])
        ind = 0 if k in ("title", "title_cont", "zhusong", "sign", "date", "attach_title",
                         "attach_page", "note", "roster", "passed") else float(cfg.get("indent_chars", 2))
        out.append(dict(kind=k, text=t, size=size, indent_chars=ind, idx=len(out)))
    return out


def analyse(paras, kinds, cfg):
    """返回 {'pages':n, 'blocks':[...], 'orphan':[bidx], 'tail_alone':bool}"""
    blocks = build_blocks(paras, kinds, cfg)
    pages = layout(blocks, cfg)
    orphan, tail_alone, tail_page = [], False, None
    # 页末只剩标题（下一段不在本页）→ 标题孤悬
    for pi, pg in enumerate(pages):
        if not pg:
            continue
        last_bi, _ = pg[-1]
        b = blocks[last_bi]
        if b["kind"] in ("h1", "h2", "h3", "h4", "title", "title_cont", "attach_title"):
            orphan.append(last_bi)
    # 最后一页只有署名/日期/版记 → 需要「（此页无正文）」
    if pages:
        last = pages[-1]
        kinds_last = {blocks[bi]["kind"] for bi, _ in last}
        has_body = bool(kinds_last & {"body", "h1", "h2", "h3", "h4", "attach", "attach_cont", "roster"})
        if not has_body and (kinds_last & {"sign", "date"}):
            tail_alone = True
            tail_page = len(pages)
    return dict(pages=len(pages), blocks=blocks, orphan=orphan, tail_alone=tail_alone,
                tail_page=tail_page, lines_per_page=geometry(cfg)[3])


# ---------------------------------------------------------------- 表格与整体文档
def _run_size(p, cfg, kind):
    """字号以 docx 里真实 run 为准（版头红字是 22 磅，正文 16 磅，不能一刀切）"""
    for r in p.runs:
        if r.font.size is not None:
            return float(r.font.size.pt)
    return float(cfg["size_title"]) if kind in ("title", "title_cont", "attach_title") else float(cfg["size_body"])


def _indent_chars(p, cfg, kind):
    pf = p.paragraph_format
    if pf.first_line_indent is not None:
        base = _run_size(p, cfg, kind) or 16.0
        return round(float(pf.first_line_indent.pt) / base, 2)
    if kind in ("title", "title_cont", "zhusong", "sign", "date", "attach_title",
                "attach_page", "note", "roster", "passed"):
        return 0.0
    return float(cfg.get("indent_chars", 2))


def _align(p, kind):
    al = p.paragraph_format.alignment
    if al is None:
        return {"title": "center", "title_cont": "center", "attach_title": "center"}.get(kind, "left")
    v = str(al).lower()
    if "center" in v:
        return "center"
    if "right" in v:
        return "right"
    if "justify" in v or "both" in v or "distribute" in v:
        return "justify"
    return "left"


def _color(p):
    for r in p.runs:
        try:
            if r.font.color is not None and r.font.color.rgb is not None:
                return str(r.font.color.rgb)
        except Exception:
            pass
    return None


def _bold(p):
    return any(bool(r.font.bold) for r in p.runs)


def _drawing_geometry(dr):
    """从 w:drawing 里取图片关系 id、尺寸（EMU）与浮动定位，供 PDF 层原位贴图"""
    out = []
    for dr_node in [dr]:
        ext = dr_node.find(".//" + qn("wp:extent"))
        blip = dr_node.find(".//" + qn("a:blip"))
        if blip is None:
            continue
        info = dict(rid=blip.get(qn("r:embed")) or blip.get(qn("r:link")),
                    cx=int(ext.get("cx") or 0) if ext is not None else 0,
                    cy=int(ext.get("cy") or 0) if ext is not None else 0,
                    anchor=None, align=None, h_from=None, v_from=None, offx=0, offy=0)
        anc = dr_node.find(".//" + qn("wp:anchor"))
        if anc is not None:
            info["anchor"] = anc.get("behindDoc")
            ph = anc.find(".//" + qn("wp:positionH"))
            pv = anc.find(".//" + qn("wp:positionV"))
            if ph is not None:
                info["h_from"] = ph.get("relativeFrom")
                al = ph.find(qn("wp:align"))
                if al is not None:
                    info["align"] = (al.text or "").strip()
                off = ph.find(qn("wp:posOffset"))
                if off is not None and off.text:
                    info["offx"] = int(off.text)
            if pv is not None:
                info["v_from"] = pv.get("relativeFrom")
                off = pv.find(qn("wp:posOffset"))
                if off is not None and off.text:
                    info["offy"] = int(off.text)
        out.append(info)
    return out


def table_lines(tbl, cfg, width_pt, lh):
    """按单元格文字量估表格高度（折成正文行数）；列宽从 tblGrid 取"""
    size = float(cfg.get("size_table") or 12)
    total = 0.0
    for row in tbl.rows:
        cols = list(row.cells)
        ncol = max(1, len(cols))
        col_w = width_pt / ncol                      # 简化：等分列宽，误差由行数向上取整吸收
        cell_lines = 1
        for c in cols:
            t = (c.text or "").strip().replace("\n", "")
            if not t:
                continue
            cell_lines = max(cell_lines, len(wrap(t, col_w - 6, size)))
        total += cell_lines * size * 1.25 + 2.0      # 行高按 1.25 倍字号 + 上下边距
    return max(1, int(round(total / lh)))


def analyse_doc(doc, cfg, log=None):
    """整篇分析：段落 + 表格按文档顺序进块，返回页数与孤悬/独占页判断"""
    from wengao.doc import gw_parse as P
    from docx.table import Table
    from docx.text.paragraph import Paragraph
    w, h, lh, per, _ = geometry(cfg)
    paras, kinds, blocks = [], [], []
    ctx = P.build_context(list(doc.paragraphs), set(), cfg)
    prev = None
    pi = 0
    for child in doc.element.body.iterchildren():
        tag = child.tag.split("}")[-1]
        if tag == "p":
            p = Paragraph(child, doc)
            t = (p.text or "").strip()
            k = "blank"
            if t:
                k = P.classify(pi, p.text, ctx, prev, cfg)
                prev = k
            paras.append(p)
            kinds.append(k)
            if t:
                size = _run_size(p, cfg, k)
                ind = _indent_chars(p, cfg, k)
                al = _align(p, k)
                col = _color(p)
                bold = _bold(p)
                imgs = []
                for dr in p._p.iter(qn("w:drawing")):
                    imgs.extend(_drawing_geometry(dr))
                blocks.append(dict(kind=k, text=t, size=size, indent_chars=ind, align=al,
                                   color=col, bold=bold,
                                   idx=len(blocks), p=p, images=imgs))
            pi += 1
        elif tag == "tbl":
            t = Table(child, doc)
            rows = [[(c.text or "").replace("\n", " ").strip() for c in r.cells] for r in t.rows]
            n = table_lines(t, cfg, w, lh)
            # 表格不跨页断行：按页容量切成块，每块都带表头（跨页重复表头）
            row_lines = max(1, int(round(n / max(1, len(rows)))))
            per_chunk = max(1, (per - 1) // row_lines)
            head = rows[:1]
            body = rows[1:] if len(rows) > 1 else []
            chunks = [body[i:i + per_chunk] for i in range(0, len(body), per_chunk)] or [[]]
            for ci, ch in enumerate(chunks):
                data = head + ch if ci == 0 or head else ch
                if ci > 0 and head:                     # 续页重复表头
                    data = head + ch
                blocks.append(dict(kind="table", text="<表格>", size=float(cfg.get("size_table") or 12),
                                   indent_chars=0, lines=[""] * (row_lines * len(data)),
                                   idx=len(blocks), tbl_rows=data, chunk=ci))
    pages = layout(blocks, cfg)
    orphan = []
    for pg in pages:
        if not pg:
            continue
        b = blocks[pg[-1][0]]
        if b["kind"] in ("h1", "h2", "h3", "h4", "title", "title_cont", "attach_title"):
            orphan.append(b["idx"])
    tail_alone = False
    if pages:
        kl = {blocks[bi]["kind"] for bi, _ in pages[-1]}
        has_body = bool(kl & {"body", "h1", "h2", "h3", "h4", "attach", "attach_cont", "roster", "table"})
        tail_alone = (not has_body) and bool(kl & {"sign", "date"})
    return dict(pages=len(pages), blocks=blocks, orphan=orphan, tail_alone=tail_alone,
                lines_per_page=per, paras=paras, kinds=kinds)


# ---------------------------------------------------------------- 落地两条硬规则
NO_BODY_NOTE = "（此页无正文）"


def apply(doc, cfg, log=print):
    """按分页分析结果动手：标题孤悬提前换页；署名独占一页时补「（此页无正文）」。

    只做这两件——它们不需要改行距、不改字数，属于"排版层能自己解决"的问题；
    其余（表格跨页断行）靠 tblHeader/cantSplit，已在 set_header_row 里做。
    """
    from docx.shared import Pt
    a = analyse_doc(doc, cfg)
    fixed = {"break": 0, "note": 0}

    for bi in set(a["orphan"]):
        b = a["blocks"][bi]
        p = b.get("p")
        if p is None:
            continue
        if not p.paragraph_format.page_break_before:
            p.paragraph_format.page_break_before = True
            fixed["break"] += 1

    if a["tail_alone"]:
        # 找最后一个署名/日期段，在它前面插说明（同一段重复插会变成两行，先查重）
        tgt = None
        for b in a["blocks"]:
            if b["kind"] in ("sign", "date") and b.get("p") is not None:
                tgt = b["p"]
                break
        texts = [x.text.strip() for x in doc.paragraphs]
        if tgt is not None and NO_BODY_NOTE not in texts:
            new = tgt.insert_paragraph_before(NO_BODY_NOTE)
            pf = new.paragraph_format
            pf.first_line_indent = Pt(float(cfg["size_body"]) * float(cfg.get("indent_chars", 2)))
            pf.space_before = Pt(0)
            pf.space_after = Pt(0)
            run = new.runs[0] if new.runs else new.add_run(NO_BODY_NOTE)
            run.font.size = Pt(float(cfg["size_body"]))
            run.font.name = (cfg.get("font_body") or ["仿宋_GB2312"])[0]
            from docx.oxml.ns import qn as _qn
            run._element.get_or_add_rPr().get_or_add_rFonts().set(
                _qn("w:eastAsia"), run.font.name)
            fixed["note"] += 1

    if fixed["break"] or fixed["note"]:
        log("  分页：提前换页 %d 处，补「%s」%d 处（共 %d 页）"
            % (fixed["break"], NO_BODY_NOTE, fixed["note"], a["pages"]))
    return dict(fixed, pages=a["pages"])
