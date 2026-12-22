# -*- coding: utf-8 -*-
"""A4 预览：docx → PDF（Word 或 WPS）→ 位图（pypdfium2），带磁盘缓存与明确的失败原因。

预览是「看效果」用的旁路：任何一步失败都只返回原因，绝不影响排版与校验本身。
"""
import hashlib
import os
import tempfile

from wengao.doc import gw_engine as E

# 预览用哪个内核：paint（离线自绘，不借 Office）/ auto（WPS 优先，v2.28 起）/ word / wps
ENGINE = "auto"
_ENGINES = ("paint", "auto", "word", "wps")
_LAST = {"mode": ""}          # 最近一次真正画出来用的是哪条路：paint / pdf


def set_engine(key):
    global ENGINE
    ENGINE = key if key in _ENGINES else "auto"
    return ENGINE


def mode():
    """这次会用哪条路，以及为什么（用于界面上那句话，别让人猜）"""
    if ENGINE == "paint":
        return "paint", "离线自绘"
    if E.office_engine(ENGINE):
        return "pdf", ""
    if ENGINE == "auto":
        return "paint", "本机没有 Word / WPS，改用离线自绘"
    return "paint", "没找到 %s，改用离线自绘" % ("Word" if ENGINE == "word" else "WPS")


def last_mode():
    return _LAST.get("mode", "")


def diffs():
    """离线自绘与 Word 的已知差异（验收要求明写出来，不藏）"""
    return [
        "字距：整行略宽时按比例压缩，不做 Word 那种逐字微调",
        "断行：只判常见行首/行末禁则，没有完整的标点挤压与英文断词",
        "表格：只画行列线与单元格文字，合并单元格、底纹、斜线不还原",
        "页眉页脚、页码、装订线不画（它们由版式层保证，不靠预览看）",
        "页数：按版心逐行累加，与 Word 导出偶有 ±1 页出入时以 Word 为准；"
        "长稿会累积偏差（200 页稿实测 182 页对 Word 191 页，差 4.7%——自绘满页放 22 行，"
        "Word 同一行距下实际只放 21 行）",
    ]


class PreviewError(Exception):
    def __init__(self, code, msg):
        Exception.__init__(self, msg)
        self.code = code
        self.msg = msg


def cache_dir():
    """预览缓存：数据根目录 cache/preview，不再写 %TEMP%/LOCALAPPDATA"""
    from wengao.infra import gw_paths as P
    d = os.path.join(P.cache_dir(), "preview")
    try:
        os.makedirs(d, exist_ok=True)
    except Exception:
        d = os.path.join(P.temp_dir(), "gw_preview")
        os.makedirs(d, exist_ok=True)
    return d


def _stamp(path):
    try:
        st = os.stat(path)
        return "%s|%d|%d" % (os.path.abspath(path).lower(), st.st_mtime_ns, st.st_size)
    except Exception:
        return os.path.abspath(path).lower()


def _key(path, page):
    return hashlib.md5((_stamp(path) + "|p%d" % page).encode("utf-8")).hexdigest()[:20]


def pdf_for(docx_path):
    """docx 缓存成 PDF；返回 (pdf_path, 是否新转)。Word 不在就用 WPS"""
    key = hashlib.md5((_stamp(docx_path) + "|pdf|" + ENGINE).encode("utf-8")).hexdigest()[:20]
    out = os.path.join(cache_dir(), key + ".pdf")
    if os.path.exists(out) and os.path.getsize(out) > 1024:
        return out, False
    if not E.office_engine(ENGINE):
        raise PreviewError("NO_OFFICE",
                           "预览要先把 docx 导成 PDF，本机 Word 与 WPS 都没有。")
    tmp = out + ".part.pdf"
    try:
        E.export_pdf(docx_path, tmp, ENGINE)
    except E.EngineError as exc:
        raise PreviewError(getattr(exc, "code", "FAIL"), str(exc))
    except Exception as exc:
        raise PreviewError("FAIL", "导出 PDF 失败：%s" % exc)
    try:
        os.replace(tmp, out)
    except Exception:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except Exception:
            pass
        raise PreviewError("FAIL", "预览缓存写入失败。")
    return out, True


def _open(pdf_path):
    try:
        import pypdfium2 as pdfium
    except Exception:
        raise PreviewError("NO_ENGINE", "预览组件缺失，建议重装工具。")
    return pdfium.PdfDocument(pdf_path)


def page_count(docx_path):
    if mode()[0] == "paint":
        from wengao.doc import gw_paint as PA
        try:
            return PA.page_count(docx_path)
        except PA.PaintError as exc:
            raise PreviewError(exc.code, exc.msg)
    pdf, _ = pdf_for(docx_path)
    doc = _open(pdf)
    try:
        return len(doc)
    finally:
        try:
            doc.close()
        except Exception:
            pass


def render_page(docx_path, page, box_w, box_h, dpi_cap=150):
    """把第 page 页（从 1 开始）画成能放进 box 的 PIL 图；返回 (image, 总页数)"""
    if mode()[0] == "paint":
        from wengao.doc import gw_paint as PA
        _LAST["mode"] = "paint"
        try:
            return PA.render_page(docx_path, page, box_w, box_h,
                                  max_px_per_mm=min(4.2, dpi_cap / 25.4))
        except PA.PaintError as exc:
            raise PreviewError(exc.code, exc.msg)
    _LAST["mode"] = "pdf"
    pdf, _ = pdf_for(docx_path)
    from PIL import Image
    doc = _open(pdf)
    try:
        total = len(doc)
        if total < 1:
            raise PreviewError("EMPTY", "这份文档没有页面。")
        page = max(1, min(int(page), total))
        w_pt, h_pt = doc[page - 1].get_size()
        if not w_pt or not h_pt:
            raise PreviewError("EMPTY", "页面尺寸异常，无法预览。")
        zoom = min(box_w / w_pt, box_h / h_pt)
        zoom = max(0.12, min(zoom, dpi_cap / 72.0))
        png = os.path.join(
            cache_dir(),
            _key(docx_path, page * 1000 + int(round(zoom * 100))) + ".png")
        if os.path.exists(png) and os.path.getsize(png) > 512:
            try:
                img = Image.open(png)
                img.load()
                return img, total
            except Exception:
                pass
        bmp = doc[page - 1].render(scale=zoom, rotation=0)
        img = bmp.to_pil().convert("RGB")
        try:
            bmp.close()
        except Exception:
            pass
        try:
            img.save(png)
        except Exception:
            pass
        return img, total
    finally:
        try:
            doc.close()
        except Exception:
            pass
