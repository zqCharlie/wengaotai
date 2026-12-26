# -*- coding: utf-8 -*-
"""离线 A4 预览：不装 Word / WPS 也能看见整页。

做法很直白：读 docx 里每一段自己的字体、字号、缩进、行距（**不套规则**，
预览只反映文件当前长什么样），按版心宽度折行，按版心高度分页，再用 PIL
把白纸、版心框和文字画成一张图。

与 Word 的差别（都属"字形差异"，不是内容差异）：
  · 行内两端对齐用左对齐代替（不拉字距）；
  · 中文标点避头尾只做最常见的几种；
  · 表格按列宽画框与文字，不处理合并单元格的斜线、底纹；
  · 页码、页眉页脚不画（要看页码请用 Word 高保真预览）。
页数是尽力量准的：版心里按行距逐行累加，遇到「段前分页」就换页。
"""

import os
import re

import docx
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn

from wengao.doc import gw_measure as M

MM_PER_PT = 25.4 / 72.0
EMU_PER_MM = 36000.0

# 行首禁则：这些字不出现在行首（遇到就把前一个字一起带到下一行）
NO_START = "，。、；：？！）〕】》」』”’,.;:?!)]}%"
# 行末禁则：这些字不出现在行尾
NO_END = "（〔【《「『“‘([{"

FALLBACK_PT = 16.0          # 段落里所有 run 都没写字号时的兜底（三号）

# Word 在两端对齐的长段里会把字距压一点点来凑满整行（实测 16pt 正文字能排到 28 字，
# 版心 156mm=442pt，28×16=448pt）。按 2% 余量放宽折行宽度，页数才对得上。
OVERSET = 1.02

_ALIGN = {
    WD_ALIGN_PARAGRAPH.CENTER: "center",
    WD_ALIGN_PARAGRAPH.RIGHT: "right",
    WD_ALIGN_PARAGRAPH.JUSTIFY: "justify",
    WD_ALIGN_PARAGRAPH.DISTRIBUTE: "justify",
    WD_ALIGN_PARAGRAPH.LEFT: "left",
    None: "left",
}

_FACE_FILE = [
    ("方正小标宋", "simsun.ttc"), ("小标宋", "simsun.ttc"),
    ("仿宋_GB2312", "simfang.ttf"), ("仿宋", "simfang.ttf"),
    ("楷体_GB2312", "simkai.ttf"), ("楷体", "simkai.ttf"),
    ("黑体", "simhei.ttf"), ("宋体", "simsun.ttc"),
    ("微软雅黑", "msyh.ttc"), ("等线", "Deng.ttf"),
    ("Times New Roman", "times.ttf"), ("Arial", "arial.ttf"),
    ("Courier New", "cour.ttf"),
]


class PaintError(Exception):
    def __init__(self, code, msg):
        Exception.__init__(self, msg)
        self.code = code
        self.msg = msg


# ------------------------------------------------------------------ 读文件
def _mm(v):
    try:
        return float(v) / EMU_PER_MM
    except Exception:
        return 0.0


def geometry(doc):
    """纸张与页边距（毫米），取第一节；没有节就按 A4 公文默认"""
    secs = list(doc.sections)
    if not secs:
        return {"w": 210.0, "h": 297.0, "top": 37.0, "bottom": 35.0,
                "left": 28.0, "right": 26.0}
    sec = secs[0]
    w, h = _mm(sec.page_width), _mm(sec.page_height)
    if w <= 1 or h <= 1:
        w, h = 210.0, 297.0
    if w > h:                        # 横版页按纸面原样画，不强行转成竖版
        pass
    return {"w": w, "h": h, "top": _mm(sec.top_margin),
            "bottom": _mm(sec.bottom_margin),
            "left": _mm(sec.left_margin), "right": _mm(sec.right_margin)}


def _eastasia(run):
    try:
        rPr = run._r.find(qn("w:rPr"))
        if rPr is None:
            return ""
        rf = rPr.find(qn("w:rFonts"))
        if rf is None:
            return ""
        return rf.get(qn("w:eastAsia")) or ""
    except Exception:
        return ""


def _run_face(run):
    face = _eastasia(run)
    if not face:
        try:
            face = run.font.name or ""
        except Exception:
            face = ""
    return face or "宋体"


def _run_size(run):
    try:
        if run.font.size is not None:
            return float(run.font.size.pt)
    except Exception:
        pass
    return None


def _run_color(run):
    try:
        rgb = run.font.color
        if rgb is not None and rgb.rgb is not None:
            return "#" + str(rgb.rgb)
    except Exception:
        pass
    return "#000000"


def _para_indent(p, size_pt):
    """首行/左右缩进（毫米）。优先读 Chars（Word 按当前字号折算），再看绝对值。"""
    first = left = right = 0.0
    ind = None
    try:
        pPr = p._p.find(qn("w:pPr"))
        if pPr is not None:
            ind = pPr.find(qn("w:ind"))
    except Exception:
        ind = None
    if ind is not None:
        def num(name):
            v = ind.get(qn(name))
            try:
                return float(v)
            except Exception:
                return None
        fc = num("w:firstLineChars")
        hc = num("w:hangingChars")
        if fc is not None:
            first = fc / 100.0 * size_pt * MM_PER_PT
        elif hc is not None:
            first = -hc / 100.0 * size_pt * MM_PER_PT
        else:
            fl = num("w:firstLine")
            hg = num("w:hanging")
            if fl is not None:
                first = fl / 20.0 * MM_PER_PT
            elif hg is not None:
                first = -hg / 20.0 * MM_PER_PT
        lc = num("w:leftChars")
        rc = num("w:rightChars")
        if lc is not None:
            left = lc / 100.0 * size_pt * MM_PER_PT
        else:
            l = num("w:left")
            left = (l / 20.0 * MM_PER_PT) if l is not None else 0.0
        if rc is not None:
            right = rc / 100.0 * size_pt * MM_PER_PT
        else:
            r = num("w:right")
            right = (r / 20.0 * MM_PER_PT) if r is not None else 0.0
    return first, left, right


def _para_line_mm(p, size_pt, grid_mm):
    """行高（毫米）：固定行距优先，其次倍数行距，再退回文档网格"""
    pf = p.paragraph_format
    try:
        ls = pf.line_spacing
    except Exception:
        ls = None
    try:
        rule = pf.line_spacing_rule
    except Exception:
        rule = None
    if ls is None:
        return grid_mm or (size_pt * 1.5 * MM_PER_PT)
    if hasattr(ls, "pt"):                        # 固定值
        return float(ls.pt) * MM_PER_PT
    try:                                          # 倍数
        return float(ls) * size_pt * 1.3 * MM_PER_PT
    except Exception:
        return grid_mm or (size_pt * 1.5 * MM_PER_PT)


def _space_mm(v):
    try:
        return float(v.pt) * MM_PER_PT
    except Exception:
        return 0.0


def _grid_mm(doc, geo):
    """文档网格给的行距：版心高 ÷ 每页行数"""
    try:
        for sec in doc.sections:
            grid = sec._sectPr.find(qn("w:docGrid"))
            if grid is None:
                continue
            lines = grid.get(qn("w:linePitch"))
            typ = grid.get(qn("w:type"))
            if lines and typ in ("lines", "linesAndChars", "snapToChars"):
                pitch = float(lines) / 20.0          # twips -> pt
                if pitch > 0:
                    return pitch * MM_PER_PT
    except Exception:
        pass
    inner = geo["h"] - geo["top"] - geo["bottom"]
    return inner / 22.0 if inner > 40 else None


def _segments(p, default_size):
    """把一段拆成 [(文字, 字体, 字号, 粗体, 颜色)]，顺带跳过域代码"""
    out = []
    for run in p.runs:
        try:
            el = run._r
            if el.find(qn("w:fldChar")) is not None or el.find(qn("w:instrText")) is not None:
                continue
        except Exception:
            pass
        text = run.text or ""
        if not text:
            continue
        out.append((text, _run_face(run), _run_size(run) or default_size,
                    bool(run.bold), _run_color(run)))
    if not out:
        return []
    return out


def _block(p, default_size, grid_mm):
    segs = _segments(p, default_size)
    size = max([s[2] for s in segs]) if segs else default_size
    first, left, right = _para_indent(p, size)
    align = _ALIGN.get(p.alignment, "left")
    pf = p.paragraph_format
    block = {
        "kind": "para",
        "segs": segs,
        "size": size,
        "align": align,
        "first": first,
        "left": left,
        "right": right,
        "line": _para_line_mm(p, size, grid_mm),
        "before": _space_mm(pf.space_before),
        "after": _space_mm(pf.space_after),
        "page_break": bool(pf.page_break_before),
        "blank": not segs,
    }
    return block


def _table_block(tb):
    rows = []
    try:
        col_w = [max(6.0, _mm(c.width)) if c.width else 0.0 for c in tb.columns]
    except Exception:
        col_w = []
    for row in tb.rows:
        cells = []
        for cell in row.cells:
            text = "\n".join(p.text for p in cell.paragraphs).strip()
            size = FALLBACK_PT
            for p in cell.paragraphs:
                for r in p.runs:
                    if r.font.size is not None:
                        size = float(r.font.size.pt)
                        break
                else:
                    continue
                break
            cells.append((text, size))
        rows.append(cells)
    return {"kind": "table", "rows": rows, "cols": col_w}


_CACHE = {}                 # (绝对路径, mtime, size) → (geo, pages)：翻页时别重复排版


def _stamp(docx_path):
    p = os.path.abspath(docx_path)
    try:
        st = os.stat(p)
        return (p.lower(), st.st_mtime_ns, st.st_size)
    except Exception:
        return (p.lower(), 0, 0)


def read_blocks(docx_path):
    """读成可排的块序列（段落 / 表格），按文档顺序"""
    try:
        doc = docx.Document(docx_path)
    except Exception as exc:                    # noqa: BLE001
        # N04：**不要把 `exc` 拼进用户可见文案**。python-docx 的异常长这样：
        #   Package not found at 'C:\Users\<用户名>\AppData\...\x.docx'
        #   'lxml.etree._Element' object has no attribute 'overrides'
        # 前一种把本机绝对路径（含用户名）摆到界面上，后一种纯英文栈信息，
        # 用户既看不懂也做不了任何事。原始异常用 `raise ... from exc` 挂到
        # `__cause__` 上传给上层，由 UI 层写进日志（见 `gw_preview._log_cause`）——
        # 本模块是**底层纯模块**，按分层约定只允许依赖 `gw_measure`，
        # 不能为了记日志去 import `infra/gw_log`（`test_layers.py` 会拦）。
        #
        # 注意：`gw_preview._guard()` 已在 paint 分支前挡掉「一眼坏」的文件，
        # 这里是**纵深防御**——预检放行但 python-docx 仍打不开的情况（预检只看
        # zip 目录结构，不解析 XML）依然存在，不能只靠上游那一道闸。
        raise PaintError(
            "DAMAGED",
            "文档打不开，可能已损坏或不是有效的 .docx。"
            "（如从聊天工具或网盘下载，请重新下载一份再试）") from exc
    geo = geometry(doc)
    grid_mm = _grid_mm(doc, geo)
    default_size = FALLBACK_PT
    try:
        normal = doc.styles["Normal"]
        if normal.font.size is not None:
            default_size = float(normal.font.size.pt)
    except Exception:
        pass
    blocks = []
    body = doc.element.body
    for child in body.iterchildren():
        if child.tag == qn("w:p"):
            from docx.text.paragraph import Paragraph
            blocks.append(_block(Paragraph(child, doc), default_size, grid_mm))
        elif child.tag == qn("w:tbl"):
            from docx.table import Table
            blocks.append(_table_block(Table(child, doc)))
    return geo, blocks


# ------------------------------------------------------------------ 折行
def _char_width(ch, face, size, bold):
    w = M.text_width_pt(ch, face, size, bold)
    if w is None:                                # 量不了：中文按字号，西文按半角
        w = size if ord(ch) > 127 else size * 0.5
    return w


def _wrap(block, inner_w_mm, geo):
    """把一段折成若干行；每行是 [(字, 字体, 字号, 粗体, 颜色, 宽)]"""
    segs = block["segs"]
    if not segs:
        return [[]]
    lines, cur = [], []
    used = 0.0
    avail_first = (inner_w_mm - block["left"] - block["right"] - max(0.0, block["first"])) / MM_PER_PT
    avail = (inner_w_mm - block["left"] - block["right"]) / MM_PER_PT
    # Word 会把字距压一点点来凑满整行（20 字的标题、28 字的正文都是这么塞进去的）；
    # 折行时给 2% 余量，落位时再等比压回去（见 squeeze），既不越框也不多折一行。
    avail_first *= OVERSET
    avail *= OVERSET
    limit = avail_first

    for text, face, size, bold, color in segs:
        for ch in text:
            if ch == "\n":
                lines.append(cur)
                cur, used, limit = [], 0.0, avail
                continue
            w = _char_width(ch, face, size, bold)
            if used + w > limit + 0.01 and cur:
                # 行首禁则：这个字不能起行，把上一行最后一个字带下来
                if ch in NO_START or (cur and cur[-1][0] in NO_END):
                    carry = cur.pop()
                    lines.append(cur)
                    cur = [carry]
                    used = carry[5]
                else:
                    lines.append(cur)
                    cur, used = [], 0.0
                limit = avail
            cur.append((ch, face, size, bold, color, w))
            used += w
    if cur:
        lines.append(cur)
    return lines


def _line_width_pt(line):
    return sum(c[5] for c in line)


# ------------------------------------------------------------------ 分页
def paginate(docx_path):
    """返回 (geo, pages)；每页是 [{text, face, size, bold, color, x, y, align, w}]（毫米）"""
    key = _stamp(docx_path)
    hit = _CACHE.get(key)
    if hit is not None:
        return hit
    geo, pages = _paginate_uncached(docx_path)
    if len(_CACHE) > 8:
        _CACHE.clear()
    _CACHE[key] = (geo, pages)
    return geo, pages


def _paginate_uncached(docx_path):
    geo, blocks = read_blocks(docx_path)
    inner_w = geo["w"] - geo["left"] - geo["right"]
    inner_h = geo["h"] - geo["top"] - geo["bottom"]
    pages = [[]]
    y = 0.0

    def new_page():
        pages.append([])
        return 0.0

    for block in blocks:
        if block["kind"] == "table":
            rows = block["rows"]
            if not rows:
                continue
            col_w = block["cols"]
            if not col_w or min(col_w) <= 0:
                n = max(len(r) for r in rows)
                col_w = [inner_w / float(n or 1)] * (n or 1)
            row_h = max(6.0, max((c[1] for r in rows for c in r), default=10.5) * 2 * MM_PER_PT)
            for row in rows:
                if y + row_h > inner_h + 0.01:
                    y = new_page()
                x = 0.0
                for ci, cell in enumerate(row):
                    text, size = cell
                    w = col_w[ci] if ci < len(col_w) else 20.0
                    pages[-1].append({"text": text.split("\n")[0], "face": "仿宋",
                                      "size": size, "bold": False, "color": "#000000",
                                      "x": x + 1.0, "y": y + 1.0, "align": "left",
                                      "w": max(4.0, w - 2.0), "cell": True})
                    x += w
                pages[-1].append({"text": "", "face": "", "size": 1, "bold": False,
                                  "color": "#000000", "x": 0, "y": y,
                                  "align": "left", "w": inner_w, "rule": True,
                                  "row_h": row_h})
                y += row_h
            y += 1.0
            continue

        if block["page_break"] and pages[-1]:
            y = new_page()
        y += block["before"]
        if block["blank"]:
            if y + block["line"] > inner_h + 0.01:
                y = new_page()
            y += block["line"]
            continue
        lines = _wrap(block, inner_w, geo)
        for li, line in enumerate(lines):
            line_h = block["line"]
            # 与 Word 对齐的判据：只要这一行的**顶边**还在版心内就敢排，
            # 最后一行可以压到版心下沿以下半个行高（Word 就是这么排的，
            # 差这半个行高，页数就会多出一页）。
            if y > inner_h - 0.01:
                y = new_page()
            if not line:
                y += line_h
                continue
            width_pt = _line_width_pt(line)
            width_mm = width_pt * MM_PER_PT
            avail = inner_w - block["left"] - block["right"]
            first_ind = max(0.0, block["first"]) if li == 0 else 0.0
            used_w = avail - first_ind
            squeeze = 1.0
            if width_mm > used_w + 0.01:
                squeeze = used_w / width_mm       # 压字距，别越出版心框
                width_mm = used_w
            if block["align"] == "center":
                x = block["left"] + max(0.0, (avail - width_mm) / 2.0)
            elif block["align"] == "right":
                x = block["left"] + max(0.0, avail - width_mm)
            else:
                x = block["left"] + first_ind
            # 逐字落位：一段里字号可能不同，行内又要压缩字距，只有逐字才排得准
            for ch, face, size, bold, color, w in line:
                pages[-1].append({"text": ch, "face": face, "size": size,
                                  "bold": bold, "color": color,
                                  "x": x, "y": y + max(0.0, (line_h - size * MM_PER_PT) / 2.0),
                                  "align": "left", "w": w * MM_PER_PT * squeeze})
                x += w * MM_PER_PT * squeeze
            y += line_h
        y += block["after"]
        if y > inner_h:                 # 段后距把内容顶出页面时，下一段换页
            y = new_page()
    return geo, pages


def page_count(docx_path):
    geo, pages = paginate(docx_path)
    return max(1, len(pages))


# ------------------------------------------------------------------ 画图
_font_cache = {}

# O17：字体对象的组合数天然有限（十几款字 × 几个字号 × 粗体），
# 但预览里字号会随缩放变，组合能上千。给个硬上限，超了整批清。
# 字体对象本身很轻，清空的代价只是重新 truetype() 几次，比无限留着划算。
FONT_CACHE_MAX = 512
_font_evictions = 0


def font_cache_stats():
    return {"条目": len(_font_cache), "上限": FONT_CACHE_MAX,
            "清空次数": _font_evictions}


# 非 Windows 上的回退字形：没有仿宋就用宋体，没有黑体就用无衬线。
# 预览只是"看个大概"，字形可以替，缺字不能替——缺字出来是一片方块。
_POSIX_FALLBACK = {
    "song": ("NotoSerifCJK-Regular.ttc", "NotoSansCJK-Regular.ttc",
             "uming.ttc", "ukai.ttc"),
    "kai": ("NotoSerifCJK-Regular.ttc", "ukai.ttc", "uming.ttc"),
    "hei": ("NotoSansCJK-Regular.ttc", "NotoSansCJK-Black.ttc", "uming.ttc"),
}
_POSIX_DIRS = ("/usr/share/fonts/opentype/noto", "/usr/share/fonts/truetype/noto",
               "/usr/share/fonts/truetype/arphic", "/usr/share/fonts", "/Library/Fonts")


def _posix_font(face):
    f = face or ""
    kind = "kai" if ("楷" in f) else ("hei" if ("黑" in f or "雅黑" in f) else "song")
    for d in _POSIX_DIRS:
        for fn in _POSIX_FALLBACK[kind]:
            path = os.path.join(d, fn)
            if os.path.exists(path):
                return path
    # 最后兜底：扫一遍系统里任一 CJK 字体，别返回空
    for d in _POSIX_DIRS:
        if not os.path.isdir(d):
            continue
        for fn in sorted(os.listdir(d)):
            if "CJK" in fn or fn.startswith(("uming", "ukai", "wqy")):
                return os.path.join(d, fn)
    return ""


def _font_file(face):
    base = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
    for key, fn in _FACE_FILE:
        if key in (face or ""):
            path = os.path.join(base, fn)
            if os.path.exists(path):
                return path
    for fn in ("simfang.ttf", "simsun.ttc", "simhei.ttf", "msyh.ttc"):
        path = os.path.join(base, fn)
        if os.path.exists(path):
            return path
    return _posix_font(face)


def _pil_font(face, size_pt, bold, px_per_mm):
    global _font_evictions
    size_px = max(6, int(round(size_pt * MM_PER_PT * px_per_mm)))
    key = (face, size_px, bool(bold))
    if key in _font_cache:
        return _font_cache[key]
    from PIL import ImageFont
    path = _font_file(face)
    font = None
    if path:
        try:
            font = ImageFont.truetype(path, size_px)
        except Exception:
            font = None
    if font is None:
        font = ImageFont.load_default()
    if len(_font_cache) >= FONT_CACHE_MAX:      # O17：到顶整批清
        _font_cache.clear()
        _font_evictions += 1
    _font_cache[key] = font
    return font


def render_page(docx_path, page, box_w, box_h, max_px_per_mm=4.2):
    """画第 page 页（从 1 开始）；返回 (PIL 图, 总页数)"""
    geo, pages = paginate(docx_path)
    total = max(1, len(pages))
    page = max(1, min(int(page), total))
    from PIL import Image, ImageDraw
    scale = min(box_w / geo["w"], box_h / geo["h"])
    scale = max(0.6, min(scale, max_px_per_mm))
    W = max(80, int(round(geo["w"] * scale)))
    H = max(80, int(round(geo["h"] * scale)))
    img = Image.new("RGB", (W, H), "#FFFFFF")
    dr = ImageDraw.Draw(img)

    def px(mm):
        return mm * scale

    # 版心框：虚线，淡灰，标出版心范围
    left, top = px(geo["left"]), px(geo["top"])
    right, bottom = px(geo["w"] - geo["right"]), px(geo["h"] - geo["bottom"])
    dash, gap, x0 = 4.0, 3.0, left
    while x0 < right:
        dr.line([(x0, top), (min(x0 + dash, right), top)], fill="#C9C9C9")
        dr.line([(x0, bottom), (min(x0 + dash, right), bottom)], fill="#C9C9C9")
        x0 += dash + gap
    y0 = top
    while y0 < bottom:
        dr.line([(left, y0), (left + 0, min(y0 + dash, bottom))], fill="#C9C9C9")
        dr.line([(right, y0), (right, min(y0 + dash, bottom))], fill="#C9C9C9")
        y0 += dash + gap

    for it in pages[page - 1]:
        if it.get("rule"):
            yy = px(geo["top"] + it["y"])
            dr.line([(px(geo["left"]), yy), (px(geo["left"] + it["w"]), yy)],
                    fill="#000000", width=max(1, int(scale * 0.4)))
            continue
        text = it["text"]
        if not text:
            continue
        font = _pil_font(it["face"], it["size"], it["bold"], scale)
        dr.text((px(geo["left"] + it["x"]), px(geo["top"] + it["y"])),
                text, font=font, fill=it["color"])
    return img, total
