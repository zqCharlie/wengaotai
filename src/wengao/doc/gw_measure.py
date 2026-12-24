# -*- coding: utf-8 -*-
"""按真实字体量文字的宽度（磅）。

标题回行要知道「这一行到底多宽」，光按字数 × 字号估，遇到数字、英文、
半角标点会偏胖，遇到窄字体又偏瘦。这里直接问 Windows GDI：用指定字体
写出这段字，返回排版宽度。量不了（非 Windows、字体取不到）就返回 None，
调用方回落到按字数估。
"""

import ctypes
import ctypes.wintypes as wt

DPI = 96.0                      # GDI 用 96 dpi 建字体，宽度再折回磅
PT_PER_PX = 72.0 / DPI

_gdi = None
_user = None
_dc = None
_fonts = {}                     # (face, size_pt, bold) -> HFONT
_cache = {}                     # (face, size_pt, bold, text) -> 宽度磅

# O17：量宽缓存的 key 里带着**整段文本**，长文档批量处理时会一直涨。
# 上限按条目数算（不按字节，字节算起来本身就要遍历），超了整批清空而不是
# 逐条淘汰：这里的命中率靠「同一段反复量」，旧条目本来就不该留着。
# 50000 条的实测占用在 20 MB 量级，比「跑 20 份稿子内存翻倍」划算得多。
CACHE_MAX = 50000
_cache_evictions = 0


def cache_stats():
    """给诊断用：条目数、上限、清空过几次。"""
    return {"条目": len(_cache), "上限": CACHE_MAX, "清空次数": _cache_evictions}


def clear_cache():
    """显式清空（切换大稿、插件刷新时调用）。返回清掉的条数。"""
    global _cache_evictions
    n = len(_cache)
    _cache.clear()
    if n:
        _cache_evictions += 1
    return n


class _LOGFONTW(ctypes.Structure):
    _fields_ = [
        ("lfHeight", wt.LONG), ("lfWidth", wt.LONG),
        ("lfEscapement", wt.LONG), ("lfOrientation", wt.LONG),
        ("lfWeight", wt.LONG), ("lfItalic", ctypes.c_byte),
        ("lfUnderline", ctypes.c_byte), ("lfStrikeOut", ctypes.c_byte),
        ("lfCharSet", ctypes.c_byte), ("lfOutPrecision", ctypes.c_byte),
        ("lfClipPrecision", ctypes.c_byte), ("lfQuality", ctypes.c_byte),
        ("lfPitchAndFamily", ctypes.c_byte),
        ("lfFaceName", ctypes.c_wchar * 32),
    ]


_ERR = ""


def _init():
    """建一个内存 DC；失败就返回 False（调用方回落）"""
    global _gdi, _user, _dc, _ERR
    if _dc is not None:
        return True
    if _gdi is not None:
        return False
    try:
        _gdi = ctypes.WinDLL("gdi32")
        _user = ctypes.WinDLL("user32")
        _gdi.CreateCompatibleDC.restype = wt.HDC
        _gdi.CreateCompatibleDC.argtypes = [wt.HDC]
        _gdi.CreateFontW.restype = wt.HFONT
        _gdi.CreateFontW.argtypes = [
            ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            wt.DWORD, wt.DWORD, wt.DWORD, wt.DWORD, wt.DWORD,
            wt.DWORD, wt.DWORD, wt.DWORD, wt.LPCWSTR]
        _gdi.SelectObject.restype = wt.HGDIOBJ
        _gdi.SelectObject.argtypes = [wt.HDC, wt.HGDIOBJ]
        _gdi.GetTextExtentPoint32W.argtypes = [
            wt.HDC, wt.LPCWSTR, ctypes.c_int, ctypes.POINTER(wt.SIZE)]
        dc = _gdi.CreateCompatibleDC(None)
        if not dc:
            return False
        _dc = dc
        return True
    except Exception as exc:
        _ERR = "%s: %s" % (type(exc).__name__, exc)
        _gdi = None
        return False


def last_error():
    """初始化失败的原因（排查用）"""
    return _ERR


def _font(face, size_pt, bold):
    key = (face, round(float(size_pt), 2), bool(bold))
    if key in _fonts:
        return _fonts[key]
    h = -int(round(float(size_pt) * DPI / 72.0))
    lf = _LOGFONTW()
    lf.lfHeight = h
    lf.lfWeight = 700 if bold else 400
    lf.lfCharSet = 134                 # GB2312，中文系统上的宋体/仿宋/黑体都在这个字符集里
    lf.lfOutPrecision = 3              # OUT_TT_PRECIS
    lf.lfQuality = 5                   # CLEARTYPE_QUALITY
    lf.lfFaceName = face[:31]
    face_p = ctypes.c_wchar_p(face[:31])
    hf = _gdi.CreateFontW(lf.lfHeight, 0, 0, 0, lf.lfWeight, 0, 0, 0,
                          lf.lfCharSet, lf.lfOutPrecision, lf.lfClipPrecision,
                          lf.lfQuality, lf.lfPitchAndFamily, face_p)
    _fonts[key] = hf
    return hf


def available():
    return _init()


def text_width_pt(text, face, size_pt, bold=False):
    """这段字在这个字号下排出来多宽（磅）；量不了返回 None"""
    global _cache_evictions
    if not text:
        return 0.0
    if not _init():
        return None
    key = (face, round(float(size_pt), 2), bool(bold), text)
    if key in _cache:
        return _cache[key]
    try:
        hf = _font(face, size_pt, bold)
        old = _gdi.SelectObject(_dc, hf)
        sz = wt.SIZE()
        ok = _gdi.GetTextExtentPoint32W(_dc, text, len(text), ctypes.byref(sz))
        _gdi.SelectObject(_dc, old)
        if not ok:
            return None
        w = sz.cx * PT_PER_PX
        if len(_cache) >= CACHE_MAX:          # O17：到顶就整批清，不让它线性涨下去
            _cache.clear()
            _cache_evictions += 1
        _cache[key] = w
        return w
    except Exception:
        return None
