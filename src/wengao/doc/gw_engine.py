# -*- coding: utf-8 -*-
"""公文排版引擎：把 Word 文档按指定标准重排。

与界面无关，可单独被命令行或其它脚本调用。
"""

import os
import re
import shutil
import tempfile
import time
from wengao.infra import gw_paths as P

from docx import Document
from docx.shared import Pt
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn

from wengao.infra import gw_config as CFG
from wengao.infra import gw_atomic as ATOMIC
from wengao.infra import gw_naming as NAMING
from wengao.doc import gw_conv as CONV
from wengao.doc import gw_kinds as KINDS
from wengao.doc import gw_layout as LAYOUT
from wengao.doc.gw_title import (  # noqa: F401  标题回行算法独立成 gw_title
    _ascii,
    text_width_pt,
    _cut_by_width,
    NO_START,
    NO_END,
    _balance_quotes,
    _fix_punct_breaks,
    _layout_title_by_width,
    title_lines,
)

from wengao.doc.gw_docx import (  # noqa: F401  写入层搬出去了，这里保持原名可用
    SPACE_CHARS,
    trim_para, squeeze_inner_space,
    set_title_lines,
    _table_has_header,
    _fit_table_width,
    style_tables,
    FONT_ALIAS,
    STEM_CANON,
    installed_fonts,
    pick_font,
    cjk_font_list,
    FONT_ROLES, font_plan, missing_fonts, stamp_font_note,
    set_run_font, set_indent, set_para, fld_run,
    setup_section, set_doc_grid, _clear_footer, setup_page_number,
    drop_numbering, _cn_num, _num_str, Numbering,
    _cancel_style_numbering, expand_numbering, _para_has_red, _red_header_candidate,
    strip_existing_header, _side_border, _bottom_border, _em_width,
    build_header, build_tail, build_seal, pin_tail_frame, word_available, wps_available,
    apply_style, has_graphic, has_break_or_sect, GRAPHIC_TAGS, split_runs_at, save_docx,
    office_engine, EngineError, fix_wenhao_brackets, fix_halfwidth_punct, add_gutter,
    ERR_HINTS, MM2PT, RED_HEXES,
    _office_app, _word_app, _save_as, _com_reason,
    convert_to_docx, export_pdf, export_pdf_checked, pin_tail, check_dir, dir_writable,
)
from wengao.doc.gw_parse import (RE_H1, RE_H2, RE_H3, RE_H4, RE_H2_SENT, RE_H2_ONLY,
                      RE_DATE, RE_DATE_ISO, RE_WENHAO, ORG_WORDS,
                      is_zhusong, build_context, inline_h2_cut, classify,
                      is_header_part, header_lead)

WORD_EXTS = (".docx", ".doc", ".rtf", ".dotx", ".dot", ".docm", ".wps")
NATIVE_EXTS = (".docx",)

# ---------------------------------------------------------------- 预设标准
# 数值一律来自 规则\出厂规则.json（gw_config 已读入）。这里不留任何格式字面量，
# 改标准请改规则文件，不要回来改代码。
PRESETS = CFG.STANDARD


def is_blank(p):
    return not p.text.strip() and not has_break_or_sect(p) and not has_graphic(p)


BRACKET_SEQ = re.compile(r"^\s*[(（]\s*([一二三四五六七八九十百]+|\d{1,2})\s*[)）]")


def normalize_heading_brackets(paras, red_idx=()):
    """段落以「(一)」「(1)」开头时，把这对半角括号改成全角「（）」。

    只动序号这一对，正文中间的括号（如「（此件公开发布）」或英文括注）不碰；
    版头段落跳过。返回改了几段。
    """
    n = 0
    for i, p in enumerate(paras):
        if i in red_idx:
            continue
        t = p.text
        m = BRACKET_SEQ.match(t)
        if not m:
            continue
        head = t[:m.end()]
        if "（" in head and "）" in head:
            continue
        new = head.replace("(", "（").replace(")", "）")
        if new == head:
            continue
        for r in p.runs:
            if "(" in r.text or ")" in r.text:
                r.text = r.text.replace("(", "（").replace(")", "）", 1)
        if p.text.startswith(new):
            n += 1
    return n


RE_H2_ONLY = re.compile(r"^[（(]\s*[一二三四五六七八九十百]+\s*[）)][^。；！？]{1,38}。\s*$")


def _strip_leading_ws(p):
    for r in p.runs:
        t = r.text
        if t.strip():
            r.text = t.lstrip()
            return
        r.text = ""


def merge_inline_h2(paras, skip=None):
    """「（一）xxx。」单独成段时，把紧邻的正文段并回同一段，做到标题句与正文接排。

    只合并「整段就是一句括号序号标题」+「下一段是普通正文」的情形，
    不动文字，只把两个段落合成一段，后续由 inline_h2_cut 切分字体。
    """
    skip = skip or set()

    def ok(p, q):
        if not RE_H2_ONLY.match(p.text.strip()):
            return False
        if has_graphic(q) or has_break_or_sect(q):
            return False
        t = q.text.strip()
        if len(t) < 6:
            return False
        if RE_H1.match(t) or RE_H2.match(t) or RE_H3.match(t) or RE_H4.match(t):
            return False
        if t.startswith(("附件", "主题词")) or RE_WENHAO.match(t):
            return False
        if RE_DATE.match(t) or RE_DATE_ISO.match(t):
            return False
        return True

    n = 0
    i = 0
    while i < len(paras) - 1:
        if i in skip or (i + 1) in skip:
            i += 1
            continue
        p, q = paras[i], paras[i + 1]
        if ok(p, q):
            _strip_leading_ws(q)
            for child in list(q._p):
                if child.tag != qn("w:pPr"):
                    p._p.append(child)
            q._p.getparent().remove(q._p)
            del paras[i + 1]
            n += 1
            continue
        i += 1
    return n


def check_source(src):
    """排版前先体检：不存在 / 空文件 / 格式不支持 / docx 坏包 / 加密，都在这里拦下"""
    if not os.path.exists(src):
        raise EngineError("DAMAGED", "文件不存在：%s" % os.path.basename(src), "文件可能已被移动或删除。")
    if os.path.getsize(src) == 0:
        raise EngineError("EMPTY", "文件是空的：%s" % os.path.basename(src), "0 字节，没有内容可排。")
    ext = os.path.splitext(src)[1].lower()
    if ext not in WORD_EXTS:
        raise EngineError("UNSUPPORTED", "不支持的格式：%s" % (ext or "无扩展名"), ERR_HINTS["UNSUPPORTED"])
    if ext in (".docx", ".dotx", ".docm"):
        import zipfile
        # 质检 R09：docx 被设置了打开密码后，Office 会把它改成 OLE 复合容器
        # （不是 zip）。此前直接交给 zipfile，报「不是有效的 .docx」，
        # 用户看不出真正原因是加密。先看文件头把这种情况单独认出来。
        try:
            with open(src, "rb") as _fh:
                head = _fh.read(8)
        except OSError:
            head = b""
        if head.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
            raise EngineError("ENCRYPTED", "文档已加密：%s" % os.path.basename(src),
                              "这个文件设了打开密码。请用 Word / WPS 打开，"
                              "在「文件 → 信息 → 保护文档」里取消密码后再排版。")
        try:
            with zipfile.ZipFile(src) as z:
                names = z.namelist()
        except zipfile.BadZipFile:
            raise EngineError("DAMAGED", "文件打不开（不是有效的 %s）：%s"
                              % (ext, os.path.basename(src)), ERR_HINTS["DAMAGED"])
        except PermissionError:
            raise EngineError("LOCKED", "文件被占用：%s" % os.path.basename(src), ERR_HINTS["LOCKED"])
        if "word/document.xml" not in names:
            if any(n.startswith("EncryptedPackage") for n in names):
                raise EngineError("ENCRYPTED", "文档已加密：%s" % os.path.basename(src),
                                  ERR_HINTS["ENCRYPTED"])
            raise EngineError("DAMAGED", "文件内容不像 Word 文档：%s" % os.path.basename(src),
                              "可能是被改了扩展名的其它文件。")


def check_writable(path):
    """目标文件是否正被 Word/WPS 打开着"""
    if os.path.exists(path):
        try:
            f = open(path, "r+b")
            f.close()
        except PermissionError:
            raise EngineError("LOCKED", "输出文件正被占用：%s" % os.path.basename(path),
                              "先关掉已经打开的这个文件，或让它自动改成「(2)」另存一份。")
        except OSError:
            pass
    return True


def _open_doc(src):
    try:
        return Document(src)
    except Exception as exc:
        msg = str(exc)
        if "Package not found" in msg or "not a zip" in msg.lower():
            raise EngineError("DAMAGED", "文件打不开：%s" % os.path.basename(src),
                              ERR_HINTS["DAMAGED"])
        raise EngineError("DAMAGED", "解析失败：%s（%s）" % (os.path.basename(src), msg),
                          ERR_HINTS["DAMAGED"])


def _prepare(src, cfg, log=print):
    """把源文档加工到「段落已定」的状态：删空行、拆自动编号、合并首句二级标题。

    返回 (doc, paras, red_idx)。排版与结构预览都从这里出发——
    两边必须看到同一批段落、同一套编号，否则用户在结构页改的那一段，
    到排版时就对不上了。
    """
    doc = _open_doc(src)
    hdr = cfg.get("header") or {}
    header_on = bool(hdr.get("enabled"))
    keep_red = not header_on

    if header_on:
        n = strip_existing_header(doc)
        if n:
            log("  原文已有版头 %d 段（红头/份号/密级/文号/签发人），已替换为当前设置的版头" % n)

    if cfg.get("remove_blank", True):
        for p in list(doc.paragraphs):
            if is_blank(p):
                p._p.getparent().remove(p._p)

    for sec in doc.sections:
        setup_section(sec, cfg)

    paras = list(doc.paragraphs)
    red_idx = set()
    if keep_red:
        for i, p in enumerate(paras):
            t = p.text.strip()
            if t and (_red_header_candidate(p, t) or RE_WENHAO.match(t) or t.startswith("签发人")):
                red_idx.add(i)

    nnum = expand_numbering(paras, doc, red_idx)
    lead = header_lead(paras, red_idx)          # 原文版头保留时一个字都不动
    n_sp = 0
    for i, p in enumerate(paras):
        if i not in red_idx and i not in lead:
            trim_para(p)
            if squeeze_inner_space(p):
                n_sp += 1
    if n_sp:
        log("  段中多余空格压缩 %d 段" % n_sp)

    # 半角括号归一：层级序号「(一)」「(1)」一律写成全角，正文里其它括号不动
    n_br = normalize_heading_brackets(paras, red_idx)
    if n_br:
        log("  半角括号归一 %d 段（层级序号改全角）" % n_br)

    if cfg.get("inline_h2", True):
        n_merge = merge_inline_h2(paras, red_idx)
        if n_merge:
            log("  首句二级标题合并 %d 段（标题句与正文接排）" % n_merge)
    return doc, paras, red_idx, nnum


# 结构页展示用：kind -> 中文名。改判下拉里用的是同一份，顺序即菜单顺序
OUTLINE_CN = {
    "title": "标题", "title_cont": "标题续行", "zhusong": "主送机关",
    "h1": "一级标题", "h2": "二级标题", "h3": "三级标题", "h4": "四级标题",
    "body": "正文", "attach": "附件说明", "attach_cont": "附件条目",
    "attach_page": "附件页首", "attach_title": "附件标题",
    "sign": "发文机关署名", "date": "成文日期", "note": "附注",
    "passed": "会议通过说明",
    "figure": "图片段", "roster": "名单/分送",
}
OUTLINE_ORDER = ["title", "title_cont", "zhusong", "h1", "h2", "h3", "h4", "body",
                 "roster", "sign", "date", "attach", "attach_cont", "attach_page",
                 "attach_title", "note", "passed", "figure"]


# O17：转换缓存（含上限、TTL、目录回收）已搬进 `gw_conv`——引擎的 520 行护栏
# 见 test_layers，那段近百行的淘汰逻辑会把编排挤出去。这里只留一个名字，
# 结构页与诊断包按老名字 `E.ensure_docx` 调还是能通。
ensure_docx = CONV.ensure


def outline(src, cfg, log=print, overrides=None):
    """列出「这一段会被当成什么」：段落序号、首句、类型、是否被人工改判。

    段落序号是**预处理之后**的序号（空行已删、自动编号已拆），
    与排版时看到的是同一批段落；overrides 就用这个序号做键。
    """
    doc, paras, red_idx, _nnum = _prepare(ensure_docx(src, log), cfg, log)
    ctx = build_context(paras, red_idx, cfg)
    ov = overrides or {}
    rows, prev = [], None
    for i, p in enumerate(paras):
        t = p.text.strip()
        if not t and not has_graphic(p):
            continue
        if i in red_idx:
            continue
        kind = ov.get(i) or classify(i, p.text, ctx, prev, cfg)
        rows.append({"i": i, "text": t, "kind": kind, "fixed": i in ov,
                     "first": bool(ctx.get("title_idx") == i)})
        prev = kind
    return rows


class Cancelled(Exception):
    """用户点了取消：引擎在检查点抛出，已经改到一半的文档不保存"""


def format_docx(src, dst, cfg, fonts=None, log=print, overrides=None, should_stop=None):
    fonts = fonts or installed_fonts()
    doc, paras, red_idx, nnum = _prepare(src, cfg, log)
    hdr = cfg.get("header") or {}
    header_on = bool(hdr.get("enabled"))
    keep_red = not header_on
    ov = overrides or {}
    fix_wenhao_brackets(paras, cfg, log)
    # 迭代18：校验会报的中文半角标点在排版输出前直接转全角（含主送机关冒号）
    fix_halfwidth_punct(paras, log)
    try:
        for tb in doc.tables:
            for row in tb.rows:
                for cell in row.cells:
                    fix_halfwidth_punct(cell.paragraphs, log)
    except Exception:
        pass

    ctx = build_context(paras, red_idx, cfg)
    # 署名与日期的右空要看两个字串长短（盖章件署名以日期居中；不盖章件日期右移 2 字），
    # 所以先量一次，塞进 cfg 供 gw_layout.paragraph_spec 取用
    _sign = _date = None
    for i, k in (ctx.get("sign_idx") or {}).items():
        if k == "sign" and _sign is None:
            _sign = paras[i].text
        elif k == "date":
            _date = paras[i].text
    if _sign or _date:
        sr, dr = LAYOUT.sign_date_right(cfg, _sign, _date)
        if sr is not None:
            cfg = dict(cfg)
            cfg["_sign_right"], cfg["_date_right"] = sr, dr
            cfg["_sign_text"], cfg["_date_text"] = _sign, _date
    title_ref = paras[ctx["title_idx"]] if ctx["title_idx"] is not None else None
    head_keep = red_idx | set(range(ctx["title_idx"])) if (keep_red and ctx["title_idx"]) else red_idx
    counts = {}
    prev = None
    for i, p in enumerate(paras):
        if not p.text.strip() and not has_graphic(p):
            continue
        if i in head_keep:
            continue  # 没启用版头时，原文自带的红头连文号一起原样保留，不刷成黑字
        if should_stop is not None and i % 20 == 0 and should_stop():
            raise Cancelled("第 %d 段被用户取消" % (i + 1))
        drop_numbering(p)
        kind = apply_style(p, ov.get(i) or classify(i, p.text, ctx, prev, cfg), cfg, fonts)
        counts[kind] = counts.get(kind, 0) + 1
        prev = kind

    style_tables(doc, cfg, fonts)
    if header_on:
        build_header(doc, cfg, fonts, log)
        if title_ref is not None:
            line_pt = (float(cfg["line_value"]) if cfg["line_mode"] == "fixed"
                       else cfg["size_body"] * 1.5)
            title_ref.paragraph_format.space_before = Pt(line_pt * 2)
    if cfg.get("page_numbers", True):
        setup_page_number(doc, cfg, fonts)
    add_gutter(doc, cfg, log)
    # 印章：盖章件要压在署名与日期上，锚到最后一个日期段
    seal_date = None
    for i, k in (ctx.get("sign_idx") or {}).items():
        if k == "date":
            seal_date = paras[i]
    if cfg.get("印章", {}).get("启用"):
        build_seal(doc, cfg, fonts, anchor_para=seal_date, log=log)
    n_tail = build_tail(doc, cfg, fonts, log)
    if n_tail:
        counts["版记"] = n_tail

    # 全是空段的文档别存出一个坏包
    if not doc.paragraphs and not doc.tables:
        doc.add_paragraph("")

    # 字体降级留痕：写进文档「备注」属性，不碰正文；本机字体齐全时什么都不写
    note = stamp_font_note(doc, cfg=cfg, fonts=fonts)
    if note and log:
        log("  " + note)

    # 分页自控：标题不孤悬、署名独占页补「（此页无正文）」
    try:
        from wengao.doc import gw_paginate as PAG
        PAG.apply(doc, cfg, log=log)
    except Exception as exc:                     # 分页是增强项，失败不能毁掉整篇排版
        if log:
            log("  分页分析跳过：%s" % exc)

    check_writable(dst)
    # O12：写盘走写入层的 `save_docx`——同目录临时文件 + zip 自检 + os.replace。
    # 这样「成品存在」就等价于「成品完整」：磁盘满/断电/被杀进程只会在目标旁边
    # 留下一个 .gwpart 临时文件，不会把旧的那份截断成半截包。
    # （先落在这里是因为写入层就在隔壁一行；宁可多一层调用，也不让引擎
    #  自己再写一遍 os.replace 的逻辑。）
    save_docx(doc, dst)

    detail = "、".join("%s %d 段" % (k, v) for k, v in sorted(counts.items()))
    if nnum:
        detail += "；自动编号还原 %d 段" % nnum
    log("  识别结果：%s" % detail)
    return counts


# ---------------------------------------------------------------- 对外任务

def unique_path(path, named=False):
    """同名文件已存在时自动加序号，避免覆盖既有成果。

    `named=True` 表示这个文件名**是用户模板指定**的（O10 命名模板）：
    用户写了 `{文号}.docx` 就是希望同名稿件覆盖同一份成品，
    再加 `(2)` 会让他每次导出都多一个副本。默认 False 保持老行为。
    """
    if named or not os.path.exists(path):
        return path
    base, ext = os.path.splitext(path)
    i = 2
    while os.path.exists("%s(%d)%s" % (base, i, ext)):
        i += 1
    return "%s(%d)%s" % (base, i, ext)


# O10：命名模板的实现搬进 `gw_naming`（infra）——作业模型要预测落点、
# 界面要实时预览，三处必须用同一份算法，否则「排出来的名字」与「清单里记的名字」
# 会不一样，续跑永远判「成品不在」。这里只留一行转发。
out_name = NAMING.out_name


def process_file(src, out_dir, cfg, fonts=None, to_pdf=False, log=print, overrides=None,
                 should_stop=None):
    """处理单个文件，返回 (输出 docx 路径, 输出 pdf 路径或 None)

    O13：`should_stop` 一路透传到 `format_docx` 的段落检查点、PDF 导出前后与
    `pin_tail` 前后。以前只有 `format_docx` 认这个参数，而 `process_file`
    不传，于是界面点「停止」要等一整份文件跑完——大稿能等几十秒。
    O10：成品名改由 `cfg["naming"]` 的模板决定，默认仍是 `原名_排版.docx`。
    """
    fonts = fonts or installed_fonts()
    check_source(src)

    def stop_now():
        return should_stop is not None and should_stop()

    ext = os.path.splitext(src)[1].lower()
    base = os.path.splitext(os.path.basename(src))[0]
    check_dir(out_dir)                                    # 只读目录在这里就拦下（提示换目录）
    # O10：模板是用户指定就必须照办（同名覆盖同一份成品），
    # 默认的 `原名_排版` 仍走 `(2)` 追加，与 v4.1.9 之前完全一致。
    named = NAMING.template_of(cfg) != NAMING.DEFAULT
    dst = unique_path(os.path.join(out_dir, out_name(src, cfg)), named=named)

    if stop_now():
        raise Cancelled("还没开始就被取消")
    # O15：统一前缀 gw-<kind>-，启动清理与「一键清理缓存」才认得出来。
    # 老前缀 gwfmt_ / gwconv_ 仍在清理规则里兼容（见 gw_paths.cleanup_stale_temp）。
    tmpdir = tempfile.mkdtemp(prefix="gw-fmt-", dir=P.temp_dir())
    try:
        work = src
        if ext not in NATIVE_EXTS:
            work = convert_to_docx(src, tmpdir, log)
        counts = format_docx(work, dst, cfg, fonts, log, overrides=overrides,
                             should_stop=should_stop)
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)

    n_tail = (counts or {}).get("版记", 0)
    if n_tail:
        if stop_now():
            # 取消：成品已完整写出（只是没贴底），不动它；记取消由上层做
            raise Cancelled("版记贴底前被取消（成品已完整，仅未贴底）")
        pin_tail(dst, n_tail, cfg, log)

    pdf = None
    if to_pdf:
        if stop_now():
            raise Cancelled("导出 PDF 前被取消（docx 成品已完整）")
        pdf = unique_path(os.path.splitext(dst)[0] + ".pdf", named=named)
        export_pdf_checked(dst, pdf, log=log)      # 导完顺手回读字体嵌入
        log("  已导出 PDF")
    return dst, pdf
