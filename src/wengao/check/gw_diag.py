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


def _perf_metrics(job_id=""):
    """O19：只读指标段。**不含任何文稿正文**，只有计数、字节数、耗时。

    以前用户说「卡」，开发只能猜是字体扫描、COM、缓存还是大文档分页。
    这里把「缓存多大、临时目录多少个、最近一次操作多慢」摊开，
    一条都不涉及内容——诊断包可以放心让用户发回来。
    """
    m = {"生成时间": datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
         "job_id": job_id or ""}
    try:
        from wengao.infra import gw_paths as _P
        total, files, dirs = _P.temp_usage()
        m["临时目录"] = {"字节": total, "文件数": files, "目录数": dirs}
        byte, cnt = _P.cache_usage()
        m["缓存"] = {"字节": byte, "文件数": cnt}
    except Exception as exc:
        m["临时目录"] = "读不出：%s" % exc
    try:
        from wengao.doc import gw_conv as _CV
        m["转换缓存"] = _CV.stats()
    except Exception as exc:
        m["转换缓存"] = "读不出：%s" % exc
    try:
        from wengao.doc import gw_measure as _M
        m["量宽缓存"] = {"条目": len(getattr(_M, "_cache", {}) or {}),
                        "上限": getattr(_M, "CACHE_MAX", None)}
    except Exception as exc:
        m["量宽缓存"] = "读不出：%s" % exc
    try:
        from wengao.doc import gw_paint as _PT
        m["字体对象缓存"] = {"条目": len(getattr(_PT, "_font_cache", {}) or {}),
                           "上限": getattr(_PT, "FONT_CACHE_MAX", None)}
    except Exception as exc:
        m["字体对象缓存"] = "读不出：%s" % exc
    try:
        from wengao.infra import gw_perf as _PF
        m["最近操作"] = _PF.recent(limit=12)
        m["慢操作条数"] = _PF.slow_count()
    except Exception as exc:
        m["最近操作"] = "读不出：%s" % exc
    return m


def build(out_zip=None, docs=(), log_text="", rule_path=None, journal_path=None,
          cfg=None, job_id=None, metrics=True):
    """打包，返回 zip 路径。docs 里给 docx 绝对路径（可选）

    `journal_path` 是旧参数（单文件批次清单），保留兼容；新代码传 `job_id`，
    会把 `jobs/<id>/` 下的 manifest 与事件流一起带上（O19）。
    """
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
    # 作业索引：只带清单与事件（都是元数据），不带源稿与成品正文
    jobs_copy = 0
    try:
        from wengao.infra import gw_paths as _P
        jobs_root = _P.jobs_dir()
        targets = []
        if job_id:
            targets = [os.path.join(jobs_root, job_id)]
        elif os.path.isdir(jobs_root):
            names = [n for n in os.listdir(jobs_root) if not n.startswith(".")]
            names.sort(key=lambda n: os.path.getmtime(os.path.join(jobs_root, n))
                       if os.path.exists(os.path.join(jobs_root, n)) else 0, reverse=True)
            targets = [os.path.join(jobs_root, n) for n in names[:5]]
        for src in targets:
            if not os.path.exists(src):
                continue
            name = os.path.basename(src)
            if os.path.isdir(src):
                dst_dir = os.path.join(tmp, "作业", name)
                os.makedirs(dst_dir, exist_ok=True)
                for fn in os.listdir(src):
                    if fn.endswith((".json", ".jsonl")):
                        shutil.copy2(os.path.join(src, fn), os.path.join(dst_dir, fn))
                        jobs_copy += 1
            elif name.endswith((".json", ".jsonl")):
                os.makedirs(os.path.join(tmp, "作业"), exist_ok=True)
                shutil.copy2(src, os.path.join(tmp, "作业", name))
                jobs_copy += 1
    except Exception:
        pass
    if log_text:
        with open(os.path.join(tmp, "最近日志.txt"), "w", encoding="utf-8") as f:
            f.write(log_text[-200000:])
    if metrics:
        try:
            with open(os.path.join(tmp, "性能指标.json"), "w", encoding="utf-8") as f:
                json.dump(_perf_metrics(job_id or ""), f, ensure_ascii=False, indent=1)
        except Exception as exc:
            with open(os.path.join(tmp, "性能指标.json"), "w", encoding="utf-8") as f:
                f.write(json.dumps({"错误": str(exc)}, ensure_ascii=False))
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
            full = os.path.join(tmp, name)
            if os.path.isdir(full):
                for fn in sorted(os.listdir(full)):
                    z.write(os.path.join(full, fn), "%s/%s" % (name, fn))
            else:
                z.write(full, name)
    shutil.rmtree(tmp, ignore_errors=True)
    _ = jobs_copy
    return out_zip


if __name__ == "__main__":
    docs = [a for a in sys.argv[1:] if a.lower().endswith(".docx")]
    cfg = None
    if E is not None:
        cfg = dict(E.PRESETS.get("gb9704", {}))
    print(build(docs=docs, cfg=cfg))
