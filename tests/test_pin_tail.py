# -*- coding: utf-8 -*-
"""版记贴底：末条线要落在版心下边缘上，且版记整块不跨页。

要真排真量（借 Word），跑得慢几秒。
跑法：cd 回归 && python test_pin_tail.py
"""
import copy
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))

from wengao.doc import gw_engine as E      # noqa: E402

SAMPLE = os.path.join(HERE, "样稿", "01-下行文.docx")
FAILS = []


def ok(name, cond, note=""):
    print("  %s %s%s" % ("✓" if cond else "✗", name, ("（%s）" % note) if note else ""))
    if not cond:
        FAILS.append(name + ("（%s）" % note if note else ""))


def cfg_for(pin):
    cfg = copy.deepcopy(E.PRESETS["gb9704"])
    cfg["page_numbers"] = True
    cfg["remove_blank"] = True
    cfg["header"] = {"enabled": False}
    cfg["版记"] = dict(cfg.get("版记") or {},
                     **{"启用": True,
                        "抄送": "市委办公室，市人大常委会办公厅，市政协办公厅。",
                        "印发机关": "深圳市人民政府办公厅",
                        "印发日期": "2026年12月15日",
                        "贴版心": pin})
    return cfg


def measure(path, count=2):
    """量产物：返回 (末段 y, 行距, 页高, 下边距, 末段页, 前段页)"""
    app = E._office_app("word")
    doc = app.Documents.Open(os.path.abspath(path), False, True)
    try:
        ps = doc.PageSetup
        n = int(doc.Paragraphs.Count)
        last = doc.Paragraphs(n)
        prev = doc.Paragraphs(n - 1)
        return (float(last.Range.Information(6)), float(last.LineSpacing),
                float(ps.PageHeight), float(ps.BottomMargin),
                int(last.Range.Information(3)), int(prev.Range.Information(3)))
    finally:
        doc.Close(0)
        app.Quit()


def main():
    if not E.office_engine():
        print("本机没有 Word / WPS，跳过")
        return 0
    logs = []
    out = tempfile.mkdtemp(prefix="gw_pin_")
    try:
        # --- 不勾贴版心：走原来的自然位置
        logs[:] = []
        dst0, _ = E.process_file(SAMPLE, out, cfg_for(False), E.installed_fonts(),
                                 False, logs.append)
        ok("不勾贴版心时不调 Word",
           not any("贴" in m for m in logs), "；".join(logs[-3:]))

        # --- 勾上
        logs[:] = []
        dst1, _ = E.process_file(SAMPLE, out, cfg_for(True), E.installed_fonts(),
                                 False, logs.append)
        ok("勾上后真的去量了", any("版记：已贴版心下边缘" in m for m in logs)
           or any("剩余空间不够" in m for m in logs), "；".join(logs[-3:]))
        ok("不打回原状（没有跨页）", any("挤到下一页" not in m for m in logs))

        y, lh, ph, bm, page_last, page_prev = measure(dst1)
        target = ph - bm
        ok("版记整块没跨页", page_last == page_prev,
           "末段第 %d 页，前段第 %d 页" % (page_last, page_prev))
        ok("末条线贴住版心下边缘", abs((y + lh) - target) <= 3.0,
           "末条线底 %.1f，版心下边缘 %.1f（差 %.1f 磅）" % (y + lh, target, (y + lh) - target))

        # --- 三段版记（抄送 + 印发 + 空）也不跨页
        cfg2 = cfg_for(True)
        cfg2["版记"]["抄送"] = ("市委办公室，市人大常委会办公厅，市政协办公厅，"
                            "市纪委监委，市中级人民法院，市人民检察院。")
        dst2, _ = E.process_file(SAMPLE, os.path.join(out, "b"), cfg2,
                                 E.installed_fonts(), False, lambda m: None)
        y2, lh2, ph2, bm2, p2, q2 = measure(dst2)
        ok("抄送更长时也不跨页", p2 == q2, "%d / %d" % (p2, q2))
        ok("抄送更长时仍贴底", abs((y2 + lh2) - (ph2 - bm2)) <= 3.0,
           "差 %.1f 磅" % ((y2 + lh2) - (ph2 - bm2)))
    finally:
        shutil.rmtree(out, ignore_errors=True)
    print("\n结果：%s" % ("全部通过" if not FAILS else
                        "失败 %d 项：\n  %s" % (len(FAILS), "\n  ".join(FAILS))))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
