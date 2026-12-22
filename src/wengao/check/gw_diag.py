# -*- coding: utf-8 -*-
"""诊断包：用户说"排错了"，让他点一下，把能复现的东西全打包。

包里有：环境（版本/系统/Python/Tk/可用字体）、规则快照（含 schema）、批次清单、
最近日志、指定 docx 的属性摘要（段/字体/缩进/版记/图片）、可选同名 PDF 的页数。
一律只读，不改用户文件。
"""

import datetime
import json
import os
import platform
import shutil
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

try:
    from wengao.doc import gw_engine as E
except Exception:
    E = None


def _env_text():
    rows = ["时间：%s" % datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "平台：%s" % platform.platform(),
            "Python：%s" % sys.version.split()[0]]
    try:
        import tkinter
        rows.append("Tk：%s" % tkinter.TkVersion)
    except Exception as exc:
        rows.append("Tk：不可用（%s）" % exc)
    if E is not None:
        try:
            fonts = sorted(E.installed_fonts())
            rows.append("可用字体 %d 个：%s" % (len(fonts), "、".join(fonts[:60])))
        except Exception as exc:
            rows.append("字体枚举失败：%s" % exc)
        for k in ("VERSION", "APP_NAME"):
            if hasattr(E, k):
                rows.append("%s：%s" % (k, getattr(E, k)))
    return "\n".join(rows)


def _docx_digest(path):
    """不引第三方依赖，只读 XML 摘要：段数、字体字号分布、缩进、版记 frame、图片数"""
    from docx import Document
    from docx.oxml.ns import qn
    doc = Document(path)
    paras = list(doc.paragraphs)
    sizes, fonts = {}, {}
    for p in paras:
        for r in p.runs:
            if r.font.size:
                k = round(r.font.size.pt, 1)
                sizes[k] = sizes.get(k, 0) + 1
            nm = (r.font.name or "").strip()
            if nm:
                fonts[nm] = fonts.get(nm, 0) + 1
    frames = sum(1 for p in paras
                 if p._p.pPr is not None and p._p.pPr.find(qn("w:framePr")) is not None)
    drawings = len(list(doc.element.body.iter(qn("w:drawing"))))
    sec = doc.sections[0]
    return {
        "文件": os.path.basename(path),
        "段数": len(paras),
        "非空段": sum(1 for p in paras if p.text.strip()),
        "字号分布": dict(sorted(sizes.items(), key=lambda x: -x[1])[:8]),
        "字体分布": dict(sorted(fonts.items(), key=lambda x: -x[1])[:8]),
        "页面_mm": [round(sec.page_width.mm, 1) if sec.page_width else None,
                 round(sec.page_height.mm, 1) if sec.page_height else None],
        "页边距_mm": [round(sec.top_margin.mm, 1) if sec.top_margin else None,
                  round(sec.left_margin.mm, 1) if sec.left_margin else None],
        "版记frame段数": frames,
        "浮动或内嵌图": drawings,
        "首段": paras[0].text.strip()[:40] if paras else "",
    }


def build(out_zip=None, docs=(), log_text="", rule_path=None, journal_path=None, cfg=None):
    """打包，返回 zip 路径。docs 里给 docx 绝对路径（可选）"""
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    tmp = os.path.join(os.path.dirname(os.path.abspath(out_zip or "x")), ".diag-%s" % stamp)
    os.makedirs(tmp, exist_ok=True)
    with open(os.path.join(tmp, "环境.txt"), "w", encoding="utf-8") as f:
        f.write(_env_text())
    if cfg is not None:
        with open(os.path.join(tmp, "规则快照.json"), "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=1)
    if rule_path and os.path.exists(rule_path):
        shutil.copy2(rule_path, os.path.join(tmp, "出厂规则.原文件.json"))
    if journal_path and os.path.exists(journal_path):
        shutil.copy2(journal_path, os.path.join(tmp, os.path.basename(journal_path)))
    if log_text:
        with open(os.path.join(tmp, "最近日志.txt"), "w", encoding="utf-8") as f:
            f.write(log_text[-200000:])
    digests = []
    for p in docs:
        try:
            digests.append(_docx_digest(p))
        except Exception as exc:
            digests.append({"文件": os.path.basename(p), "读不出": str(exc)[:120]})
    if digests:
        with open(os.path.join(tmp, "文档摘要.json"), "w", encoding="utf-8") as f:
            json.dump(digests, f, ensure_ascii=False, indent=1)
    out_zip = out_zip or os.path.join(os.getcwd(), "文稿台诊断包-%s.zip" % stamp)
    with zipfile.ZipFile(out_zip, "w", zipfile.ZIP_DEFLATED) as z:
        for name in sorted(os.listdir(tmp)):
            z.write(os.path.join(tmp, name), name)
    shutil.rmtree(tmp, ignore_errors=True)
    return out_zip


if __name__ == "__main__":
    docs = [a for a in sys.argv[1:] if a.lower().endswith(".docx")]
    cfg = None
    if E is not None:
        cfg = dict(E.PRESETS.get("gb9704", {}))
    print(build(docs=docs, cfg=cfg))
