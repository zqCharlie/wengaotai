# -*- coding: utf-8 -*-
"""版式结果层：只算「这一段该长成什么样」，一个字都不写。

输入：段落类型（title/h1/body…）+ 规则（cfg）+ 已解析的字体名。
输出：一个 spec —— 对齐、段前段后、左/首行/右缩进、字体字号粗体、是否分页、
是否单倍行距、标题切成几行。

写进 docx 是 gw_docx.apply_style 的事；判断「这段是什么类型」是 gw_engine 的事。
本模块不 import docx，也不读盘，测试里可以直接喂一个 cfg 断言。

为什么值得单独一层：同一套规则既要生成文档、又要生成校验报告、将来还要画
「不依赖 Office 的预览」。三处需要的是同一份 spec，而不是三段重复的 if。
"""

import re

from wengao.doc import gw_title as TITLE

CENTER = "center"
LEFT = "left"
RIGHT = "right"
JUSTIFY = "justify"


def _opt(cfg, block, key, default=None):
    """规则里的可选项：块不存在、键缺失都返回默认值"""
    return (cfg.get(block) or {}).get(key, default)


def resolve_fonts(cfg, fm):
    """把 spec 里要用的字体一次取齐（fm 是 pick_font 挑好的结果）

    h3 以前固定用正文字体；现在给 font_h3 独立候选链，缺省回落 body（零漂移）。
    """
    return {
        "body": fm["body"], "title": fm["title"],
        "h1": fm["h1"], "h2": fm["h2"],
        "h3": fm.get("h3") or fm["body"],
        "latin": cfg.get("font_latin", "Times New Roman"),
    }


def sign_date_right(cfg, sign_text, date_text):
    """署名与成文日期各右空几字（单位：字，可以是半字）。

    国标两套口径不能混用：
    - 7.3.5.1 盖章件：成文日期右空 4 字，**署名以日期为准居中**；
    - 7.3.5.2 不盖章件：署名右空 2 字，成文日期首字比署名首字右移 2 字；
      日期比署名长时，日期右空 2 字、相应加大署名右空字数。
    返回 (署名右空, 日期右空)；两个都拿不到文字时返回 (None, None)，由调用方用规则默认值。
    """
    sl = len("".join((sign_text or "").split()))
    dl = len("".join((date_text or "").split()))
    if not sl and not dl:
        return None, None
    if cfg.get("seal_mark", True):
        dr = float(cfg.get("date_right_chars_seal", 4))
        sr = dr + (dl - sl) / 2.0          # 署名中心与日期中心对齐
        sr = max(2.0, round(sr * 2) / 2.0)  # 取到半字
        return sr, dr
    sr = float(cfg.get("sign_right_chars", 2))
    dr = sr + sl - 2 - dl                  # 日期首字比署名首字右移 2 字
    if dr < 2:
        dr = 2.0
        sr = dr + dl - sl + 2
    return max(2.0, sr), dr


def paragraph_spec(kind, cfg, fm, text="", graphic=False):
    """算出一段的版式结果。

    kind 见 gw_engine.OUTLINE_ORDER；graphic 表示这段带图片/公式。
    """
    nb = float(cfg["size_body"])
    nt = float(cfg["size_title"])
    ind = cfg["indent_chars"]
    # 空一行的"一行"必须与正文行距逐位相等：先落 twips 再换回磅
    one_line = ((int(float(cfg["line_value"]) * 20) / 20.0)
                if cfg["line_mode"] == "fixed" else nb * 1.5)
    f_body, f_title = fm["body"], fm["title"]

    spec = {"kind": kind, "align": LEFT, "before": 0.0, "after": 0.0,
            "first": None, "left": None, "right": None,
            "font": f_body, "size": nb, "bold": False, "italic": False,
            "page_break": False, "tight": False, "figure": False,
            "lines": None}

    # 纯图片段：固定行距会把图裁掉，回到单倍行距并居中
    if kind != "title" and graphic and not (text or "").strip():
        spec.update(align=CENTER, after=one_line, left=0, first=0,
                    bold=False, tight=True, figure=True)
        return spec

    # 标题加粗：用户显式开关 title_bold，或缺字体时用加粗兜底（title_bold_fallback）。
    # 默认 title_bold=False、小标宋字体在位时结果仍是「不加粗」，与旧版逐位一致（零漂移）。
    _title_bold = bool(cfg.get("title_bold")) or (
        bool(cfg.get("title_bold_fallback")) and ("小标宋" not in f_title))
    _title_italic = bool(cfg.get("title_italic"))
    # 正文样式开关：只作用于正文段（else 分支），不外溢到标题/各级标题
    _body_bold = bool(cfg.get("body_bold"))
    _body_italic = bool(cfg.get("body_italic"))

    if kind == "title":
        spec.update(align=CENTER, after=one_line, left=0,
                    font=f_title, size=nt, bold=_title_bold, italic=_title_italic)
        spec["lines"] = TITLE.title_lines(text, cfg, nt, font=f_title)
    elif kind == "title_cont":
        spec.update(align=CENTER, before=0.0, after=0.0, left=0,
                    font=f_title, size=nt, bold=_title_bold, italic=_title_italic)
    elif kind == "zhusong":
        spec.update(align=LEFT, left=0)
    elif kind == "roster":
        # 会议纪要的出席/请假/列席/分送：顶格、不缩进，其余同正文
        spec.update(align=JUSTIFY, left=0, first=0)
    elif kind == "body" and re.match(r"^\s*[图表]\s*\d", text or ""):
        # 图/表题注：居中、不缩进（以前按正文两端对齐，题注缩两个字很难看）
        spec.update(align=CENTER, first=0, bold=_body_bold, italic=_body_italic)
    elif kind == "h1":
        # 一级标题：字体/字号/加粗/斜体均可自定义；缺省值与旧版逐位一致（零漂移）
        spec.update(first=ind, font=fm.get("h1") or f_body,
                    size=float(cfg.get("size_h1") or nb),
                    bold=bool(cfg.get("h1_bold")), italic=bool(cfg.get("h1_italic")))
    elif kind == "h2":
        spec.update(first=ind, font=fm.get("h2") or f_body,
                    size=float(cfg.get("size_h2") or nb),
                    bold=bool(cfg.get("h2_bold")), italic=bool(cfg.get("h2_italic")))
    elif kind == "h3":
        spec.update(first=ind,
                    font=fm.get("h3") or f_body,
                    size=float(cfg.get("size_h3") or nb),
                    bold=bool(cfg.get("h3_bold", True)),
                    italic=bool(cfg.get("h3_italic")))
    elif kind == "h4":
        spec.update(first=ind, size=float(cfg.get("size_h4") or nb),
                    bold=bool(cfg.get("h4_bold")), italic=bool(cfg.get("h4_italic")))
    elif kind == "attach":
        # 附件说明：带「1.」编号的条目要悬挂缩进，回行与名称首字对齐
        spec.update(before=one_line, left=ind, first=0)
        m = re.match(r"^\s*(\d{1,2}\s*[.．、])", text or "")
        if m:
            hang = len(re.sub(r"\s", "", m.group(1)))
            spec.update(left=ind + hang, first=-hang)
    elif kind == "attach_cont":
        spec.update(left=ind, first=0)
        m = re.match(r"^\s*(\d{1,2}\s*[.．、])", text or "")
        if m:
            hang = len(re.sub(r"\s", "", m.group(1)))
            spec.update(left=ind + hang, first=-hang)
    elif kind == "attach_page":
        # 附件正文另起一页：用「段前分页」而不是插分页符，删段时间页也不留空页
        spec.update(left=0, first=0,
                    page_break=bool(_opt(cfg, "要素", "附件", {}).get("另起页", True)))
    elif kind == "attach_title":
        opt = _opt(cfg, "要素", "附件", {})
        if opt.get("标题居中", True):
            spec.update(align=CENTER, font=f_title, size=nt)
        spec.update(left=0, first=0, bold=False)
    elif kind == "note":
        opt = _opt(cfg, "要素", "附注", {})
        spec.update(left=float(opt.get("左空_字", 2)), first=0,
                    size=float(opt.get("字号_磅") or nb), bold=False)
    elif kind == "sign":
        spec.update(before=one_line, align=RIGHT, left=0,
                    right=cfg.get("_sign_right", cfg.get("sign_right_chars", 4)))
    elif kind == "date":
        spec.update(align=RIGHT, left=0,
                    right=cfg.get("_date_right", cfg.get("date_right_chars", 2)))
    elif kind == "passed":
        # 会议通过说明：括号内、居中、与正文同字号，不缩进、不加粗
        spec.update(align=CENTER, left=0, first=0)
    else:
        spec.update(align=JUSTIFY, first=ind, bold=_body_bold, italic=_body_italic)

    return spec
