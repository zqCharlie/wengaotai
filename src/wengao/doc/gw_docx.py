# -*- coding: utf-8 -*-
"""Word 写入层：所有「往 docx 里写东西」的动作都在这里。

上层只给「这段是什么、按哪套标准」，不给 XML；本层不认识公文语义，
也不知道结构是怎么判出来的。与 gw_engine 的关系是单向的：
gw_engine → gw_docx，反过来不行（`回归\test_layers.py` 会盯着）。

干净的 python-docx 只覆盖一部分需求（行距网格、边框线、VML 装订线、
域代码页码都没有现成 API），所以这里出现 qn / OxmlElement 是正常的；
但**格式数值不在这里**，一律从 cfg（规则\出厂规则.json）取。
"""

import math
import os
import re
import shutil
import tempfile

from docx.shared import Mm, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml.ns import qn
from docx.oxml import OxmlElement

from wengao.infra import gw_config as CFG
from wengao.infra import gw_atomic as ATOMIC
from wengao.doc.gw_parse import RE_WENHAO, ORG_WORDS, inline_h2_cut, is_header_part
from wengao.doc import gw_layout as LAYOUT


FONT_ALIAS = {
    "仿宋_GB2312": ("fs_gb2312", "simfang"),
    "仿宋": ("simfang",),
    "黑体": ("simhei",),
    "楷体_GB2312": ("kaisu_gb2312", "simkai"),
    "楷体": ("simkai",),
    "华文楷体": ("stkaiti",),
    "宋体": ("simsun",),
    "方正小标宋简体": ("fzxbsjw", "fzxbs"),
}


STEM_CANON = {
    "fs_gb2312": "仿宋_GB2312", "simfang": "仿宋", "simhei": "黑体",
    "kaisu_gb2312": "楷体_GB2312", "simkai": "楷体", "stkaiti": "华文楷体",
    "simsun": "宋体", "fzxbsjw": "方正小标宋简体", "fzxbs": "方正小标宋简体",
}

# 段落形态的正则与词表在 gw_parse 里定义，这里直接引用（见文件头的 import），
# 排版与校验共用同一套判断。


# ---------------------------------------------------------------- 字体探测

# O17：进程内字体缓存。`None` 表示「还没扫过」；`(None, None)` 表示「扫过但
# 本机不知道」（非 Windows 或注册表读不动）——两者语义不同，不能混。
_FONT_CACHE = None
_FONT_SCANS = 0


def installed_fonts(force=False):
    """本机装了哪些字。

    返回值是 (names, stems)。**非 Windows 或探测失败时返回 (None, None)**，
    表示"不知道"，而不是"一款都没有"。曾经这里返回空集合，下游 pick_font 把
    空集合当成"全都没装、那就用第一款"，界面于是把标准字体名当成"已装"，
    在缺字的机器上谎报"字体与国标一致"——这条是按 P0 修的，别再改回空集合。

    O17：每次调用都枚举 HKLM/HKCU 两个注册表键，而 `main.py` / `gw_check` /
    `gw_diag` / `gw_engine` 会在多处重复调它——打开一次软件能扫十几次。
    现在按进程缓存，`force=True` 或 `refresh_fonts()` 才重扫。
    **缓存的是「本次进程看到的字体」，不是永久真相**：用户装完字体点「刷新」
    或设置页刷新时会调 `refresh_fonts()`，所以不会出现「装了还是说没装」。
    """
    global _FONT_CACHE, _FONT_SCANS
    if not force and _FONT_CACHE is not None:
        return _FONT_CACHE
    names, stems = set(), set()
    try:
        import winreg
    except ImportError:
        # 非 Windows：把「不知道」也缓存起来，避免每次都走异常分支
        _FONT_CACHE = (None, None)
        _FONT_SCANS += 1
        return _FONT_CACHE
    key = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts"
    for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            with winreg.OpenKey(root, key) as k:
                i = 0
                while True:
                    try:
                        n, v, _ = winreg.EnumValue(k, i)
                    except OSError:
                        break
                    i += 1
                    names.add(n.split(" (")[0].strip().lower())
                    fn = os.path.splitext(os.path.basename(str(v)))[0].lower()
                    names.add(fn)
                    stems.add(fn)
        except OSError:
            continue
    got = (None, None) if not names else (names, stems)
    _FONT_CACHE = got
    _FONT_SCANS += 1
    return got


def refresh_fonts():
    """丢掉字体缓存并立刻重扫。字体装完、手动「刷新字体」时调它。"""
    global _FONT_CACHE
    _FONT_CACHE = None
    return installed_fonts(force=True)


def font_cache_state():
    """给诊断/测试看：(是否已缓存, 真正扫过的次数)。"""
    return (_FONT_CACHE is not None, _FONT_SCANS)


def pick_font(cands, fonts):
    names, stems = fonts or (None, None)
    if not names:            # None 或空：本机字体情况未知，按标准字体名写，交渲染端
        return cands[0]
    for c in cands:
        if c.lower() in names:
            return c
        for alias in FONT_ALIAS.get(c, ()):
            if alias in stems or alias in names:
                return STEM_CANON.get(alias, c)
    return cands[-1]


# 字体角色：标准里要哪几款字、缺了会落到哪、界面与报告都按这张表说话
FONT_ROLES = (("正文", "font_body"), ("标题", "font_title"),
              ("一级标题", "font_h1"), ("二级标题", "font_h2"),
              ("三级标题", "font_h3"), ("页码", "font_pagenum"))


def font_plan(cfg, fonts=None):
    """逐项报告：这个标准要什么字体、本机实际会落哪个、是不是正牌

    state: ok=正牌装了；near=用同族近似字体（字号字宽略差）；miss=只能落到最后的兜底
    """
    fonts = fonts if fonts is not None else installed_fonts()
    unknown = (not fonts) or (fonts[0] is None)
    rows = []
    for label, key in FONT_ROLES:
        cands = list(cfg.get(key) or [])
        if not cands:
            continue
        want = cands[0]
        got = pick_font(cands, fonts)
        if unknown:
            state = "unknown"
        elif got == want:
            state = "ok"
        elif got in cands[:-1]:
            state = "near"
        else:
            state = "miss"
        rows.append({"label": label, "key": key, "want": want, "got": got,
                     "state": state, "ok": state == "ok"})
    return rows


def missing_fonts(plan=None, cfg=None, fonts=None):
    """缺哪些字、各自落到什么：按字体去重（同一款字可能被几个角色共用）"""
    plan = plan if plan is not None else font_plan(cfg or {}, fonts)
    out = []
    for r in plan:
        # unknown = 本机没探测到（非 Windows），既不能说"降级"也不能说"一致"
        if r["state"] in ("ok", "unknown"):
            continue
        row = (r["want"], r["got"], r["state"])
        if row not in out:
            out.append(row)
    return out


def stamp_font_note(doc, plan=None, cfg=None, fonts=None):
    """把降级清单写进文档属性「备注」，不碰正文；已有我们写的行先摘掉再写"""
    rows = missing_fonts(plan, cfg, fonts)
    if not rows:
        return ""
    line = "字体降级：" + "；".join("%s→%s" % (w, g) for w, g, _s in rows)
    try:
        cp = doc.core_properties
        old = (cp.comments or "").strip()
        keep = [x for x in old.split("\n") if x and not x.startswith("字体降级：")]
        keep.append(line)
        cp.comments = "\n".join(keep)
    except Exception:
        return ""
    return line


def cjk_font_list():
    """给界面用的中文字体清单"""
    names, _ = installed_fonts()
    key = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts"
    cn = []
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key) as k:
            i = 0
            while True:
                try:
                    n, _, _ = winreg.EnumValue(k, i)
                except OSError:
                    break
                i += 1
                base = n.split(" (")[0].strip()
                if re.search(r"[\u4e00-\u9fff]", base):
                    cn.append(base)
    except Exception:
        pass
    for n in ("宋体", "黑体", "仿宋", "仿宋_GB2312", "楷体", "楷体_GB2312", "微软雅黑",
              "方正小标宋简体", "华文楷体", "华文宋体", "思源宋体", "思源黑体"):
        if n not in cn:
            cn.append(n)
    return sorted(set(cn), key=lambda s: (len(s), s))


# ---------------------------------------------------------------- 底层写入

def set_run_font(run, cn_font, size_pt, bold=None, latin="Times New Roman", italic=False):
    run.font.name = latin
    rPr = run._element.get_or_add_rPr()
    rFonts = rPr.find(qn("w:rFonts"))
    if rFonts is None:
        rFonts = OxmlElement("w:rFonts")
        rPr.insert(0, rFonts)
    rFonts.set(qn("w:ascii"), latin)
    rFonts.set(qn("w:hAnsi"), latin)
    rFonts.set(qn("w:eastAsia"), cn_font)
    rFonts.set(qn("w:cs"), latin)
    run.font.size = Pt(size_pt)
    if bold is not None:
        run.font.bold = bold
    # 斜体由样式开关决定（正文/标题的「加斜」），默认关闭与旧版一致
    run.font.italic = bool(italic)
    run.font.underline = False
    run.font.color.rgb = RGBColor(0, 0, 0)
    run.font.highlight_color = None


def set_indent(p, first_chars=None, left_chars=None, right_chars=None, clear_left=True,
               size=12.0):
    """缩进按「字」写：firstLineChars=200 是权威值，firstLine 按**本段字号**换算成缇。

    以前这里固定按 12 磅/字换算，正文 16 磅时 2 字缩进写成 480 缇（=24 磅=1.5 字），
    与 firstLineChars=200 自相矛盾，只认 firstLine 的渲染器会缩成 1.5 字（P3-1）。
    """
    pPr = p._p.get_or_add_pPr()
    ind = pPr.find(qn("w:ind"))
    if ind is None:
        ind = OxmlElement("w:ind")
        pPr.append(ind)
    attrs = ("w:firstLineChars", "w:firstLine", "w:hangingChars", "w:hanging")
    if clear_left:
        attrs += ("w:leftChars", "w:left", "w:rightChars", "w:right")
    for a in attrs:
        q = qn(a)
        if q in ind.attrib:
            del ind.attrib[q]
    unit = float(size) * 20.0        # 一字 = 字号磅 × 20 缇
    if first_chars is not None:
        if first_chars < 0:                      # 负数＝悬挂缩进，回行右移
            ind.set(qn("w:hangingChars"), str(int(round(-first_chars * 100))))
            ind.set(qn("w:hanging"), str(int(round(-first_chars * unit))))
        else:
            ind.set(qn("w:firstLineChars"), str(int(round(first_chars * 100))))
            ind.set(qn("w:firstLine"), str(int(round(first_chars * unit))))
    if left_chars is not None:
        ind.set(qn("w:leftChars"), str(int(round(left_chars * 100))))
        ind.set(qn("w:left"), str(int(round(left_chars * unit))))
    if right_chars is not None:
        ind.set(qn("w:rightChars"), str(int(round(right_chars * 100))))
        ind.set(qn("w:right"), str(int(round(right_chars * unit))))


def _line_twips(p, pt):
    """固定行距写进 XML 时逐位精确：python-docx 的 Pt() 会四舍五入到 twips，
    28.99pt 被写成 580（=29.0pt），22×580=12760 twips 仍超版心 12755.9，
    每面就少一行。这里向下取整到 579，22 行才真的放得下。"""
    pPr = p._p.get_or_add_pPr()
    sp = pPr.find(qn("w:spacing"))
    if sp is None:
        sp = OxmlElement("w:spacing")
        pPr.append(sp)
    sp.set(qn("w:line"), str(int(pt * 20)))
    sp.set(qn("w:lineRule"), "exact")


def set_para(p, cfg, space_before=0.0, space_after=0.0, align=None):
    pf = p.paragraph_format
    if cfg["line_mode"] == "multiple":
        pf.line_spacing = float(cfg["line_value"])
    else:
        pf.line_spacing = Pt(float(cfg["line_value"]))
        _line_twips(p, float(cfg["line_value"]))
    pf.space_before = Pt(space_before)
    pf.space_after = Pt(space_after)
    pf.left_indent = None
    pf.right_indent = None
    pf.first_line_indent = None
    if align is not None:
        p.alignment = align
    pf.widow_control = True   # 孤行控制：段首/段尾单行不留在页边界
    pPr = p._p.get_or_add_pPr()
    for tag in ("w:autoSpaceDE", "w:autoSpaceDN"):
        el = pPr.find(qn(tag))
        if el is None:
            el = OxmlElement(tag)
            pPr.append(el)
        el.set(qn("w:val"), "0")


def fld_run(par, ftype=None, instr=None, text=None):
    r = par.add_run()
    if ftype:
        el = OxmlElement("w:fldChar")
        el.set(qn("w:fldCharType"), ftype)
        r._r.append(el)
    elif instr is not None:
        el = OxmlElement("w:instrText")
        el.set(qn("xml:space"), "preserve")
        el.text = instr
        r._r.append(el)
    elif text is not None:
        el = OxmlElement("w:t")
        el.set(qn("xml:space"), "preserve")
        el.text = text
        r._r.append(el)
    return r


# ---------------------------------------------------------------- 文档级

def setup_section(sec, cfg):
    m = cfg["margins_mm"]
    pw = float(cfg["paper_w_mm"])
    ph = float(cfg["paper_h_mm"])
    try:
        landscape = (sec.page_width or 0) > (sec.page_height or 0)
    except Exception:
        landscape = False
    if landscape:  # 横版页（常见于附表）保持横版，只换纸张尺寸
        sec.page_width = Mm(ph)
        sec.page_height = Mm(pw)
    else:
        sec.page_width = Mm(pw)
        sec.page_height = Mm(ph)
    sec.top_margin = Mm(m["top"])
    sec.bottom_margin = Mm(m["bottom"])
    sec.left_margin = Mm(m["left"])
    sec.right_margin = Mm(m["right"])
    sec.header_distance = Mm(cfg["header_mm"])
    sec.footer_distance = Mm(cfg["footer_mm"])
    set_doc_grid(sec, cfg)


def set_doc_grid(sec, cfg):
    """按「每页行数」写文档网格（docGrid）。

    grid_lines 为 0 时不写，保持原样。写的时候 type 取 lines（只控行，不控字），
    linePitch 由版心高度除以行数得来——这样 Word 的「文档网格」页签里看到的
    每页行数与校验器算的一致，不会一个说 22 一个说 27。
    """
    try:
        n = int(cfg.get("grid_lines") or 0)
    except Exception:
        n = 0
    if n <= 0:
        return
    m = cfg["margins_mm"]
    h_pt = (float(cfg["paper_h_mm"]) - float(m["top"]) - float(m["bottom"])) * MM2PT
    if h_pt <= 0:
        return
    # 向下取整：round 会得到 580，22×580=12760 > 版心 12755.9，Word 照样挤掉一行
    pitch = int(h_pt / n * 20)             # linePitch 的单位是 1/20 磅
    sect = sec._sectPr
    grid = sect.find(qn("w:docGrid"))
    if grid is None:
        grid = OxmlElement("w:docGrid")
        sect.append(grid)                  # docGrid 是 sectPr 的最后一个子元素
    grid.set(qn("w:type"), "lines")
    grid.set(qn("w:linePitch"), str(pitch))


def _clear_footer(footer):
    """清掉页脚原有内容和残留的旧页码，只留一个空段落"""
    footer.is_linked_to_previous = False
    paras = list(footer.paragraphs)
    for p in paras[1:]:
        p._p.getparent().remove(p._p)
    if not footer.paragraphs:
        p = footer.add_paragraph()
    else:
        p = footer.paragraphs[0]
    for r in list(p.runs):
        r._r.getparent().remove(r._r)
    return p


def setup_page_number(doc, cfg, fonts):
    pos = cfg.get("page_pos", "odd_even")
    settings = doc.settings.element
    need_even = (pos == "odd_even")
    if need_even and settings.find(qn("w:evenAndOddHeaders")) is None:
        settings.append(OxmlElement("w:evenAndOddHeaders"))

    cn = pick_font(cfg["font_pagenum"], fonts)

    def fill(footer, align, side):
        p = _clear_footer(footer)
        p.alignment = align
        set_para(p, cfg)
        set_indent(p, left_chars=1 if side == "left" else 0,
                   right_chars=1 if side == "right" else 0)
        parts = [
            fld_run(p, text="— " if need_even else ""),
            fld_run(p, ftype="begin"),
            fld_run(p, instr=" PAGE "),
            fld_run(p, ftype="separate"),
            fld_run(p, text="1"),
            fld_run(p, ftype="end"),
            fld_run(p, text=" —" if need_even else ""),
        ]
        for r in parts:
            set_run_font(r, cn, cfg["size_pagenum"])

    for sec in doc.sections:
        try:
            odd_right = (sec.footer, WD_ALIGN_PARAGRAPH.RIGHT, "right")
            first = getattr(sec, "first_page_footer", None)
            if need_even:
                fill(*odd_right)
                fill(sec.even_page_footer, WD_ALIGN_PARAGRAPH.LEFT, "left")
            elif pos == "right":
                fill(*odd_right)
            else:
                fill(sec.footer, WD_ALIGN_PARAGRAPH.CENTER, None)
            # 首页不同时，首页也要有页码
            if first is not None and getattr(sec, "different_first_page_header_footer", False):
                if need_even:
                    fill(first, WD_ALIGN_PARAGRAPH.RIGHT, "right")
                elif pos == "right":
                    fill(first, WD_ALIGN_PARAGRAPH.RIGHT, "right")
                else:
                    fill(first, WD_ALIGN_PARAGRAPH.CENTER, None)
        except Exception:
            continue


def drop_numbering(p):
    pPr = p._p.pPr
    if pPr is None:
        return
    numPr = pPr.find(qn("w:numPr"))
    if numPr is not None:
        pPr.remove(numPr)


CN_DIGITS = "〇一二三四五六七八九"
CN_FIN = "零壹贰叁肆伍陆柒捌玖"


def _cn_num(n, digits=CN_DIGITS):
    """阿拉伯数字转中文小写：1→一，12→十二，105→一百零五"""
    if n <= 0:
        return digits[0]
    if n < 10:
        return digits[n]
    if n < 20:
        return "十" + (digits[n % 10] if n % 10 else "")
    if n < 100:
        s = digits[n // 10] + "十"
        return s + (digits[n % 10] if n % 10 else "")
    if n < 1000:
        s = digits[n // 100] + "百"
        rest = n % 100
        if rest == 0:
            return s
        if rest < 10:
            return s + "零" + digits[rest]
        return s + _cn_num(rest)
    if n < 10000:
        s = digits[n // 1000] + "千"
        rest = n % 1000
        if rest == 0:
            return s
        if rest < 100:
            return s + "零" + _cn_num(rest)
        return s + _cn_num(rest)
    return str(n)


ROMAN = ((1000, "M"), (900, "CM"), (500, "D"), (400, "CD"), (100, "C"), (90, "XC"),
         (50, "L"), (40, "XL"), (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I"))


def _num_str(fmt, n):
    fmt = (fmt or "decimal").strip()
    try:
        n = int(n)
    except Exception:
        n = 1
    if fmt in ("chineseCounting", "chineseCountingThousand", "ideographDigital",
               "taiwaneseCounting", "japaneseCounting"):
        return _cn_num(n)
    if fmt in ("chineseLegalSimplified", "taiwaneseCountingThousand"):
        return "".join(CN_FIN[int(c)] if c.isdigit() else c for c in str(n))
    if fmt == "decimalZero":
        return "%02d" % n
    if fmt in ("upperRoman", "lowerRoman"):
        out, rest = "", n
        for v, s in ROMAN:
            while rest >= v:
                out += s
                rest -= v
        return out if fmt == "upperRoman" else out.lower()
    if fmt in ("upperLetter", "lowerLetter"):
        s = chr(ord("A") + (n - 1) % 26) * ((n - 1) // 26 + 1)
        return s if fmt == "upperLetter" else s.lower()
    if fmt in ("decimalEnclosedCircle", "decimalEnclosedCircleChinese",
               "decimalEnclosedFullstop", "decimalEnclosedParen"):
        if 1 <= n <= 20:
            ch = chr(0x2460 + n - 1)  # ①
            if fmt == "decimalEnclosedParen":
                return "(%d)" % n
            return ch
        return str(n)
    if fmt == "ideographTraditional":
        return "甲乙丙丁戊己庚辛壬癸"[(n - 1) % 10]
    if fmt == "ideographZodiac":
        return "子丑寅卯辰巳午未申酉戌亥"[(n - 1) % 12]
    return str(n)


class Numbering(object):
    """把 Word 自动编号还原成文本——不然去掉 numPr 后序号会整条消失"""

    def __init__(self, doc):
        self.levels = {}
        self.count = {}
        try:
            root = doc.part.numbering_part.element
        except Exception:
            return
        if root is None:
            return
        abstract = {}
        for an in root.findall(qn("w:abstractNum")):
            aid = an.get(qn("w:abstractNumId"))
            lv = {}
            for l in an.findall(qn("w:lvl")):
                ilvl = int(l.get(qn("w:ilvl")) or 0)
                f = l.find(qn("w:numFmt"))
                t = l.find(qn("w:lvlText"))
                s = l.find(qn("w:start"))
                lv[ilvl] = (f.get(qn("w:val")) if f is not None else "decimal",
                            t.get(qn("w:val")) if t is not None else "%%%d" % (ilvl + 1),
                            int(s.get(qn("w:val"))) if s is not None else 1)
            abstract[aid] = lv
        for num in root.findall(qn("w:num")):
            nid = num.get(qn("w:numId"))
            aid_el = num.find(qn("w:abstractNumId"))
            aid = aid_el.get(qn("w:val")) if aid_el is not None else None
            lv = dict(abstract.get(aid, {}))
            for ov in num.findall(qn("w:lvlOverride")):
                ilvl = int(ov.get(qn("w:ilvl")) or 0)
                so = ov.find(qn("w:startOverride"))
                if so is not None and ilvl in lv:
                    fmt, txt, _ = lv[ilvl]
                    lv[ilvl] = (fmt, txt, int(so.get(qn("w:val"))))
            self.levels[nid] = lv

    def resolve(self, p):
        """找出段落实际生效的编号：优先段落自身的 numPr，其次沿样式链往上找（List Number 这类）"""
        numPr = None
        from_style = False
        pPr = p._p.pPr
        if pPr is not None:
            numPr = pPr.find(qn("w:numPr"))
        if numPr is None:
            style = p.style
            seen = 0
            while style is not None and seen < 6:
                seen += 1
                try:
                    spPr = style.element.find(qn("w:pPr"))
                except Exception:
                    spPr = None
                if spPr is not None:
                    numPr = spPr.find(qn("w:numPr"))
                    if numPr is not None:
                        from_style = True
                        break
                style = style.base_style
        if numPr is None:
            return None
        nid_el = numPr.find(qn("w:numId"))
        ilvl_el = numPr.find(qn("w:ilvl"))
        nid = nid_el.get(qn("w:val")) if nid_el is not None else None
        ilvl = int(ilvl_el.get(qn("w:val"))) if ilvl_el is not None else 0
        if not nid or nid == "0":
            return None
        if ilvl not in (self.levels.get(nid) or {}):
            return None
        return (nid, ilvl, from_style)

    def label(self, res):
        nid, ilvl, _ = res
        lv = self.levels.get(nid) or {}
        fmt, txt, start = lv[ilvl]
        if (fmt or "") in ("bullet", "none", "picture"):
            return None
        cnt = self.count.setdefault(nid, {})
        cnt[ilvl] = start if ilvl not in cnt else cnt[ilvl] + 1
        for deep in [k for k in list(cnt) if k > ilvl]:
            del cnt[deep]
        out = txt or ("%%%d" % (ilvl + 1))
        for k in range(0, ilvl + 1):
            f2, _, s2 = lv.get(k, ("decimal", "", 1))
            out = out.replace("%%%d" % (k + 1), _num_str(f2, cnt.get(k, s2)))
        return out


def _cancel_style_numbering(p):
    """样式自带的编号用 numId=0 就地关掉，否则编号会出现两次"""
    pPr = p._p.get_or_add_pPr()
    old = pPr.find(qn("w:numPr"))
    if old is not None:
        pPr.remove(old)
    numPr = OxmlElement("w:numPr")
    nid = OxmlElement("w:numId")
    nid.set(qn("w:val"), "0")
    numPr.append(nid)
    pPr.insert(0, numPr)


def expand_numbering(paras, doc, skip=None):
    """把自动编号写回文字（缩进交给格式），返回被还原的段数"""
    skip = skip or set()
    numbering = Numbering(doc)
    done = 0
    for i, p in enumerate(paras):
        if i in skip:
            continue
        res = numbering.resolve(p)
        if not res:
            continue
        label = numbering.label(res)
        nid, ilvl, from_style = res
        drop_numbering(p)
        if from_style:
            _cancel_style_numbering(p)
        if not label:
            done += 1
            continue
        text = p.text
        already = (not text) or (text[:1] in "、．.）)") or label.endswith(("、", "．", ".", "）", ")"))
        full = label + ("" if already else " ") + text.lstrip(SPACE_CHARS)
        if p.runs:
            p.runs[0].text = full
            for r in p.runs[1:]:
                r.text = ""
        else:
            p.add_run(full)
        done += 1
    return done


# ---------------------------------------------------------------- 版头（红头）

RED_TEXT = RGBColor(0xFF, 0x00, 0x00)
RED_HEX = "FF0000"
RED_HEXES = ("FF0000", "FE0000", "FA0000", "E60012", "C00000", "CC0000", "D9001B", "A63428")
MM2PT = 72.0 / 25.4


def _para_has_red(p):
    """段落里是否带红字或红色分隔线——用来认出原文已有的红头"""
    for r in p.runs:
        rPr = r._r.rPr
        if rPr is None:
            continue
        c = rPr.find(qn("w:color"))
        if c is not None and (c.get(qn("w:val")) or "").upper() in RED_HEXES:
            return True
    pPr = p._p.pPr
    if pPr is not None:
        pBdr = pPr.find(qn("w:pBdr"))
        if pBdr is not None:
            for side in ("w:bottom", "w:top"):
                el = pBdr.find(qn(side))
                if el is not None and (el.get(qn("w:color")) or "").upper() in RED_HEXES:
                    return True
    return False


def _red_header_candidate(p, t):
    """红字段落到底是「红头」还是「手误刷红的标题」——只有机关标志/文号/签发人才算红头"""
    if not _para_has_red(p):
        return False
    if RE_WENHAO.match(t) or t.startswith("签发人"):
        return True
    if t.endswith("文件") and len(t) <= 30:
        return True
    return len(t) <= 20 and any(w in t for w in ORG_WORDS)


def strip_existing_header(doc):
    """删掉原文开头的版头区块，免得和新版头叠成两套。

    区块从第一段起算，凡属于版头的都删：红字红头、份号、密级、紧急程度、
    文号（后面常接一个制表符写签发人）、签发人、单独的★。碰到第一段不属于
    版头的就停——正文一个字不动。
    """
    removed = 0
    started = False
    for p in list(doc.paragraphs):
        t = p.text.strip()
        if not t:
            if started:
                p._p.getparent().remove(p._p)
            continue
        part = is_header_part(t)
        if _para_has_red(p) or part or (started and (RE_WENHAO.match(t) or t.startswith("签发人"))):
            p._p.getparent().remove(p._p)
            removed += 1
            started = True
        else:
            break
    return removed


_BORDER_ORDER = ("w:top", "w:left", "w:bottom", "w:right", "w:between", "w:bar")


def _side_border(p, side="bottom", color=RED_HEX, sz=12, space=0):
    """给段落加一条横线（上/下），线宽按八分之一磅算，与版心等宽。

    side 取 "top" 或 "bottom"：版记的上线走 top、末条线走 bottom，
    红色分隔线也走 bottom——都是同一个实现，省得两套写法慢慢走样。
    """
    pPr = p._p.get_or_add_pPr()
    pBdr = pPr.find(qn("w:pBdr"))
    if pBdr is None:
        pBdr = OxmlElement("w:pBdr")
        successors = ("w:shd", "w:tabs", "w:suppressAutoHyphens", "w:kinsoku", "w:wordWrap",
                      "w:overflowPunct", "w:topLinePunct", "w:autoSpaceDE", "w:autoSpaceDN",
                      "w:bidi", "w:adjustRightInd", "w:snapToGrid", "w:spacing", "w:ind",
                      "w:contextualSpacing", "w:mirrorIndents", "w:suppressOverlap", "w:jc",
                      "w:textDirection", "w:textAlignment", "w:textboxTightWrap",
                      "w:outlineLvl", "w:divId", "w:cnfStyle", "w:rPr", "w:sectPr",
                      "w:pPrChange")
        for s in successors:
            el = pPr.find(qn(s))
            if el is not None:
                el.addprevious(pBdr)
                break
        else:
            pPr.append(pBdr)
    tag = "w:" + side
    el = pBdr.find(qn(tag))
    if el is None:
        el = OxmlElement(tag)
        rank = _BORDER_ORDER.index(tag)
        for child in list(pBdr):
            local = "w:" + child.tag.split("}")[-1]
            if local in _BORDER_ORDER and _BORDER_ORDER.index(local) > rank:
                child.addprevious(el)
                break
        else:
            pBdr.append(el)
    el.set(qn("w:val"), "single")
    el.set(qn("w:sz"), str(sz))
    el.set(qn("w:space"), str(space))
    el.set(qn("w:color"), color)
    return el


def _bottom_border(p, color=RED_HEX, sz=12, space=0):
    """给段落加一条下边框（红色分隔线就走这条，打印出来是实线）"""
    return _side_border(p, "bottom", color, sz, space)


def _em_width(text):
    """粗估一段文字占几个正文字宽（中文算 1，西文算 0.56）"""
    return sum(1.0 if ord(ch) > 127 else 0.56 for ch in text)


def split_orgs(raw):
    """发文机关标志拆分：一家就一项；联合行文可用「、」「，」「/」或换行分隔"""
    t = (raw or "").strip()
    if not t:
        return []
    parts = re.split(r"[、，,/／\n\s\u3000]+", t)
    return [x.strip() for x in parts if x.strip()]


def build_header(doc, cfg, fonts, log=print):
    """按 GB/T 9704 版头要素生成：份号 / 密级 / 紧急程度 → 机关标志 → 文号（签发人）→ 红色分隔线"""
    h = cfg.get("header") or {}
    if not h.get("enabled"):
        return 0
    hd = cfg["版头"]
    # 与正文行距同一把尺子：先落到 twips 再换回磅，段前"空一行"才真的等于一行
    line_pt = ((int(float(cfg["line_value"]) * 20) / 20.0)
               if cfg["line_mode"] == "fixed"
               else float(cfg["size_body"]) * float(cfg["line_value"]))
    text_w = (float(cfg["paper_w_mm"]) - cfg["margins_mm"]["left"]
              - cfg["margins_mm"]["right"]) * MM2PT
    hd_size = float(hd["要素字号_磅"])
    f_org_cands = list(cfg.get("font_header") or cfg["font_title"])
    if (h.get("font") or "").strip():
        f_org_cands = [h["font"].strip()] + f_org_cands
    f_org = pick_font(f_org_cands, fonts)
    f_body = pick_font(cfg["font_body"], fonts)
    f_hei = pick_font(cfg["font_h1"], fonts)
    f_kai = pick_font(cfg["font_h2"], fonts)
    org_bold = "小标宋" not in f_org

    made = []

    def newp():
        p = doc.add_paragraph()
        made.append(p._p)
        return p

    # 份号、密级和保密期限、紧急程度：版心左上角依次三行，三号黑体
    used_lines = 0
    for key in ("fenhao", "miji", "jinji"):
        val = (h.get(key) or "").strip()
        if not val:
            continue
        p = newp()
        set_para(p, cfg, 0, 0, WD_ALIGN_PARAGRAPH.LEFT)
        set_indent(p, left_chars=0, first_chars=0)
        set_run_font(p.add_run(val), f_hei, hd_size, False)
        used_lines += 1

    # 发文机关标志：红色小标宋，居中；上边缘距版心上边缘默认 35mm（上行文一般 80mm）
    orgs = split_orgs((h.get("org") or ""))
    if orgs:
        # 联合行文：多家机关各占一行，主办机关在上一行（比下一行略大是美国式？
        # 不，国标是「主办机关在首行、各机关名称等宽排」，这里按首行略大处理）
        pad_mm = float(h.get("pad_top_mm") if h.get("pad_top_mm") is not None else hd["上留白_mm"])
        pad_pt = max(0.0, pad_mm * MM2PT - used_lines * line_pt)
        lo, hi = float(hd["机关标志最小_磅"]), float(hd["机关标志最大_磅"])
        for k, name in enumerate(orgs):
            p = newp()
            set_para(p, cfg, pad_pt if k == 0 else 0, 0, WD_ALIGN_PARAGRAPH.CENTER)
            set_indent(p, left_chars=0, first_chars=0)
            p.paragraph_format.line_spacing = 1.0
            size = float(h.get("org_size") or 0)
            if size <= 0:
                # 联合行文时每家按 1/n 宽度算字号，避免并排放不下
                share = float(hd["机关标志宽占比"]) / max(1.0, math.sqrt(len(orgs)))
                size = text_w * share / max(1.0, _em_width(name))
                if hi > lo:
                    size = max(lo, min(hi, size))
                else:
                    size = lo
            r = p.add_run(name)
            set_run_font(r, f_org, size, org_bold)
            r.font.color.rgb = RED_TEXT

    # 发文字号（机关代字〔年份〕序号号）
    zh = (h.get("zh") or "").strip()
    year = (h.get("year") or "").strip()
    num = (h.get("num") or "").strip()
    qfr = (h.get("qfr") or "").strip()
    wen = ""
    if num:
        wen = ("%s〔%s〕%s号" % (zh, year, num)) if zh else "〔%s〕%s号" % (year, num)
    elif zh:
        wen = zh
    if wen:
        p = newp()
        set_para(p, cfg, line_pt * float(hd["文号段前_行"]), 0,
                 WD_ALIGN_PARAGRAPH.LEFT if qfr else WD_ALIGN_PARAGRAPH.CENTER)
        if qfr:
            set_indent(p, left_chars=1, first_chars=0)
            p.paragraph_format.tab_stops.add_tab_stop(
                Pt(text_w - float(hd["签发人右距_磅"])), WD_TAB_ALIGNMENT.RIGHT)
            set_run_font(p.add_run(wen), f_body, hd_size)
            set_run_font(p.add_run("\t签发人："), f_body, hd_size)
            set_run_font(p.add_run(qfr), f_kai, hd_size)
        else:
            set_indent(p, left_chars=0, first_chars=0)
            set_run_font(p.add_run(wen), f_body, hd_size)

    # 红色分隔线与版心等宽；上行文中间加一颗五角星
    p = newp()
    set_para(p, cfg, float(hd["红线段前_mm"]) * MM2PT, 0, WD_ALIGN_PARAGRAPH.CENTER)
    set_indent(p, left_chars=0, first_chars=0)
    if h.get("star"):
        r = p.add_run("★")
        set_run_font(r, f_org, hd_size, False)
        r.font.color.rgb = RED_TEXT
        p.paragraph_format.line_spacing = Pt(float(hd["五角星行距_磅"]))
        p.paragraph_format.space_before = Pt(float(hd["五角星段前_mm"]) * MM2PT)
    else:
        p.paragraph_format.line_spacing = Pt(1)
    p.paragraph_format.space_after = Pt(0)
    _bottom_border(p, RED_HEX, int(hd["红线粗_八分之一磅"]), 0)

    body = doc.element.body
    for i, el in enumerate(made):
        body.remove(el)
        body.insert(i, el)
    log("  已生成版头 %d 段（机关标志：%s）" % (len(made), "、".join(orgs) or "无"))
    return len(made)


def build_tail(doc, cfg, fonts, log=print):
    """版记：抄送机关、印发机关和印发日期，上下两条与版心等宽的细线。

    版记在国标里要贴着版心下边缘，但那需要知道最后一页还剩多少高度，
    python-docx 算不出来。这里按"紧接正文末尾、段前留 N 行"生成，
    结构、字号、线的位置都对，只是离页面底边还差一点手工微调——
    要钉到底边得靠 Word 的文本框或后续用 COM 量一次。
    """
    bj = cfg.get("版记") or {}
    if not bj.get("启用"):
        return 0
    cc = (bj.get("抄送") or "").strip()
    issuer = (bj.get("印发机关") or "").strip()
    day = (bj.get("印发日期") or "").strip()
    if not (cc or issuer or day):
        return 0
    f = pick_font(cfg["font_body"], fonts)
    size = float(bj["字号_磅"])
    lh = float(bj["行距_磅"])
    m = cfg["margins_mm"]
    text_w = (float(cfg["paper_w_mm"]) - float(m["left"]) - float(m["right"])) * MM2PT
    sz = int(bj["线粗_八分之一磅"])
    made = []

    def newp():
        p = doc.add_paragraph()
        made.append(p)
        return p

    if cc:
        p = newp()
        set_para(p, cfg, float(bj["段前_行"]) * lh, 0, WD_ALIGN_PARAGRAPH.LEFT)
        p.paragraph_format.line_spacing = Pt(lh)
        p.paragraph_format.keep_with_next = True     # 版记不许被拆到两页
        set_indent(p, left_chars=float(bj["左空_字"]), first_chars=0, clear_left=False,
                   size=size)
        set_run_font(p.add_run("抄送：%s" % cc), f, size, False)
        _side_border(p, "top", "000000", sz, 0)          # 首条线
    if issuer or day:
        p = newp()
        set_para(p, cfg, 0, 0, WD_ALIGN_PARAGRAPH.LEFT)
        p.paragraph_format.line_spacing = Pt(lh)
        set_indent(p, left_chars=float(bj["左空_字"]), first_chars=0, clear_left=False,
                   size=size)
        p.paragraph_format.right_indent = Pt(float(bj["右空_字"]) * size)
        if issuer:
            set_run_font(p.add_run(issuer), f, size, False)
        if day:
            if issuer:
                p.paragraph_format.tab_stops.add_tab_stop(
                    Pt(text_w - (float(bj["左空_字"]) + float(bj["右空_字"])) * size),
                    WD_TAB_ALIGNMENT.RIGHT)
                set_run_font(p.add_run("\t" + day), f, size, False)
            else:
                set_run_font(p.add_run(day), f, size, False)
        if not cc:
            _side_border(p, "top", "000000", sz, 0)       # 没有抄送时，首条线落在这一行上
        _side_border(p, "bottom", "000000", sz, 0)       # 末条线
    if bj.get("贴版心", True) and made:
        pin_tail_frame(doc, made, cfg, log)
    log("  已生成版记 %d 段（抄送：%s；印发：%s）" % (len(made), cc or "无", issuer or "无"))
    return len(made)


# pPr 子元素的法定顺序（framePr 必须排在 spacing/ind/jc 之前，塞错位置会被渲染器忽略）
_PPR_ORDER = ("pStyle", "keepNext", "keepLines", "pageBreakBefore", "framePr",
              "widowControl", "numPr", "suppressLineNumbers", "pBdr", "shd",
              "tabs", "suppressAutoHyphens", "kinsoku", "wordWrap", "overflowPunct",
              "topLinePunct", "autoSpaceDE", "autoSpaceDN", "bidi", "adjustRightInd",
              "snapToGrid", "spacing", "ind", "contextualSpacing", "mirrorIndents",
              "suppressOverlap", "jc", "textDirection", "textAlignment",
              "textboxTightWrap", "outlineLvl", "divId", "cnfStyle", "rPr",
              "sectPr", "pPrChange")


def _insert_frame(pPr, frame):
    """把 framePr 插到 pPr 里符合 schema 顺序的位置"""
    tail = _PPR_ORDER[_PPR_ORDER.index("framePr") + 1:]
    tag = pPr.makeelement(qn("w:framePr"), {})
    for child in list(pPr):
        name = child.tag.split("}")[-1]
        if name in tail:
            child.addprevious(frame)
            return
    pPr.append(frame)


def pin_tail_frame(doc, made, cfg, log=print):
    """把版记钉到版心下边缘（不依赖 Word COM）。

    做法：给版记第一段挂一个浮动图文框 `w:framePr`，x 取左边距、y 取
    「纸张高 − 下边距 − 版记自身高度」，锚到页面上。这样导出后版记就压在
    版心下缘，不再"浮在正文下面"。真机 Word 里仍需看一眼（不同渲染器对
    图文框 y 的解释略有差异），但纯 Python 也能到位，不必等 COM。
    """
    bj = cfg.get("版记") or {}
    lh = float(bj.get("行距_磅", 20))
    m = cfg["margins_mm"]
    h = float(cfg["paper_h_mm"])
    tw = (float(cfg["paper_w_mm"]) - float(m["left"]) - float(m["right"])) * MM2PT
    tail_h = lh * max(1, len(made)) * 20.0            # 缇
    # 相对页面顶定位（page）：版心底线减去版记高度
    y = (h - float(m["bottom"])) * MM2PT * 20.0 - tail_h
    x = float(m["left"]) * MM2PT * 20.0
    # 每一段都挂 framePr（只挂第一段的话，印发行还留在正文流里，版记会劈成两半）
    for k, p in enumerate(made):
        frame = OxmlElement("w:framePr")
        _fsz = float(bj.get("字号_磅") or 14)
        fw = tw - float(bj.get("左空_字", 1)) * _fsz      # 框宽扣掉左空，横线不越版心右界
        for key, v in (("w:w", str(int(fw * 20))), ("w:h", "0"),
                       ("w:hAnchor", "page"), ("w:vAnchor", "page"),
                       ("w:x", str(int(x))), ("w:y", str(int(y + k * lh * 20))),
                       ("w:hSpace", "0"), ("w:vSpace", "0"), ("w:wrap", "none")):
            frame.set(qn(key), v)
        _insert_frame(p._p.get_or_add_pPr(), frame)
    log("  版记已钉版心下缘（framePr %d 段，y=%.0f 缇）" % (len(made), y))


def strip_white(path):
    """印章去白底：把接近纯白的像素置透明，输出到同目录 _透明.png（缓存）。

    机关扫描件/翻拍的章多半是"红章 + 白纸"，直接插进文档会带着白方块压住日期；
    这里只做"白→透明"，不改红，不抠细节——真正的抠图交给专业工具。
    """
    import os as _os
    if not path or not _os.path.exists(path):
        return path
    try:
        from PIL import Image
    except Exception:
        return path
    base, ext = _os.path.splitext(path)
    out = base + "_透明.png"
    try:
        if _os.path.exists(out) and _os.path.getmtime(out) >= _os.path.getmtime(path):
            return out
        im = Image.open(path)
        if im.mode in ("RGBA", "LA"):
            return path                          # 已经带透明通道，不用再处理
        im = im.convert("RGBA")
        px = im.load()
        w, h = im.size
        changed = 0
        for y in range(h):
            for x in range(w):
                r, g, b, a = px[x, y]
                if r > 235 and g > 235 and b > 235:      # 近白 → 透明
                    px[x, y] = (255, 255, 255, 0)
                    changed += 1
        if not changed:
            return path
        im.save(out, "PNG")
        return out
    except Exception:
        return path


def build_seal(doc, cfg, fonts, anchor_para=None, log=print):
    """印章（骑年盖月）：把印章图片以"衬于文字下方"的浮动图插入日期一带。

    以前整个工程没有印章实现（搜"印章"零命中），盖章件根本成不了稿。
    这里按规则里的「印章」块做：启用 + 给了图片才插；图片缺失只提示、不报错。
    锚定方式：横向贴右边距、纵向压在日期行上，`behindDoc=1` 让字压在章上。
    """
    sy = cfg.get("印章") or {}
    if not sy.get("启用"):
        return 0
    img = strip_white((sy.get("图片") or "").strip())
    if not img or not os.path.exists(img):
        log("  印章：规则里开了印章，但图片没配或找不到（%s），本次不插" % (img or "空"))
        return 0
    target = anchor_para
    if target is None:
        for p in reversed(doc.paragraphs):
            if p.text.strip():
                target = p
                break
    if target is None:
        return 0
    d_mm = float(sy.get("直径_mm", 42))
    # 版心宽（EMU）= 纸张宽 − 左右页边距；取不到就给 A4+28/26 的常规值
    try:
        sec = doc.sections[-1]
        text_w_emu = (sec.page_width.twips - sec.left_margin.twips
                      - sec.right_margin.twips) * 635
    except Exception:
        text_w_emu = 156 * 36000
    run = target.add_run()
    run.add_picture(img, width=Mm(d_mm))
    drawing = run._r.find(qn("w:drawing"))     # 注意：wp:inline 在 drawing 里，不是 run 的直系子节点
    inline = drawing.find(qn("wp:inline")) if drawing is not None else None
    if inline is None:
        return 0
    anchor = _inline_to_anchor(inline, d_mm, sy, text_w_emu)
    drawing.remove(inline)
    drawing.append(anchor)
    log("  已插入印章（直径 %.0f mm，衬于文字下方）" % d_mm)
    return 1


def _inline_to_anchor(inline, d_mm, sy, text_w_emu):
    """把 wp:inline 改成 wp:anchor：衬于文字下方、贴版心右侧留四字、纵向压日期行"""
    from copy import deepcopy
    a = deepcopy(inline)
    a.tag = qn("wp:anchor")
    for k, v in (("distT", "0"), ("distB", "0"), ("distL", "0"), ("distR", "0"),
                 ("simplePos", "0"), ("relativeHeight", "2"), ("behindDoc", "1"),
                 ("locked", "0"), ("layoutInCell", "1"), ("allowOverlap", "1")):
        a.set(k, v)
    simple = OxmlElement("wp:simplePos")
    simple.set("x", "0")
    simple.set("y", "0")
    a.insert(0, simple)
    emu_mm = 36000.0
    dx = float(sy.get("横向偏移_mm", 0)) * emu_mm
    dy = float(sy.get("纵向偏移_mm", 0)) * emu_mm
    ph = OxmlElement("wp:positionH")
    ph.set("relativeFrom", "margin")
    # OOXML 里 positionH 是「三选一」（align / posOffset / pctOffset），只能给一个。
    # 以前同时塞了 align="right" 和 posOffset，Word 判定文件损坏、整份稿子打不开；
    # python-docx 和 lxml 都不校验这层选择关系，所以自测一路绿灯。这里只留 posOffset，
    # 值自己算：版心宽 − 图宽 − 4 字（成文日期右空四字），换纸型换边距都跟着走。
    off = OxmlElement("wp:posOffset")
    off.text = str(int(text_w_emu - d_mm * emu_mm - 4 * 16 * 12700 - dx * 1000))
    ph.append(off)
    pv = OxmlElement("wp:positionV")
    pv.set("relativeFrom", "paragraph")
    off2 = OxmlElement("wp:posOffset")
    off2.text = str(int(-d_mm * emu_mm * 0.45 + dy))
    pv.append(off2)
    a.insert(1, ph)
    a.insert(2, pv)
    wrap = OxmlElement("wp:wrapNone")
    ext = a.find(qn("wp:extent"))
    if ext is not None:
        ext.addnext(wrap)
    else:
        a.append(wrap)
    return a


def word_available():
    """本机是否装了 Word（转换 .doc/.rtf、导出 PDF 要用它的 COM 接口）"""
    try:
        import winreg
        winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, r"Word.Application\CLSID")
        return True
    except OSError:
        return False
    except Exception:
        return False


WPS_PROGIDS = ("KWPS.Application", "Wps.Application", "wps.Application")


def wps_available():
    """本机是否装了 WPS（能通过 COM 调用「WPS 文字」）"""
    try:
        import winreg
        for prog in WPS_PROGIDS:
            try:
                winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, prog + r"\CLSID")
                return True
            except OSError:
                continue
    except Exception:
        pass
    return False


def office_engine(prefer="auto"):
    """挑一个能用的 Office 内核：word / wps；都没有返回空串。

    自动（auto）**WPS 优先**：v2.28 起按用户的排版习惯把 WPS 放在前面，
    它有再用 Word。要指定内核就把 prefer 传成 word / wps。
    """
    prefer = (prefer or "auto").lower()
    has_w, has_p = word_available(), wps_available()
    if prefer == "word":
        return "word" if has_w else ""
    if prefer == "wps":
        return "wps" if has_p else ""
    if has_p:
        return "wps"
    return "word" if has_w else ""


class EngineError(Exception):
    """带原因码的排版错误：界面据此弹出对应提示，而不是一串 Python 堆栈"""

    def __init__(self, code, message, hint=""):
        Exception.__init__(self, message)
        self.code = code
        self.message = message
        self.hint = hint

    def __str__(self):
        return self.message


ERR_HINTS = {
    "LOCKED": "请先关闭正在打开这个文件的 Word / WPS 窗口，再点「重新排这个文件」。",
    "DAMAGED": "文件可能已损坏、扩展名与内容不符，或下载不完整；用 Word / WPS 打开另存一次试试。",
    "ENCRYPTED": "文档设置了打开密码或限制编辑，请先解除密码保护再排版。",
    "NO_WORD": "安装 Microsoft Word 或 WPS 后即可自动转换；也可以先把它另存为 .docx。",
    "NO_OFFICE": "三条路都行：① 装 Word 或 WPS 后重试；② 不勾「同时导出 PDF」，只要 docx；"
                 "③ 换一台装了 Office 的电脑导 PDF。预览不受影响，右栏「预览用」选「离线自绘」即可。",
    "UNSUPPORTED": "支持 .docx / .doc / .rtf / .dotx / .docm / .wps。",
    "EMPTY": "文档里没有可排版的内容。",
    "PERMISSION": "目标目录没有写入权限，换一个输出目录（比如桌面）再试。",
}


def dir_writable(out_dir):
    """目录到底能不能写：真的写一个字节再删。

    不能用 os.access——Windows 上给目录下一条「拒绝写入」ACE 之后，
    os.access(dir, W_OK) 仍报 True；tempfile.mkstemp 正是靠这个判断决定要不要
    换个名字重试，于是会在只读目录里无限循环（实测直接把进程挂死）。
    也不能指望 PermissionError 的文案：存盘失败时它长得跟「文件被 Word 占着」一模一样。
    """
    probe = os.path.join(out_dir, ".gwprobe_%d" % os.getpid())
    try:
        with open(probe, "wb") as fh:
            fh.write(b"1")
        os.unlink(probe)
        return True
    except OSError:
        return False


def check_dir(out_dir):
    """输出目录能不能写：只读目录、被策略锁住的目录先在这里拦下，别等到存盘才报"""
    try:
        os.makedirs(out_dir, exist_ok=True)
    except OSError as exc:
        raise EngineError("PERMISSION", "建不了输出目录：%s（%s）" % (out_dir, exc),
                          ERR_HINTS["PERMISSION"])
    if not dir_writable(out_dir):
        raise EngineError("PERMISSION", "输出目录不可写：%s" % out_dir, ERR_HINTS["PERMISSION"])
    return True


# ---------------------------------------------------------------- 部件

# 发文字号里出现过的「年份括号」写法，统一收成〔〕
_WENHAO_FIX = (("[", "〔"), ("]", "〕"), ("【", "〔"), ("】", "〕"),
               ("〖", "〔"), ("〗", "〕"), ("［", "〔"), ("］", "〕"))


def fix_wenhao_brackets(paras, cfg, log=print):
    """把发文字号里的年份括号统一成六角括号〔〕。

    只认「整段就是机关代字〔年份〕序号号」的段落（与红头识别共用 RE_WENHAO），
    正文里随便出现的方括号一律不碰——需求里那句「插入不改变正文文字」说的就是这个边界。
    已经写成〔〕的段落直接跳过。
    """
    part = (cfg.get("部件") or {}).get("六角括号") or {}
    if not part.get("启用", True):
        return 0
    n = 0
    for p in paras:
        t = p.text.strip()
        if not t or not RE_WENHAO.match(t):
            continue
        if "〔" in t and "〕" in t:
            continue
        for r in p.runs:
            s = r.text
            if not s:
                continue
            for a, b in _WENHAO_FIX:
                s = s.replace(a, b)
            if s != r.text:
                r.text = s
                n += 1
    if n:
        log("  发文字号年份括号改为六角括号〔〕（%d 处）" % n)
    return n


# 半角 → 全角标点对照（与 gw_check 的「半角」判据一一对应：校验报什么就转什么）
_HALF2FULL = {",": "，", ";": "；", ":": "：", "!": "！", "?": "？"}


def _is_cn_char(c):
    return bool(c) and "一" <= c <= "龥"


def _convert_halfwidth(t):
    """把中文语境里的半角标点换成全角（对应 gw_check 的三条半角判据）：

    1. 中文后紧跟的半角 , ; : ! ? 与 .（. 后是数字时不转，保住 1.5、3.14）
    2. 中文旁的半角括号 ( )（含中间隔一个空格；配对括号只要一侧触发就整对转，
       避免出现「WPS(word）」这类半全角混搭）
    3. 中文旁的半角引号 " '（按段落内出现顺序交替成 “ ” ‘ ’）
    另外整段以半角冒号收尾的（主送机关写法），末尾冒号转成「：」。
    """
    n = len(t)
    marks = set()          # 要转成全角的下标
    # 括号：先标出「按判据该转」的位置，再把配对的另一半一起标上
    pair = {}
    stack = []
    for i, ch in enumerate(t):
        if ch == "(":
            stack.append(i)
        elif ch == ")" and stack:
            j = stack.pop()
            pair[j] = i
            pair[i] = j
    for i, ch in enumerate(t):
        prev = t[i - 1] if i > 0 else ""
        nxt = t[i + 1] if i + 1 < n else ""
        if ch == "(" and (_is_cn_char(prev) or (prev in " 　" and i >= 2 and _is_cn_char(t[i - 2]))):
            marks.add(i)
        elif ch == ")" and (_is_cn_char(nxt) or (nxt in " 　" and i + 2 < n and _is_cn_char(t[i + 2]))):
            marks.add(i)
    for i in list(marks):
        j = pair.get(i)
        if j is not None:
            marks.add(j)

    out = []
    dbl_open = True
    sgl_open = True
    for i, ch in enumerate(t):
        prev = t[i - 1] if i > 0 else ""
        nxt = t[i + 1] if i + 1 < n else ""
        if i in marks:
            out.append("（" if ch == "(" else "）")
            continue
        if ch in _HALF2FULL and _is_cn_char(prev):
            out.append(_HALF2FULL[ch])
            continue
        if ch == "." and _is_cn_char(prev) and not nxt.isdigit():
            out.append("。")
            continue
        if ch == '"' and (_is_cn_char(prev) or _is_cn_char(nxt)):
            out.append("“" if dbl_open else "”")
            dbl_open = not dbl_open
            continue
        if ch == "'" and (_is_cn_char(prev) or _is_cn_char(nxt)):
            out.append("‘" if sgl_open else "’")
            sgl_open = not sgl_open
            continue
        out.append(ch)
    s = "".join(out)
    # 整段半角冒号收尾（主送机关）：末尾冒号改全角
    if s.rstrip().endswith(":"):
        k = len(s.rstrip()) - 1
        s = s[:k] + "：" + s[k + 1:]
    return s


def fix_halfwidth_punct(paras, log=print):
    """中文半角标点自动转全角（迭代18）：排版输出前把校验会报的半角问题直接改掉。

    只动文字字符、不动 run 拆分与字体样式；转换结果按原 run 长度回填。
    """
    n_para = 0

    def fix_para(p):
        nonlocal n_para
        t = p.text
        if not t or not any(_is_cn_char(c) for c in t):
            return
        nt = _convert_halfwidth(t)
        if nt == t:
            return
        # p.text 是各 run 文本拼接：按原 run 长度切回，保留每个 run 的字体样式
        joined = "".join(r.text for r in p.runs)
        if joined == t:
            idx = 0
            for r in p.runs:
                s = r.text
                if not s:
                    continue
                new = nt[idx:idx + len(s)]
                if new != s:
                    r.text = new
                idx += len(s)
        else:                      # 带域代码等的段落拼接不一致：整体写进首个 run
            p.runs[0].text = nt
            for r in p.runs[1:]:
                r.text = ""
        n_para += 1

    for p in paras:
        fix_para(p)
    if n_para:
        log("  中文半角标点转全角（%d 段）" % n_para)
    return n_para


def add_gutter(doc, cfg, log=print):
    """装订线：版心左侧一条竖线，贯穿版心上下，每页都有。

    python-docx 没有形状接口，这里往页眉里塞一段 VML 直线，锚定到页面
    （mso-position-*-relative:page），所以不受页眉高度影响。
    Word 与 WPS 都认 VML；导出 PDF 时这条线会一起带上。
    """
    part = (cfg.get("部件") or {}).get("装订线") or {}
    if not part.get("启用"):
        return 0
    m = cfg["margins_mm"]
    dist_pt = float(part.get("距左_mm", 10)) * MM2PT
    weight = max(0.25, float(part.get("线粗_八分之一磅", 6)) / 8.0)
    x_pt = max(0.0, float(m["left"]) * MM2PT - dist_pt)
    top_pt = float(m["top"]) * MM2PT
    h_pt = (float(cfg["paper_h_mm"]) - float(m["top"]) - float(m["bottom"])) * MM2PT
    if h_pt <= 0:
        return 0
    xml = (
        '<w:r xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
        ' xmlns:v="urn:schemas-microsoft-com:vml"'
        ' xmlns:o="urn:schemas-microsoft-com:office:office">'
        '<w:pict>'
        '<v:line id="gw_gutter" o:allowincell="f"'
        ' style="position:absolute;left:0;top:0;width:0;height:%.2fpt;'
        'margin-left:%.2fpt;margin-top:%.2fpt;z-index:-251658752;'
        'mso-position-horizontal-relative:page;mso-position-vertical-relative:page"'
        ' from="0,0" to="0,%.2f" strokecolor="black" strokeweight="%.2fpt"/>'
        '</w:pict></w:r>'
    ) % (h_pt, x_pt, top_pt, h_pt, weight)
    try:
        from docx.oxml import parse_xml
        sec = doc.sections[0]
        p = sec.header.paragraphs[0]
        p._p.append(parse_xml(xml))
    except Exception as exc:
        log("  装订线没加上（%s）" % exc)
        return 0
    log("  已加装订线：距左边缘 %.0fmm，线粗 %.2f 磅" % (dist_pt / MM2PT, weight))
    return 1


# ---------------------------------------------------------------- Word 互操作

def _office_app(kind):
    """拿一个 Office 内核：kind = word / wps。失败时给能照着做的中文提示"""
    try:
        import win32com.client
    except Exception:
        raise EngineError(
            "NO_OFFICE",
            "这个安装包没带上 pywin32，导不出 PDF。",
            "导出 PDF 要借 Word 或 WPS 排版，必须先能调它们；换个完整安装包，"
            "或先用「导出 Word」——Word 文件本身不受影响。")
    if kind == "wps":
        last = None
        for prog in WPS_PROGIDS:
            try:
                app = win32com.client.DispatchEx(prog)
                break
            except Exception as exc:
                last = exc
                app = None
        if app is None:
            raise EngineError("NO_OFFICE", "调用 WPS 失败：%s" % (last or "本机可能没有安装 WPS Office"),
                              ERR_HINTS.get("NO_OFFICE", ""))
        try:
            app.Visible = False
            app.DisplayAlerts = 0
        except Exception:
            pass
        return app
    try:
        app = win32com.client.DispatchEx("Word.Application")
    except Exception:
        raise EngineError("NO_WORD", "调用 Word 失败：本机可能没有安装 Microsoft Word。", ERR_HINTS["NO_WORD"])
    app.Visible = False
    app.DisplayAlerts = 0
    return app


def _release_app(app):
    """关掉 Office 实例，**并确认它真的退出了**。

    为什么不能只写 `app.Quit()`：WPS 的 Quit 经常「返回成功但进程不退」，
    有时干脆抛异常。原来三处调用都是 `try: app.Quit() except: pass`，
    异常被吞、进程留下。实测一次性能基准跑下来会攒下 10 个 wps 进程 +
    1 个 et 进程，15.6G 内存只剩 1.25G，随后 200 页排版从 5.9s 涨到 10.7s
    （×1.8），被性能门禁判成「真回退」——而代码一行没改。
    这台机器上「排 200 页变慢」的真凶就是它，不是算法。

    顺序：先正常 Quit → 等一小会儿 → 还在就按 PID 强杀。
    拿不到 PID 时（WPS 有时不暴露）尽力而为，不抛——释放失败不该让
    已经写好的成品变成失败。
    """
    pid = None
    try:
        # WPS/Word 都支持通过 HWND 反查进程；取不到就算了
        hwnd = int(app.Hwnd or 0)
        if hwnd:
            import win32process
            import win32gui
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
    except Exception:
        pid = None

    try:
        app.Quit()
    except Exception:
        pass

    if not pid:
        return
    # Quit 之后给 Office 一点时间自己走完（它要落盘、注销 COM 注册）
    import time as _t
    for _ in range(20):                      # 最多等 2 秒
        if not _pid_alive(pid):
            return
        _t.sleep(0.1)
    try:
        import subprocess
        subprocess.run(["taskkill", "/PID", str(pid), "/F"],
                       capture_output=True, timeout=5)
    except Exception:
        pass


def _pid_alive(pid):
    """这个 PID 还在不在。查不到（权限/已退出）一律当「不在」。"""
    try:
        import subprocess
        r = subprocess.run(["tasklist", "/FI", "PID eq %d" % pid, "/NH"],
                           capture_output=True, timeout=5)
        out = (r.stdout or b"").decode("utf-8", "replace")
        return str(pid) in out
    except Exception:
        return False


def export_pdf_checked(docx_path, pdf_path, engine="auto", log=print):
    """导 PDF，顺手回读一遍字体嵌入。

    字体没嵌好对方机器上就会花，所以这一遍是必须的；但检查本身出错
    （比如 PDF 结构怪、读不动）不能把已经导好的文件作废，只记一行。
    返回 gw_pdf.scan() 的结果，读不动时返回 None。
    """
    export_pdf(docx_path, pdf_path, engine)
    try:
        from wengao.doc import gw_pdf as PF
        res = PF.scan(pdf_path)
        log("  " + PF.summary(res))
        return res
    except Exception as exc:
        log("  字体检查跳过：%s" % exc)
        return None


def _word_app():
    return _office_app("word")


def _save_as(doc, path, fmt):
    """SaveAs2 → SaveAs → ExportAsFixedFormat 依次退，Word 与 WPS 各版本都能走通"""
    errors = []
    for name, call in (("SaveAs2", lambda: doc.SaveAs2(path, fmt)),
                       ("SaveAs", lambda: doc.SaveAs(path, fmt)),
                       ("ExportAsFixedFormat", lambda: doc.ExportAsFixedFormat(path, fmt))):
        try:
            call()
            return name
        except Exception as exc:
            errors.append("%s: %s" % (name, exc))
    raise EngineError("EXPORT_FAIL", "；".join(errors[:2]), "换一个内核试试（输出页「预览用」可指定 Word 或 WPS）。")


def _com_reason(exc, what):
    """把 COM 的英文/乱码错误翻译成能照着做的中文提示"""
    msg = str(exc)
    low = msg.lower()
    if any(k in msg for k in ("正在使用", "锁定", "只读")) or "in use" in low or "locked" in low \
            or "read-only" in low or "being used" in low:
        return EngineError("LOCKED", "%s：文件正被 Word / WPS 打开着。" % what, ERR_HINTS["LOCKED"])
    if any(k in msg for k in ("密码", "口令")) or "password" in low:
        return EngineError("ENCRYPTED", "%s：文档有密码保护。" % what, ERR_HINTS["ENCRYPTED"])
    if "无法打开" in msg or "cannot be opened" in low or "损坏" in msg or "corrupt" in low:
        return EngineError("DAMAGED", "%s：文档打不开，可能已损坏。" % what, ERR_HINTS["DAMAGED"])
    return EngineError("DAMAGED", "%s：%s" % (what, msg), "可以先用 Word / WPS 打开另存为 .docx 再排。")


def convert_to_docx(src, out_dir, log=print, engine="auto"):
    """把 .doc/.rtf/.dotx/.wps 等转成 .docx，返回临时文件路径（Word 优先，没装 Word 用 WPS）"""
    ext = os.path.splitext(src)[1].lower()
    if ext == ".docx":
        return src
    kind = office_engine(engine)
    if not kind:
        raise EngineError("NO_OFFICE", "本机没有安装 Word 或 WPS，%s 无法转换。" % ext,
                          "可以先用记事本之外的编辑器另存为 .docx 再排。")
    app = _office_app(kind)
    try:
        target = os.path.join(out_dir, os.path.splitext(os.path.basename(src))[0] + "_conv.docx")
        try:
            doc = app.Documents.Open(os.path.abspath(src), False, True)
        except Exception as exc:
            raise _com_reason(exc, "打开 %s 失败" % ext)
        try:
            _save_as(doc, target, 16)  # wdFormatXMLDocument
            doc.Close(0)
        except Exception as exc:
            try:
                doc.Close(0)
            except Exception:
                pass
            if isinstance(exc, EngineError):
                raise exc
            raise _com_reason(exc, "转换 %s 失败" % ext)
        log("  已转换格式：%s → docx（用 %s）" % (ext, "WPS" if kind == "wps" else "Word"))
        return target
    finally:
        _release_app(app)


def export_pdf(docx_path, pdf_path, engine="auto"):
    """导 PDF：Word 与 WPS 都行，engine 可指定 auto/word/wps

    O12：Office 直接写 pdf_path 时如果中途崩，会留下一个打不开的半截 PDF，
    而同名旧版本已被覆盖。这里让它写同目录临时文件，回读 `%PDF-` 头与
    `%%EOF` 尾都齐了再换名上去。
    """
    kind = office_engine(engine)
    if not kind:
        raise EngineError("NO_OFFICE", "导出 PDF 需要 Word 或 WPS，本机都没装。",
                          ERR_HINTS["NO_OFFICE"])
    app = _office_app(kind)
    tmp_pdf = ATOMIC.part_path(pdf_path)
    try:
        try:
            doc = app.Documents.Open(os.path.abspath(docx_path), False, True)
        except Exception as exc:
            raise _com_reason(exc, "打开排版结果失败")
        try:
            _save_as(doc, os.path.abspath(tmp_pdf), 17)  # wdFormatPDF
            doc.Close(0)
        except Exception as exc:
            try:
                doc.Close(0)
            except Exception:
                pass
            if isinstance(exc, EngineError):
                raise exc
            raise _com_reason(exc, "导出 PDF 失败")
    finally:
        _release_app(app)
    try:
        ATOMIC.verify(tmp_pdf, ATOMIC.KIND_PDF)
        ATOMIC.replace_file(tmp_pdf, pdf_path)
    except ATOMIC.AtomicError as exc:
        raise EngineError(exc.code, exc.message, exc.hint or ERR_HINTS.get(exc.code, ""))
    finally:
        try:
            if os.path.exists(tmp_pdf):
                os.remove(tmp_pdf)
        except OSError:
            pass


def _drop(path):
    """删掉临时副本；删不掉也只是留个 .gwpart，启动清理会收走。"""
    try:
        if path and os.path.exists(path):
            os.remove(path)
    except OSError:
        pass


def save_docx(doc, dst):
    """把 `doc` 原子写到 `dst`（O12）。

    「往 docx 里写」本来就归写入层管，所以这一步放在这里而不是引擎里：
    引擎只说「保存」，怎么写、怎么写坏不留痕是写入层的事。

    失败一律翻成 `EngineError`，错误码沿用引擎那套（LOCKED / PERMISSION / VERIFY），
    界面与 CLI 的提示不用改。
    """
    try:
        with ATOMIC.atomic_output(dst, ATOMIC.KIND_DOCX) as tmp:
            doc.save(tmp)
    except ATOMIC.AtomicError as exc:
        raise EngineError(exc.code, exc.message, exc.hint or ERR_HINTS.get(exc.code, ""))
    except PermissionError:
        if not dir_writable(os.path.dirname(dst)):     # 目录只读：说换目录，别说被 Word 占着
            raise EngineError("PERMISSION", "存不进去，输出目录不可写：%s"
                              % os.path.dirname(dst), ERR_HINTS["PERMISSION"])
        raise EngineError("LOCKED", "存不进去，输出文件正被占用：%s" % os.path.basename(dst),
                          ERR_HINTS["LOCKED"])
    except OSError as exc:
        raise EngineError("PERMISSION", "写入失败：%s（%s）" % (os.path.basename(dst), exc),
                          ERR_HINTS["PERMISSION"])
    return dst


def pin_tail(docx_path, count, cfg, log=print, engine="auto"):
    """把版记末条线钉到版心下边缘。

    国标要求版记的最后一条线与版心下边缘重合。python-docx 算不出最后一页还剩
    多少高度，这里借 Word / WPS 量一次：读版记末段的纵向位置，把差额加在第一段
    （抄送行）的「段前」上，再复量，最多试几轮。推不下去（会把版记挤到下一页）
    就退回原位，只记日志，不让整单失败。

    O12：Word 的 `Save()` 是**原地覆写**，写到一半崩掉就把刚排好的成品毁了。
    所以先把成品复制一份同目录临时文件交给 Word 去改，改成功后校验并
    `os.replace` 换回来；贴不上（Word 判定空间不够）就丢掉临时件，
    成品保持「已排版但未贴底」的原样，不退回、也不留半截。
    """
    bj = cfg.get("版记") or {}
    if not count or not bj.get("启用") or not bj.get("贴版心", True):
        return False
    kind = office_engine(engine)
    if not kind:
        log("  版记：本机没有 Word / WPS，量不了最后一页剩余高度，版记按自然位置排在文末")
        return False
    lh_rule = float(bj.get("行距_磅") or 20)
    min_before = float(bj.get("段前_行") or 0) * lh_rule
    try:
        app = _office_app(kind)
    except EngineError as exc:
        log("  版记：%s，跳过贴底" % exc)
        return False
    # 在临时副本上做，成品全程不被 Word 打开过
    work = ATOMIC.part_path(docx_path)
    applied = False
    try:
        try:
            shutil.copy2(docx_path, work)
        except OSError as exc:
            log("  版记：复制临时副本失败（%s），跳过贴底" % exc)
            return False
    except Exception:
        _drop(work)
        return False
    try:
        try:
            doc = app.Documents.Open(os.path.abspath(work), False, False)
        except Exception as exc:
            log("  版记：打不开排版结果（%s），跳过贴底" % exc)
            return False
        try:
            total = int(doc.Paragraphs.Count)
            if total < count:
                log("  版记：找不到版记段落，跳过贴底")
                return False
            first, last = total - count + 1, total
            ps = doc.PageSetup
            target = float(ps.PageHeight) - float(ps.BottomMargin)
            p0 = doc.Paragraphs(first)
            p_last = doc.Paragraphs(last)
            # 版记应该跟正文末段在同一页：拿它当基准页
            anchor = 1
            if first > 1:
                anchor = int(doc.Paragraphs(first - 1).Range.Information(3))

            def lh_of(p):
                try:
                    lh = float(p.LineSpacing)
                    return lh if lh > 0 else lh_rule
                except Exception:
                    return lh_rule

            # 先按「版记整块贴在版心底边」算出该留多少段前：
            # 段前 = 版心底边 − 版记上方那段的下沿 − 版记整块高度
            # 留 3 磅余量，正好压在边界上 Word 会把整块挪到下一页
            block_h = sum(lh_of(doc.Paragraphs(first + k)) for k in range(count))
            prev_bottom = 0.0
            if first > 1:
                prev = doc.Paragraphs(first - 1)
                prev_bottom = float(prev.Range.Information(6)) + lh_of(prev)
            val = max(0.0, target - 3.0 - prev_bottom - block_h)
            try:
                p0.Format.SpaceBefore = val
            except Exception:
                pass

            cur = target
            moved = False
            for _ in range(8):
                cur = float(p_last.Range.Information(6)) + lh_of(p_last)
                if int(p_last.Range.Information(3)) != anchor:
                    # 还跨着页：段前再收一点，收到能把整块压回末页为止
                    if val <= 0:
                        break
                    val = max(0.0, val - block_h / 2.0)
                    try:
                        p0.Format.SpaceBefore = val
                    except Exception:
                        break
                    continue
                delta = target - cur
                if abs(delta) < 0.8:
                    moved = True
                    break
                newv = max(0.0, val + delta)
                if abs(newv - val) < 0.5:
                    break
                try:
                    p0.Format.SpaceBefore = newv
                except Exception:
                    break
                if int(p_last.Range.Information(3)) != anchor:
                    try:
                        p0.Format.SpaceBefore = val
                    except Exception:
                        pass
                    log("  版记：再往下就挤到下一页了，保持当前位置")
                    break
                val = newv
            if moved or abs(cur - target) < 3:
                doc.Save()
                applied = True
                log("  版记：已贴版心下边缘（末条线距底边 %.1f 磅）" % (target - cur))
            else:
                applied = False
                log("  版记：末页剩余空间不够，版记按自然位置排在文末")
            doc.Close(0)
            return applied
        except Exception as exc:
            try:
                doc.Close(0)
            except Exception:
                pass
            log("  版记：贴底没做成（%s），已按自然位置保存" % exc)
            return False
    finally:
        _release_app(app)
        # 只有 Word 真改成功才换回成品；贴不上就丢掉临时件，成品保持原样
        if applied:
            try:
                ATOMIC.verify(work, ATOMIC.KIND_DOCX)
                ATOMIC.replace_file(work, docx_path)
            except ATOMIC.AtomicError as exc:
                log("  版记：改完的成品校验不过（%s），保留未贴底的版本" % exc.message)
                _drop(work)
        else:
            _drop(work)


def set_title_lines(p, lines):
    """把标题段落按算好的行重排：行间插软换行 w:br，文字一个字不改。

    段落属性（对齐、行距）不动；标题里的特殊字格式会一并归一（标题本来就该统一）。
    """
    p.text = ""                      # 清空 run，pPr 保留
    for i, line in enumerate(lines):
        if line:
            p.add_run(line)
        if i < len(lines) - 1:
            br = p.add_run("")
            br._r.append(OxmlElement("w:br"))


def _table_has_header(tb):
    """判断第一行是不是表头：显式「标题行重复」最可靠；否则看结构（三行以上且首行单元格都填满、文字短）"""
    try:
        tbl = tb._tbl
        rows = tbl.findall(qn("w:tr"))
        if rows:
            trPr = rows[0].find(qn("w:trPr"))
            if trPr is not None and trPr.find(qn("w:tblHeader")) is not None:
                return True
        if len(tb.rows) < 3:
            return False
        texts = []
        for cell in tb.rows[0].cells:
            t = cell.text.strip()
            if not t:
                return False
            texts.append(t)
        if any(len(t) > 14 for t in texts):
            return False
        return True
    except Exception:
        return False


def _fit_table_width(tb):
    """表格按版心宽度撑满（原来是按内容宽度留一大块空白）"""
    try:
        tbl = tb._tbl
        tblPr = tbl.tblPr
        tblW = tblPr.find(qn("w:tblW"))
        if tblW is None:
            tblW = OxmlElement("w:tblW")
            tblPr.insert(0, tblW)
        tblW.set(qn("w:type"), "pct")
        tblW.set(qn("w:w"), "5000")
        layout = tblPr.find(qn("w:tblLayout"))
        if layout is not None:
            layout.set(qn("w:type"), "autofit")
        tb.autofit = True
    except Exception:
        pass


def set_header_row(table):
    """把首行标成「标题行」，跨页时 Word 会自动重复表头（以前只在读，不写）"""
    try:
        if len(table.rows) < 2:
            return False
        tr = table.rows[0]._tr
        trPr = tr.get_or_add_trPr()
        if trPr.find(qn("w:tblHeader")) is None:
            el = OxmlElement("w:tblHeader")
            trPr.append(el)
        return True
    except Exception:
        return False


def style_tables(doc, cfg, fonts):
    f_body = pick_font(cfg["font_body"], fonts)
    f_h1 = pick_font(cfg["font_h1"], fonts)
    size = cfg["size_table"]

    def walk(tables):
        for tb in tables:
            head = _table_has_header(tb)
            tb.alignment = WD_TABLE_ALIGNMENT.CENTER
            _fit_table_width(tb)
            set_header_row(tb)
            for ri, row in enumerate(tb.rows):
                for cell in row.cells:
                    for p in cell.paragraphs:
                        p.alignment = (WD_ALIGN_PARAGRAPH.CENTER if (head and ri == 0)
                                       else WD_ALIGN_PARAGRAPH.LEFT)
                        pf = p.paragraph_format
                        pf.space_before = Pt(0)
                        pf.space_after = Pt(0)
                        pf.first_line_indent = None
                        font = f_h1 if (head and ri == 0) else f_body
                        trim_para(p)
                        if not p.runs:
                            p.add_run("")
                        for r in p.runs:
                            set_run_font(r, font, size, False)
                    walk(cell.tables)
    walk(doc.tables)


SPACE_CHARS = " \t\u3000\u00a0\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a\u202f\u205f"


_INNER_SPACE = re.compile(r"[ \u3000\u00a0]{2,}")


def squeeze_inner_space(p):
    """段中连续空格压成一个：只动「整段只有一个 run」的段落，不动混排段落"""
    runs = list(p.runs)
    if len(runs) != 1:
        return False
    t = runs[0].text
    new = _INNER_SPACE.sub(" ", t)
    if new == t:
        return False
    runs[0].text = new
    return True


def trim_para(p):
    """去掉段首段尾的空格（含全角空格）：缩进交给格式来做，原文手打的首行空格会叠加成四个字"""
    runs = list(p.runs)
    if not runs:
        return p.text
    # 先把文字全部搬进第一个 run 再统一裁，避免切成半截 run
    texts = [r.text for r in runs]
    joined = "".join(texts)
    lead = len(joined) - len(joined.lstrip(SPACE_CHARS))
    tail = len(joined) - len(joined.rstrip(SPACE_CHARS))
    if lead == 0 and tail == 0:
        return joined
    stripped = joined.strip(SPACE_CHARS)
    if not stripped:
        return ""
    keep = len(joined) - lead
    # 从尾部删
    for r in reversed(runs):
        if tail <= 0:
            break
        t = r.text
        cut = min(tail, len(t))
        r.text = t[:len(t) - cut]
        tail -= cut
    # 从头部删
    for r in runs:
        if lead <= 0:
            break
        t = r.text
        cut = min(lead, len(t))
        r.text = t[cut:]
        lead -= cut
    return stripped

# ---------------------------------------------------------------- 段落形态与套格式

GRAPHIC_TAGS = ("w:drawing", "w:pict", "w:object", "w:txbxContent", "v:imagedata",
                "w:footnoteReference", "w:endnoteReference", "w:commentReference",
                "m:oMath", "m:oMathPara")


def has_graphic(p):
    """段落里是否带图片/文本框/公式/脚注等非文字内容——这种段落绝不能当空行删掉"""
    el = p._p
    for tag in GRAPHIC_TAGS:
        try:
            if el.find(".//" + qn(tag)) is not None:
                return True
        except Exception:
            continue
    return False


def has_break_or_sect(p):
    """段落里带手动换行或分节符（不能当空行删）"""
    for tag in ("w:br", "w:sectPr"):
        if p._p.find(".//" + qn(tag)) is not None:
            return True
    return False


_ALIGN = {"center": WD_ALIGN_PARAGRAPH.CENTER, "left": WD_ALIGN_PARAGRAPH.LEFT,
          "right": WD_ALIGN_PARAGRAPH.RIGHT, "justify": WD_ALIGN_PARAGRAPH.JUSTIFY}


def apply_style(p, kind, cfg, fonts):
    """把一段写成它该有的样子：先算 spec（gw_layout），再逐项落到 XML。

    这里只做「写」，判断段落类型在 gw_engine，算数值在 gw_layout。
    """
    fm = {"body": pick_font(cfg["font_body"], fonts),
          "title": pick_font(cfg["font_title"], fonts),
          "h1": pick_font(cfg["font_h1"], fonts),
          "h2": pick_font(cfg["font_h2"], fonts),
          "h3": pick_font(cfg.get("font_h3") or cfg["font_body"], fonts)}
    fm = LAYOUT.resolve_fonts(cfg, fm)
    sp = LAYOUT.paragraph_spec(kind, cfg, fm, p.text, has_graphic(p))
    latin = fm["latin"]

    set_para(p, cfg, sp["before"], sp["after"], _ALIGN.get(sp["align"]))
    set_indent(p, first_chars=sp["first"], left_chars=sp["left"], right_chars=sp["right"],
               size=sp["size"])
    if sp["page_break"]:
        p.paragraph_format.page_break_before = True
    if sp["tight"]:
        p.paragraph_format.line_spacing = 1.0

    if sp["figure"]:
        for r in p.runs:
            set_run_font(r, sp["font"], sp["size"], False, latin, italic=sp.get("italic", False))
        return "figure"

    if sp["lines"]:
        set_title_lines(p, sp["lines"])

    if not p.runs:
        p.add_run("")
    # 首句二级标题：（一）xxx。用楷体，同一段剩下的正文仍用仿宋
    if kind == "h2":
        cut = inline_h2_cut(p.text, cfg)
        if cut:
            head, tail = split_runs_at(p, cut)
            for r in head:
                set_run_font(r, fm["h2"], sp["size"], sp.get("bold", False), latin,
                             italic=sp.get("italic", False))
            for r in tail:
                set_run_font(r, fm["body"], sp["size"], False, latin,
                             italic=bool(cfg.get("body_italic")))
            return kind
    for r in p.runs:
        set_run_font(r, sp["font"], sp["size"], sp["bold"], latin,
                     italic=sp.get("italic", False))
    if has_graphic(p):  # 图文混排的行也不要用固定行距，免得裁图
        p.paragraph_format.line_spacing = 1.0
        p.paragraph_format.first_line_indent = None
    return kind


def split_runs_at(p, offset):
    """在第 offset 个字符处把 run 切开（格式随原 run），返回（前半段 runs, 后半段 runs）"""
    from copy import deepcopy
    from docx.text.run import Run
    pos = 0
    for r in list(p.runs):
        n = len(r.text)
        if pos < offset < pos + n:
            full = r.text
            el = deepcopy(r._r)
            r._r.addnext(el)
            r.text = full[:offset - pos]
            Run(el, p).text = full[offset - pos:]
            break
        pos += n
    head, tail, pos = [], [], 0
    for r in p.runs:
        n = len(r.text)
        (head if pos < offset else tail).append(r)
        pos += n
    return head, tail
