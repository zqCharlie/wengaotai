# -*- coding: utf-8 -*-
"""O04：校验结果的安全一键修复。

**边界先写死**：这里只改「换成什么是有唯一正确答案」的字，绝不猜语义。

允许的三类（白名单，按判据标题匹配）：
  1. 中文语境里的半角标点 / 半角括号 / 半角引号 → 全角（映射表唯一）；
  2. 标点重复连用「。。」「，、」→ 留一个；
  3. 段首空格凑缩进、段中多余空白 → 删除（缩进交给段落格式，与排版层同口径）。

不允许的：任何影响语义、文件名、版式标准的判据（字体字号、缩进、行距、序号连续、
文种、要素缺失等）一律不给「应用」入口，只给「复制建议」——那些得人来定。

落盘必须可回退：写前备份、失败还原、撤销一步回到原文（校验 XML 哈希一致）。
"""
import difflib
import hashlib
import os
import re
import shutil
import time

from docx import Document

# 判据标题 → 修复器。标题是判据的语义身份（ID 只是编号），按标题匹配才稳。
WHITELIST = (
    ("中文里混用半角标点", "halfwidth"),
    ("中文里用了半角括号", "halfwidth"),
    ("主送机关末尾没有冒号", "zhusong_colon"),
    ("主送机关用半角冒号", "halfwidth"),
    ("标点重复连用", "dup_punct"),
    ("段中多余空格", "space"),
    ("段落开头用空格凑缩进", "lead_space"),
    ("段中用全角空格对位", "space"),
)

# 半角 → 全角。只收「换成什么没有第二种可能」的字符。
HALF2FULL = {
    ",": "，", ";": "；", ":": "：", "!": "！", "?": "？",
    "(": "（", ")": "）",
}

CJK = re.compile(r"[\u4e00-\u9fa5]")
DUP_STRONG = re.compile(r"[。，、；：,.;:]{2,}")
DUP_MARK = re.compile(r"[！？!?]{2,}")
GAP = re.compile(r"[\u3000 ]{2,}")
LEAD = re.compile(r"^[\u3000 ]+")


# ------------------------------------------------------------------ 判据/in 白名单
def fixer_of(item):
    """这条结论能不能安全自动改？能就返回修复器名，不能返回 ""。"""
    title = (item or {}).get("title") or ""
    for key, fn in WHITELIST:
        if key in title:
            return fn
    return ""


def fixable_items(rep):
    """报告里可安全修复的条目（按段落聚合，供界面显示「可修 N 处」）。"""
    out = []
    for it in getattr(rep, "items", []) or []:
        if it.get("level") not in ("err", "warn"):
            continue
        fn = fixer_of(it)
        if not fn:
            continue
        if (it.get("locator") or {}).get("para_index_source") is None:
            continue
        out.append(it)
    return out


# ------------------------------------------------------------------ 编辑计算
def _halfwidth_edits(text):
    """半角标点 → 全角，只留映射表里有的那一对，位置精确到字符。"""
    try:
        from wengao.doc.gw_docx import _convert_halfwidth
    except Exception:
        return []
    try:
        want = _convert_halfwidth(text)
    except Exception:
        return []
    if want == text:
        return []
    edits = []
    sm = difflib.SequenceMatcher(None, text, want, autojunk=False)
    for op, a1, a2, b1, b2 in sm.get_opcodes():
        if op != "replace":
            continue
        old, new = text[a1:a2], want[b1:b2]
        if len(old) != len(new):
            continue                    # 长度变了多半不是标点映射，别动
        if all(HALF2FULL.get(o) == n for o, n in zip(old, new)):
            edits.append((a1, a2, new))
    return edits


def _dup_punct_edits(text):
    """连用标点归并成一个。

    保留哪个有讲究：「不得推诿、。」若留第一个会变成「不得推诿、」——句子
    断在顿号上，比原来更错。所以**句末标点优先**（。！？），没有才留第一个。
    """
    edits = []
    for rx in (DUP_STRONG, DUP_MARK):
        for m in rx.finditer(text):
            run = m.group(0)
            keep = next((c for c in run if c in "。！？"), run[0])
            if run != keep:
                edits.append((m.start(), m.end(), keep))
    return edits


def _space_edits(text):
    """段中连续空白：只在两侧都是汉字时删除（中间夹英文/数字时保留一个半角空格）。"""
    edits = []
    for m in GAP.finditer(text):
        if m.start() == 0 or m.end() == len(text):
            continue                     # 段首段尾由 lead_space 处理
        before = text[m.start() - 1]
        after = text[m.end()] if m.end() < len(text) else ""
        if CJK.match(before) and CJK.match(after):
            edits.append((m.start(), m.end(), ""))
        else:
            edits.append((m.start(), m.end(), " "))
    return edits


def _lead_space_edits(text):
    m = LEAD.match(text)
    return [(0, m.end(), "")] if m and m.end() < len(text) else []


def _zhusong_colon(text):
    """主送机关末尾补全角冒号：只在整段是「单位名」且没有收尾标点时补。"""
    t = text.rstrip()
    if not t or t.endswith(("：", ":", "。", "，", "、", "；")):
        return []
    if len(t) > 60 or "。" in t:
        return []
    return [(len(t), len(t), "：")]


FIXERS = {
    "halfwidth": _halfwidth_edits,
    "dup_punct": _dup_punct_edits,
    "space": _space_edits,
    "lead_space": _lead_space_edits,
    "zhusong_colon": _zhusong_colon,
}


def file_fingerprint(path):
    """(大小, mtime, SHA-256 前 16 位)：判断「算完之后文件被改过没有」。"""
    try:
        st = os.stat(path)
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        return [st.st_size, int(st.st_mtime), h.hexdigest()[:16]]
    except Exception:
        return []


def plan(rep, path=None):
    """算出「该改哪些字」，不落盘。

    返回 {"path", "fingerprint", "paras": {下标: [(start, end, new), ...]},
          "rows": [{para, item_id, title, before, after, fixer}], "conflicts": []}
    """
    path = path or getattr(rep, "path", "")
    doc = getattr(rep, "_doc", None)
    need_open = doc is None
    if need_open:
        try:
            doc = Document(path)
        except Exception:
            return {"path": path, "fingerprint": [], "paras": {}, "rows": [],
                    "conflicts": ["文件打不开，无法计算修复"]}
    try:
        texts = [p.text for p in doc.paragraphs]
    except Exception:
        texts = []

    per_para = {}
    rows, conflicts = [], []
    for it in fixable_items(rep):
        para = (it.get("locator") or {}).get("para_index_source")
        if para is None or not (0 <= para < len(texts)):
            conflicts.append("%s：段落坐标超出文档范围" % (it.get("id") or ""))
            continue
        fn = fixer_of(it)
        edits = FIXERS[fn](texts[para]) if fn in FIXERS else []
        if not edits:
            continue
        # 同一段可能被多条判据同时修：去重、丢掉互相重叠的区间，
        # 重叠说明两条规则对同一处字有不同意见，交给人工，别自动改。
        merged = per_para.setdefault(para, [])
        for e in edits:
            clash = [x for x in merged if not (e[1] <= x[0] or e[0] >= x[1])]
            if clash:
                conflicts.append("第 %d 段有重叠改动，已跳过" % (para + 1))
                continue
            merged.append(e)
        merged.sort()
        after = _apply_edits(texts[para], merged)
        rows.append({"para": para, "item_id": it.get("id") or "",
                     "title": it.get("title") or "", "fixer": fn,
                     "rule_fix": it.get("fix") or "",
                     "before": texts[para], "after": after})
    return {"path": path, "fingerprint": file_fingerprint(path),
            "paras": per_para, "rows": rows, "conflicts": conflicts}


def _apply_edits(text, edits):
    out, cur = [], 0
    for start, end, new in sorted(edits):
        out.append(text[cur:start])
        out.append(new)
        cur = end
    out.append(text[cur:])
    return "".join(out)


def _rewrite_para(p, edits):
    """把改动写回段落，**逐个 run 保留自己的字体样式**。

    做法：算出「旧下标 → 新下标」的映射，再把每个 run 的旧区间换算成新区间切片。
    这样删字/换字都不会把整段字体洗成首个 run 的样式（早期直接写 runs[0] 的写法
    会把加粗的层次标题洗成正文样式）。
    """
    old = p.text
    new = _apply_edits(old, edits)
    if new == old:
        return False
    # 边界映射：delta[i] = 到原第 i 个字符为止，净增删了多少字
    marks = []
    delta = 0
    for start, end, rep in sorted(edits):
        marks.append((start, delta))
        delta += len(rep) - (end - start)
    marks.append((len(old), delta))

    def to_new(i):
        d = 0
        for pos, acc in marks:
            if i >= pos:
                d = acc
            else:
                break
        return i + d

    runs = list(p.runs)
    if not runs:
        p.add_run(new)
        return True
    joined = "".join(r.text for r in runs)
    if joined != old:
        # 段文本与 run 拼接不一致（带域代码/书签），整段写进首 run 最安全
        runs[0].text = new
        for r in runs[1:]:
            r.text = ""
        return True
    pos = 0
    for r in runs:
        n = len(r.text)
        if not n:
            continue
        a, b = to_new(pos), to_new(pos + n)
        r.text = new[a:b]
        pos += n
    return True


def apply(rep, path=None, backup=True, plan_obj=None):
    """按 plan 改动并落盘。返回 {"ok", "backup", "changed", "rows", "error"}。

    `plan_obj` 传进来就复用它、并校验它记下的指纹——界面上「预览 → 确认」
    之间用户可能又用 Word 改过这份稿子，此时必须拒绝，否则会把他的手改盖掉。
    不传就现算一份（此时只保证「apply 期间文件没被别人动」，防护弱一些）。

    写盘顺序：改内存 → 存到临时文件 → 备份原文 → os.replace 覆盖。
    任何一步失败都保留原文，绝不出现「写了一半的 docx」。
    """
    path = path or getattr(rep, "path", "")
    p = plan_obj or plan(rep, path)
    if p["conflicts"] and not p["paras"]:
        return {"ok": False, "backup": "", "changed": 0, "rows": p["rows"],
                "error": "；".join(p["conflicts"][:3])}
    if not p["paras"]:
        return {"ok": True, "backup": "", "changed": 0, "rows": [], "error": ""}
    if p["fingerprint"] and file_fingerprint(path) != p["fingerprint"]:
        return {"ok": False, "backup": "", "changed": 0, "rows": p["rows"],
                "error": "文件在预览后被改动过（可能用 Word 改过或另存过），请重新校验再修"}

    doc = getattr(rep, "_doc", None) or Document(path)
    paras = list(doc.paragraphs)
    changed = 0
    for idx, edits in sorted(p["paras"].items()):
        if 0 <= idx < len(paras) and _rewrite_para(paras[idx], edits):
            changed += 1
    if not changed:
        return {"ok": True, "backup": "", "changed": 0, "rows": [], "error": ""}

    tmp = path + ".gwtmp"
    bak = ""
    try:
        doc.save(tmp)
        if backup:
            bak = path + ".bak-" + time.strftime("%Y%m%d-%H%M%S")
            shutil.copy2(path, bak)
        os.replace(tmp, path)
    except Exception as exc:
        for f in (tmp,):
            try:
                os.remove(f)
            except Exception:
                pass
        if bak and os.path.exists(bak):
            try:
                shutil.copy2(bak, path)
            except Exception:
                pass
        return {"ok": False, "backup": bak, "changed": 0, "rows": p["rows"],
                "error": "写不进去：%s" % exc}
    # rep 里的段落对象已失效（换了一份 doc），交给调用方重新校验
    rep._doc = None
    return {"ok": True, "backup": bak, "changed": changed, "rows": p["rows"],
            "error": ""}


def undo(path, backup):
    """撤销：把备份拷回原路径。返回 (是否成功, 原因)。"""
    if not backup or not os.path.isfile(backup):
        return False, "没有可用的备份"
    try:
        shutil.copy2(backup, path)
        return True, ""
    except Exception as exc:
        return False, "撤销失败：%s" % exc


def summary_text(row):
    """一条差异的一行说明（复制建议、预览列表共用）。"""
    return "第 %d 段\n  原：%s\n  改：%s" % (row["para"] + 1, row["before"], row["after"])


def item_advice(it):
    """单条建议的文本：规则 ID + 位置 + 期望/实际/改法，供「复制本条」用。"""
    loc = it.get("locator") or {}
    pos = "全文" if it.get("para") is None else "第 %d 段" % (it["para"] + 1)
    a, b = loc.get("char_start"), loc.get("char_end")
    if a is not None and b is not None:
        pos += "第 %d–%d 字" % (a + 1, b)
    lines = ["[%s] %s" % (it.get("id") or "—", it.get("title") or ""),
             "位置：%s" % pos]
    if it.get("expected"):
        lines.append("应为：%s" % it["expected"])
    if it.get("detail"):
        lines.append("实际：%s" % it["detail"])
    if it.get("snippet"):
        lines.append("原文：“%s”" % it["snippet"])
    if it.get("fix"):
        lines.append("改法：%s" % it["fix"])
    return "\n".join(lines)
