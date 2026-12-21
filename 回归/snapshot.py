# -*- coding: utf-8 -*-
"""把一份 docx 的关键格式属性抽成可比对的快照（JSON）。

看的是「排完会长什么样」，不是文件字节：页面参数、网格、每段的字体字号、
缩进、行距、对齐、域、表格结构、文字指纹。文字指纹用来保证「一个字都没改」。

单独用：
    python snapshot.py 文件.docx            # 打印 JSON
    python snapshot.py 文件.docx -o out.json
"""
import hashlib
import json
import os
import re
import sys
import zipfile

from lxml import etree

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
NS = {"w": W}


def _q(tag):
    return "{%s}%s" % (W, tag)


def _attr(el, name, default=None):
    if el is None:
        return default
    v = el.get(_q(name))
    return default if v is None else v


def _tw(v):
    """twip -> 厘米，留两位，方便人看"""
    try:
        return round(float(v) / 567.0, 3)
    except Exception:
        return None


def _text(el):
    return "".join(t.text or "" for t in el.iter(_q("t")))


def _digest(s):
    return hashlib.sha1(s.encode("utf-8")).hexdigest()[:12]


def _onoff(parent, tag):
    """w:b / w:i 这类开关属性：元素在且 val 不是 0/false 才算开"""
    el = parent.find(tag, NS) if parent is not None else None
    if el is None:
        return False
    return (_attr(el, "val") or "1").lower() not in ("0", "false", "off")


def _run_sig(r):
    rpr = r.find("w:rPr", NS)
    if rpr is None:
        return {"font": None, "size": None}
    fonts = rpr.find("w:rFonts", NS)
    sz = rpr.find("w:sz", NS)
    sig = {
        "ea": _attr(fonts, "eastAsia"),
        "ascii": _attr(fonts, "ascii"),
        "sz": (float(_attr(sz, "val")) / 2.0) if sz is not None and _attr(sz, "val") else None,
        "b": _onoff(rpr, "w:b"),
        "i": _onoff(rpr, "w:i"),
        "u": _attr(rpr.find("w:u", NS), "val"),
        "color": _attr(rpr.find("w:color", NS), "val"),
    }
    return sig


def _border_snap(ppr):
    """段落边框：红头下面的红色分隔线就在这里"""
    if ppr is None:
        return None
    pbdr = ppr.find("w:pBdr", NS)
    if pbdr is None:
        return None
    out = {}
    for side in ("top", "bottom", "left", "right"):
        el = pbdr.find("w:" + side, NS)
        if el is None:
            continue
        out[side] = {"val": _attr(el, "val"), "sz": _attr(el, "sz"),
                     "color": _attr(el, "color"), "space": _attr(el, "space")}
    return out or None


def _para_snap(p, idx):
    ppr = p.find("w:pPr", NS)
    ind = ppr.find("w:ind", NS) if ppr is not None else None
    sp = ppr.find("w:spacing", NS) if ppr is not None else None
    jc = ppr.find("w:jc", NS) if ppr is not None else None
    style = ppr.find("w:pStyle", NS) if ppr is not None else None
    sect = ppr.find("w:sectPr", NS) if ppr is not None else None
    runs = []
    for r in p.iter(_q("r")):
        runs.append(_run_sig(r))
    uniq = []
    for s in runs:
        if s not in uniq:
            uniq.append(s)
    txt = _text(p)
    return {
        "i": idx,
        "text": txt[:40],
        "len": len(txt),
        "sha": _digest(txt),
        "style": _attr(style, "val"),
        "jc": _attr(jc, "val"),
        "ind": None if ind is None else {
            "first": _attr(ind, "firstLine"),
            "firstChars": _attr(ind, "firstLineChars"),
            "left": _attr(ind, "left"),
            "leftChars": _attr(ind, "leftChars"),
            "right": _attr(ind, "right"),
            "rightChars": _attr(ind, "rightChars"),
        },
        "spacing": None if sp is None else {
            "before": _attr(sp, "before"),
            "after": _attr(sp, "after"),
            "line": _attr(sp, "line"),
            "rule": _attr(sp, "lineRule"),
        },
        "runs": len(runs),
        "runfmt": uniq[:4],
        "has_sect": sect is not None,
        "border": _border_snap(ppr),
        "has_graphic": p.find(".//w:drawing", NS) is not None,
        "has_pagefield": ("PAGE" in etree.tostring(p, encoding="unicode")),
    }


def _page_snap(sect):
    pgsz = sect.find("w:pgSz", NS)
    pgmar = sect.find("w:pgMar", NS)
    grid = sect.find("w:docGrid", NS)
    out = {
        "w_cm": _tw(_attr(pgsz, "w")),
        "h_cm": _tw(_attr(pgsz, "h")),
        "orient": _attr(pgsz, "orient"),
        "margin_cm": {
            "top": _tw(_attr(pgmar, "top")),
            "bottom": _tw(_attr(pgmar, "bottom")),
            "left": _tw(_attr(pgmar, "left")),
            "right": _tw(_attr(pgmar, "right")),
            "header": _tw(_attr(pgmar, "header")),
            "footer": _tw(_attr(pgmar, "footer")),
        },
        "grid": None if grid is None else {
            "type": _attr(grid, "type"),
            "linePitch": _attr(grid, "linePitch"),
            "charSpace": _attr(grid, "charSpace"),
        },
    }
    return out


def _footer_snap(z):
    out = []
    for name in sorted(n for n in z.namelist() if re.match(r"word/footer\d*\.xml$", n)):
        root = etree.fromstring(z.read(name))
        out.append({
            "file": name,
            "text": _text(root)[:40],
            "has_PAGE": b"PAGE" in z.read(name),
            "jc": [(_attr(j.find("w:pPr/w:jc", NS), "val")) for j in root.iter(_q("p"))][:2],
        })
    return out


def _table_snap(tb):
    rows = tb.findall("w:tr", NS)
    cols = 0
    for tr in rows[:1]:
        cols = len(tr.findall("w:tc", NS))
    sizes = []
    for tr in rows:
        for tc in tr.findall("w:tc", NS):
            for p in tc.findall("w:p", NS):
                for s in _runs_sizes(p):
                    if s is not None:
                        sizes.append(s)
    return {"rows": len(rows), "cols": cols, "sizes": sorted(set(sizes))}


def _runs_sizes(p):
    for r in p.iter(_q("r")):
        rpr = r.find("w:rPr", NS)
        sz = rpr.find("w:sz", NS) if rpr is not None else None
        yield (float(_attr(sz, "val")) / 2.0) if sz is not None and _attr(sz, "val") else None


def snapshot(path):
    with zipfile.ZipFile(path) as z:
        doc = etree.fromstring(z.read("word/document.xml"))
        body = doc.find("w:body", NS)
        paras, tables, sects = [], [], []
        pi = 0
        for el in body:
            if el.tag == _q("p"):
                paras.append(_para_snap(el, pi))
                pi += 1
                inner = el.find("w:pPr/w:sectPr", NS)
                if inner is not None:
                    sects.append(_page_snap(inner))
            elif el.tag == _q("tbl"):
                tables.append(_table_snap(el))
                tblpr = el.find("w:tblPr", NS)
                _ = tblpr
        final = body.find("w:sectPr", NS)
        if final is not None:
            sects.append(_page_snap(final))
        settings = b""
        if "word/settings.xml" in z.namelist():
            settings = z.read("word/settings.xml")
        styles = b""
        if "word/styles.xml" in z.namelist():
            styles = z.read("word/styles.xml")
        data = {
            "file": os.path.basename(path),
            "pages": sects,
            "even_odd": b"evenAndOddHeaders" in settings,
            "default_font_xml": _default_style_font(styles),
            "paras": paras,
            "tables": tables,
            "footer": _footer_snap(z),
            "counts": {"paras": len(paras), "tables": len(tables), "pages": len(sects)},
        }
    return data


def _default_style_font(styles_xml):
    if not styles_xml:
        return None
    try:
        root = etree.fromstring(styles_xml)
    except Exception:
        return None
    for st in root.findall("w:style", NS):
        if _attr(st, "default") == "1" and _attr(st, "type") == "paragraph":
            rpr = st.find("w:rPr", NS)
            fonts = rpr.find("w:rFonts", NS) if rpr is not None else None
            sz = rpr.find("w:sz", NS) if rpr is not None else None
            return {"ea": _attr(fonts, "eastAsia"),
                    "ascii": _attr(fonts, "ascii"),
                    "sz": (float(_attr(sz, "val")) / 2.0) if sz is not None and _attr(sz, "val") else None}
    return None


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(2)
    p = sys.argv[1]
    data = snapshot(p)
    if "-o" in sys.argv:
        out = sys.argv[sys.argv.index("-o") + 1]
        with open(out, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        print("写入", out)
    else:
        print(json.dumps(data, ensure_ascii=False, indent=1))
