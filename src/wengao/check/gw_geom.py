# -*- coding: utf-8 -*-
"""几何校验：把 PDF 渲染出来，量纸面尺寸、版心边界、行距、页码位置。

结构校验（gw_check）读的是 docx 里的「写进去的值」——边距是 28mm 就写 28mm。
但如果字体替换、图片、表格把内容顶出版心，或者用户拿别的模板另存过 PDF，
只看 docx 是看不出来的。这条路径量的是「眼睛看到的」。

判据全部来自规则文件（校验.纸张容差_mm / 页边距容差_mm / 行距容差_mm），
本模块不留格式数字，只有「怎么把像素换算成毫米」这类换算常量。

依赖：pypdfium2（渲染）+ Pillow（找墨迹）。两者缺一就返回 SKIP，不报错。
"""

import os

from wengao.infra import gw_config as CFG


class GeomError(Exception):
    def __init__(self, code, message):
        Exception.__init__(self, message)
        self.code = code
        self.message = message


def available():
    try:
        import pypdfium2  # noqa: F401
        from PIL import Image  # noqa: F401
        return True
    except Exception:
        return False


def _tol(cfg, key, default):
    """容差优先取调用方 cfg，再取出厂规则；都没有就用默认"""
    got = (cfg or {}).get("_check") or {}
    try:
        return float(got[key])
    except (KeyError, TypeError, ValueError):
        pass
    try:
        return float((CFG.CHECK or {})[key])
    except (KeyError, TypeError, ValueError):
        return float(default)


def _bands(profile, min_v=3):
    """把「每行有没有墨」的剖面切成一段段连续有墨的行带，返回 (起, 止) 像素"""
    out, start = [], None
    for i, v in enumerate(profile):
        if v >= min_v and start is None:
            start = i
        elif v < min_v and start is not None:
            out.append((start, i))
            start = None
    if start is not None:
        out.append((start, len(profile)))
    return out


def measure(pdf_path, cfg, pages=None, scale=3.0):
    """量一份 PDF：返回逐页数据 + 汇总。

    scale=3.0 即 216 dpi；毫米换算 = 像素 / (72 × scale) × 25.4。
    """
    if not os.path.exists(pdf_path):
        raise GeomError("NOFILE", "找不到 PDF：%s" % os.path.basename(pdf_path))
    try:
        import pypdfium2 as pdfium
        from PIL import Image
    except Exception:
        raise GeomError("NO_ENGINE", "缺少渲染组件（pypdfium2 / Pillow），装好后再试。")

    cfg = cfg or {}
    m = cfg.get("margins_mm") or {}
    left, right = float(m.get("left", 0)), float(m.get("right", 0))
    top, bottom = float(m.get("top", 0)), float(m.get("bottom", 0))
    paper_w = float(cfg.get("paper_w_mm", 210))
    paper_h = float(cfg.get("paper_h_mm", 297))
    body_pt = float(cfg.get("size_body", 16))
    if cfg.get("line_mode") == "fixed":
        pitch_pt = float(cfg.get("line_value", body_pt * 1.5))
    else:
        pitch_pt = float(cfg.get("line_value", 1.5)) * body_pt
    want_pitch = pitch_pt * 25.4 / 72.0

    doc = pdfium.PdfDocument(pdf_path)
    try:
        total = len(doc)
        if not total:
            raise GeomError("EMPTY", "PDF 没有页面。")
        take = max(1, min(int(pages or 1), total)) if pages else total
        rows = []
        for i in range(take):
            page = doc[i]
            w_pt, h_pt = page.get_size()
            if not w_pt or not h_pt:
                continue
            bmp = page.render(scale=scale)
            try:
                img = bmp.to_pil().convert("L")
            finally:
                try:
                    bmp.close()
                except Exception:
                    pass
            w_px, h_px = img.size
            mm_px = 25.4 / (72.0 * scale)

            mask = img.point(lambda v: 255 if v < 200 else 0)
            row_prof = list(mask.resize((1, h_px), Image.BOX).getdata())

            bands = _bands(row_prof)
            # 每带单独取外框：判「哪一带是页码」靠的是宽度与间距，
            # 不能拿「设定下边距」去切——下边距量错了，切法就跟着错。
            boxes = []
            for a, b in bands:
                bb = mask.crop((0, max(0, a - 1), w_px, min(h_px, b + 1))).getbbox()
                if bb:
                    boxes.append((a, b, bb[0], bb[2]))

            pitch_px = want_pitch / mm_px
            foot_at = set()
            for k in range(len(boxes) - 1, 0, -1):
                a, b, bx0, bx1 = boxes[k]
                gap = a - boxes[k - 1][1]
                narrow = (bx1 - bx0) * mm_px < 40.0
                low = a > h_px * 0.85
                if narrow and low and gap >= 0.9 * pitch_px:
                    foot_at = set(range(k, len(boxes)))   # 它和它下面的都算页脚
                    break
            body = [boxes[k] for k in range(len(boxes)) if k not in foot_at]
            foot = [boxes[k] for k in foot_at]

            row = {"index": i + 1, "page_mm": (round(w_pt * 25.4 / 72.0, 2),
                                              round(h_pt * 25.4 / 72.0, 2)),
                   "body_bands": len(body), "footer_bands": len(foot)}
            if body:
                bx0 = min(x[2] for x in body)
                bx1 = max(x[3] for x in body)
                row["left_mm"] = round(bx0 * mm_px, 2)
                row["right_mm"] = round(w_px * mm_px - bx1 * mm_px, 2)
                row["top_mm"] = round(body[0][0] * mm_px, 2)
                row["bottom_mm"] = round(h_px * mm_px - body[-1][1] * mm_px, 2)
                row["ink_w_mm"] = round((bx1 - bx0) * mm_px, 2)
            if len(body) >= 3:
                centers = [(x[0] + x[1]) / 2.0 for x in body]
                gaps = sorted((centers[k + 1] - centers[k]) * mm_px
                              for k in range(len(centers) - 1))
                row["pitch_mm"] = round(gaps[len(gaps) // 2], 2)
            rows.append(row)
        return {"pages": total, "sampled": rows,
                "paper_mm": rows[0]["page_mm"] if rows else (paper_w, paper_h),
                "want": {"left": left, "right": right, "top": top, "bottom": bottom,
                         "paper_w": paper_w, "paper_h": paper_h, "pitch": want_pitch}}
    finally:
        try:
            doc.close()
        except Exception:
            pass


def check_pdf(pdf_path, cfg, pages=None, prefix=""):
    """按规则核对一份 PDF，返回条目列表（与 gw_check 的 level 同名）"""
    OK, WARN, ERR, SKIP = "ok", "warn", "err", "skip"
    out = []
    try:
        got = measure(pdf_path, cfg, pages=pages)
    except GeomError as exc:
        out.append({"level": SKIP, "group": "几何", "title": "几何核对没做成",
                    "detail": exc.message, "fix": "检查 PDF 是否完整，或重装渲染组件"})
        return out
    except Exception as exc:                       # 渲染崩了也不该拖垮整份报告
        out.append({"level": SKIP, "group": "几何", "title": "几何核对出错",
                    "detail": str(exc), "fix": ""})
        return out

    want = got["want"]
    paper_tol = _tol(cfg, "纸张容差_mm", 1.0)
    edge_tol = _tol(cfg, "页边距容差_mm", 0.6)
    pitch_tol = _tol(cfg, "行距容差_mm", 0.8)
    hard_tol = _tol(cfg, "越界容差_mm", 3.0)
    body_pt = float((cfg or {}).get("size_body", 16))
    two_chars = 2 * body_pt * 25.4 / 72.0
    # Word 默认「允许标点溢出边界」：句号逗号会压出版心半个字，这是正常的
    punct = body_pt * 25.4 / 72.0 * 0.5

    w, h = got["paper_mm"]
    if abs(w - want["paper_w"]) <= paper_tol and abs(h - want["paper_h"]) <= paper_tol:
        out.append({"level": OK, "group": "几何",
                    "title": "纸面 %.1f × %.1f mm" % (w, h), "detail": "",
                    "fix": ""})
    else:
        out.append({"level": ERR, "group": "几何", "title": "纸面尺寸不对",
                    "detail": "实测 %.1f × %.1f mm，应为 %.0f × %.0f mm"
                              % (w, h, want["paper_w"], want["paper_h"]),
                    "fix": "检查打印机/页边距设置，或换用标准模板"})

    first = got["sampled"][0] if got["sampled"] else {}
    lefts = [r["left_mm"] for r in got["sampled"]
             if r.get("ink_w_mm", 0) > (want["paper_w"] - want["left"] - want["right"]) * 0.6]
    if lefts:
        lo, hi = min(lefts), max(lefts)
        if lo < want["left"] - hard_tol:
            out.append({"level": ERR, "group": "几何", "title": "内容超出左边距",
                        "detail": "最靠左的内容在 %.1f mm 处，版心左沿应在 %.1f mm"
                                  % (lo, want["left"]),
                        "fix": "检查页边距或段落左缩进"})
        elif lo < want["left"] - edge_tol:
            out.append({"level": WARN, "group": "几何", "title": "内容略微出左边框",
                        "detail": "最靠左的内容在 %.1f mm 处，比版心左沿多出 %.1f mm（多半是表格边框）"
                                  % (lo, want["left"] - lo),
                        "fix": "看一眼出格的那张表/图，不需要可忽略"})
        elif lo > want["left"] + two_chars + edge_tol:
            out.append({"level": WARN, "group": "几何", "title": "左边距比设定大",
                        "detail": "内容从 %.1f mm 起排，设定左边距 %.1f mm（差 %.1f mm）"
                                  % (lo, want["left"], lo - want["left"]),
                        "fix": "确认是否是模板自带的整篇缩进"})
        else:
            out.append({"level": OK, "group": "几何",
                        "title": "左边距 %.1f mm（设定 %.1f）" % (lo, want["left"]),
                        "detail": "", "fix": ""})
    else:
        out.append({"level": SKIP, "group": "几何", "title": "左边距没量（这几页没有通栏正文）",
                    "detail": "", "fix": ""})

    rights = [r["right_mm"] for r in got["sampled"] if "right_mm" in r]
    if rights:
        worst = min(rights)          # 留白最小的一页 = 最靠右的内容
        if worst < want["right"] - hard_tol - punct:
            out.append({"level": ERR, "group": "几何", "title": "内容超出右边距",
                        "detail": "最靠右的内容距纸边只有 %.1f mm，版心右沿应在 %.1f mm"
                                  % (worst, want["right"]),
                        "fix": "检查右缩进、表格宽度或图片宽度"})
        elif worst < want["right"] - punct:
            out.append({"level": WARN, "group": "几何", "title": "内容略微出右边框",
                        "detail": "最靠右的内容距纸边 %.1f mm，比版心右沿多出 %.1f mm"
                                  % (worst, want["right"] - worst),
                        "fix": "看一眼出格的那张表/图，不需要可忽略"})
        else:
            out.append({"level": OK, "group": "几何",
                        "title": "右边界留白 %.1f mm（设定 %.1f）" % (worst, want["right"]),
                        "detail": "", "fix": ""})

    bottoms = [r["bottom_mm"] for r in got["sampled"] if "bottom_mm" in r]
    if bottoms:
        worst = min(bottoms)
        if worst < want["bottom"] - hard_tol:
            out.append({"level": ERR, "group": "几何", "title": "正文压到底边距里",
                        "detail": "最低的内容距纸边 %.1f mm，版心下沿应在 %.1f mm"
                                  % (worst, want["bottom"]),
                        "fix": "检查段前段后或版记位置"})
        elif worst < want["bottom"] - edge_tol:
            out.append({"level": WARN, "group": "几何", "title": "正文略压版心下沿",
                        "detail": "最低的内容距纸边 %.1f mm，版心下沿 %.1f mm"
                                  % (worst, want["bottom"]),
                        "fix": "确认末段/版记有没有被挤进下边距"})
        else:
            out.append({"level": OK, "group": "几何",
                        "title": "版心下沿留白 %.1f mm" % worst, "detail": "", "fix": ""})

    pitches = [r["pitch_mm"] for r in got["sampled"] if "pitch_mm" in r]
    if pitches:
        med = sorted(pitches)[len(pitches) // 2]
        if abs(med - want["pitch"]) <= pitch_tol:
            out.append({"level": OK, "group": "几何",
                        "title": "行距 %.1f mm（设定 %.1f）" % (med, want["pitch"]),
                        "detail": "", "fix": ""})
        else:
            out.append({"level": WARN, "group": "几何", "title": "行距与设定不一致",
                        "detail": "实测 %.1f mm，按规则应为 %.1f mm（差 %.1f mm）"
                                  % (med, want["pitch"], med - want["pitch"]),
                        "fix": "检查行距设置，或确认该页是否有图片/表格撑高"})
    else:
        out.append({"level": SKIP, "group": "几何", "title": "行距没量（正文行数不足）",
                    "detail": "", "fix": ""})

    if (cfg or {}).get("page_numbers", True):
        has = any(r.get("footer_bands") for r in got["sampled"])
        out.append({"level": OK if has else WARN, "group": "几何",
                    "title": "页码在页脚" if has else "页脚没找到页码",
                    "detail": "", "fix": "" if has else "在「版式」页勾上「加页码」后重排"})

    return out
