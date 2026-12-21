# -*- coding: utf-8 -*-
"""PDF 字体嵌入回读：不装 pypdf 也能查。

思路只有三步：
  ① 把 PDF 拆成对象（顺带把对象流 /ObjStm 里的对象也展开）；
  ② 对压过的流解密（FlateDecode → zlib）；
  ③ 找每个字体的 /BaseFont 与它的 /FontDescriptor 里有没有 /FontFile、/FontFile2、/FontFile3。

「全部嵌入」= 每个字体都有字体文件，且文件流不是空的。子集靠 /BaseFont 前缀认：
Word / WPS 导出时会把用到的字裁成子集，名字写成 `ABCDEF+宋体` 这种六位大写字母 + 加号。
"""
import os
import re
import zlib

# ------------------------------------------------------------------ 出错

class PdfError(Exception):
    def __init__(self, code, msg):
        Exception.__init__(self, msg)
        self.code = code
        self.msg = msg


# ------------------------------------------------------------------ 拆对象
_OBJ_RE = re.compile(rb"(?<![0-9])(\d{1,7})\s+(\d{1,3})\s+obj\b")
_STREAM_RE = re.compile(rb"(?<![A-Za-z])stream(?![A-Za-z])")
_LEN_RE = re.compile(rb"/Length\s+(\d+)")


def _eol(data, i):
    if data[i:i + 2] == b"\r\n":
        return i + 2
    if data[i:i + 1] in (b"\r", b"\n"):
        return i + 1
    return i


def _objects(data):
    """num → {"dict": dict 原始字节, "stream": 流原始字节}"""
    objs = {}
    for m in _OBJ_RE.finditer(data):
        num = int(m.group(1))
        p = m.end()
        sm = _STREAM_RE.search(data, p)
        em = data.find(b"endobj", p)
        if sm is not None and (em < 0 or sm.start() < em):
            d = data[p:sm.start()]
            lm = _LEN_RE.search(d)
            if lm:
                s = _eol(data, sm.end())
                n = int(lm.group(1))
                objs[num] = {"dict": d, "stream": data[s:s + n]}
                continue
        if em < 0:
            continue
        objs[num] = _split(data[p:em])
    return objs


def _split(chunk):
    sm = _STREAM_RE.search(chunk)
    if sm is None:
        return {"dict": chunk, "stream": b""}
    d = chunk[:sm.start()]
    body = chunk[_eol(chunk, sm.end()):]
    e = body.find(b"endstream")
    if e >= 0:
        body = body[:e]
    return {"dict": d, "stream": body.rstrip(b"\r\n")}


def _decode(obj):
    """把流解出来；不认识的滤镜就原样返回"""
    raw = obj.get("stream") or b""
    if not raw:
        return b""
    d = obj.get("dict") or b""
    if b"/FlateDecode" not in d:
        return raw
    for attempt in (raw, raw.lstrip(b"\r\n")):
        try:
            return zlib.decompress(attempt)
        except Exception:
            pass
    try:
        return zlib.decompressobj().decompress(raw)
    except Exception:
        return b""


def _expand(objs):
    """对象流里的对象也搬出来（Word 导出的 PDF 大量用对象流）"""
    extra = {}
    for num, o in list(objs.items()):
        d = o.get("dict") or b""
        if b"/ObjStm" not in d:
            continue
        body = _decode(o)
        if not body:
            continue
        nm = re.search(rb"/N\s+(\d+)", d)
        fm = re.search(rb"/First\s+(\d+)", d)
        if not (nm and fm):
            continue
        n, first = int(nm.group(1)), int(fm.group(1))
        nums = body[:first].split()
        pairs = []
        for i in range(0, min(len(nums), n * 2) - 1, 2):
            try:
                pairs.append((int(nums[i]), int(nums[i + 1])))
            except Exception:
                break
        for idx, (onum, off) in enumerate(pairs):
            start = first + off
            end = first + pairs[idx + 1][1] if idx + 1 < len(pairs) else len(body)
            extra[onum] = {"dict": body[start:end], "stream": b""}
    objs.update(extra)
    return objs


# ------------------------------------------------------------------ 认字体
def _name(raw):
    """PDF 名字里的 #xx 转义还原成真字符"""
    txt = raw.decode("latin-1", "replace")
    txt = re.sub(r"#([0-9A-Fa-f]{2})", lambda m: chr(int(m.group(1), 16)), txt)
    return txt


def _subtype(d):
    m = re.search(rb"/Subtype\s*/([A-Za-z0-9]+)", d)
    return _name(m.group(1)) if m else "?"


def _descriptor(objs, d):
    dm = re.search(rb"/FontDescriptor\s+(\d+)\s+\d+\s+R", d)
    if dm:
        hit = objs.get(int(dm.group(1)))
        if hit:
            return hit
    cm = re.search(rb"/DescendantFonts\s*\[\s*(\d+)\s+\d+\s+R", d)
    if cm:
        cid = objs.get(int(cm.group(1)))
        if cid:
            dm2 = re.search(rb"/FontDescriptor\s+(\d+)\s+\d+\s+R", cid["dict"])
            if dm2:
                hit = objs.get(int(dm2.group(1)))
                if hit:
                    return hit
        # 有的生成器把字体文件直接挂在 CIDFont 上
        if b"/FontFile" in cid["dict"]:
            return cid
    return None


def _fonts(objs):
    out, seen = [], {}
    for num in sorted(objs):
        d = objs[num]["dict"]
        if b"/BaseFont" not in d:
            continue
        bm = re.search(rb"/BaseFont\s*/([^\s/\[\]<>()]+)", d)
        base = _name(bm.group(1)) if bm else "?"
        sub = _subtype(d)
        desc = _descriptor(objs, d)
        embedded, key, size = False, "", 0
        if desc is not None:
            dd = desc["dict"]
            for k in (b"/FontFile3", b"/FontFile2", b"/FontFile"):
                fm = re.search(re.escape(k) + rb"\s+(\d+)\s+\d+\s+R", dd)
                if fm:
                    ref = objs.get(int(fm.group(1)))
                    if ref is not None and len(ref["stream"]) > 0:
                        embedded, key, size = True, k.decode(), len(ref["stream"])
                        break
        subset = bool(re.match(r"^[A-Z]{6}\+", base))
        name = base.split("+", 1)[1] if subset else base
        if name in seen:
            hit = seen[name]
            hit["embedded"] = hit["embedded"] or embedded
            hit["subset"] = hit["subset"] or subset
            if not hit["key"] and key:
                hit["key"] = key
            hit["bytes"] = max(hit["bytes"], size)
            continue
        item = {"obj": num, "base": base, "name": name, "type": sub,
                "embedded": embedded, "subset": subset, "key": key, "bytes": size}
        seen[name] = item
        out.append(item)
    return out


# ------------------------------------------------------------------ 对外
# PDF 规范里「标准 14 款」基础西文字体：阅读器必须自带替代，
# 不嵌也不会花字，所以单列一档，别跟真正会显形的缺字混在一起。
_BASE14 = re.compile(r"^(Times|Helvetica|Arial|Courier|Symbol|ZapfDingbats)", re.I)


def _grade(f):
    """一款字体的归类：cjk / latin_base / latin / type3"""
    if f["type"] == "Type3":
        return "type3"
    name = f["name"]
    if _BASE14.match(name.replace(" ", "")):
        return "latin_base"
    # 中文（含日韩）字体名字里基本都有这几个词，或者就是 SimSun 这类
    if re.search(r"(Sim|Sun|Song|Fang|Kai|Hei|Yao|MS\s|Ming|Gothic|Batang|Dotum|"
                 r"Noto|Source|Microsoft|DengXian|仿|宋|楷|黑|等线)", name, re.I):
        return "cjk"
    if re.search(r"[\u4e00-\u9fa5]", name):
        return "cjk"
    return "latin"


def scan(pdf_path):
    """返回 {"path","fonts","missing","cjk_missing","latin_missing","ok","count"}"""
    if not pdf_path or not os.path.exists(pdf_path):
        raise PdfError("NOFILE", "没找到这个 PDF：%s" % pdf_path)
    try:
        with open(pdf_path, "rb") as f:
            data = f.read()
    except Exception as exc:
        raise PdfError("READ", "读不了这个 PDF：%s" % exc)
    if len(data) < 1024:
        raise PdfError("EMPTY", "这个 PDF 只有 %d 字节，是空文件或下载没完成。" % len(data))
    if not data.startswith(b"%PDF") and data.find(b"%PDF", 0, 4096) < 0:
        raise PdfError("NOT_PDF", "这不是 PDF（文件头没有 %PDF）。")
    objs = _expand(_objects(data))
    fonts = _fonts(objs)
    for f in fonts:
        f["grade"] = _grade(f)
    # Type3 是页内画出来的字形，本来就不带字体文件，别当缺字
    judging = [f for f in fonts if f["grade"] != "type3"]
    missing = [f for f in judging if not f["embedded"]]
    cjk_missing = [f for f in missing if f["grade"] == "cjk"]
    latin_missing = [f for f in missing if f["grade"] != "cjk"]
    return {"path": os.path.abspath(pdf_path), "fonts": fonts,
            "missing": missing, "cjk_missing": cjk_missing,
            "latin_missing": latin_missing,
            # 结论按「中文字体是不是全都嵌了」判：西文基础字体阅读器自带，不算硬伤
            "ok": not cjk_missing, "all_embedded": not missing,
            "count": len(judging)}


def summary(res):
    """一句话结论，界面和日志直接用"""
    n = res["count"]
    if n == 0:
        return "字体检查：这份 PDF 里没找到字体（可能整份是图片扫描件）"
    sub = sum(1 for f in res["fonts"] if f["subset"])
    if not res["missing"]:
        return "字体检查：共 %d 款，全部嵌入%s" % (
            n, "（其中 %d 款为子集）" % sub if sub else "（未做子集）")
    if res["ok"]:
        names = "、".join(f["name"] for f in res["latin_missing"][:4])
        return ("字体检查：中文 %d 款全部嵌入%s；西文 %d 款（%s）未嵌入，"
                "属阅读器自带的标准字体，不显形" % (
                    n - len(res["latin_missing"]), "（子集 %d 款）" % sub if sub else "",
                    len(res["latin_missing"]), names))
    names = "、".join(f["name"] for f in res["cjk_missing"][:4])
    more = "" if len(res["cjk_missing"]) <= 4 else " 等 %d 款" % len(res["cjk_missing"])
    return "字体检查：共 %d 款，**中文 %d 款没嵌入**：%s%s — 换机器导出或补装字体后重导" % (
        n, len(res["cjk_missing"]), names, more)


def text_report(pdf_path):
    """给命令行/日志看的多行报告"""
    res = scan(pdf_path)
    lines = ["文件：%s" % os.path.basename(res["path"]),
             "字体：%d 款" % res["count"]]
    for f in res["fonts"]:
        if f["grade"] == "type3":
            state = "Type3（页内字形，不判嵌入）"
        elif not f["embedded"]:
            state = "✗ 没嵌入%s" % ("（标准西文，阅读器自带）"
                                    if f["grade"] == "latin_base" else "")
        elif f["subset"]:
            state = "✓ 已嵌入（子集，%s，%.0fKB）" % (f["key"] or "?", f["bytes"] / 1024.0)
        else:
            state = "✓ 已嵌入（整份，%s，%.0fKB）" % (f["key"] or "?", f["bytes"] / 1024.0)
        lines.append("  · %-28s %-8s %s" % (f["name"], f["type"], state))
    lines.append(summary(res))
    return "\n".join(lines)
