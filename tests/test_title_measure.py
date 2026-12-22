# -*- coding: utf-8 -*-
"""标题回行：按真实字宽排（gw_measure），每行不超版心、上长下短、不劈西文串。

跑法：cd 回归 && python test_title_measure.py
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))

from wengao.doc import gw_engine as E          # noqa: E402
from wengao.doc import gw_measure as ME        # noqa: E402
from wengao.doc import gw_rules as R           # noqa: E402

FAILS = []


def ok(name, cond, note=""):
    print("  %s %s%s" % ("✓" if cond else "✗", name, ("（%s）" % note) if note else ""))
    if not cond:
        FAILS.append(name + ("（%s）" % note if note else ""))


CASES = [
    "关于2026年全市政府系统公文格式标准化建设工作情况的通报",
    "关于印发《广东省人民政府办公厅公文格式细则》的通知",
    "关于进一步做好2026年度重点项目建设推进和资金保障工作的通知",
    "深圳市人民政府办公厅关于做好台风“海葵”防御工作的紧急通知",
]


def main():
    cfg = dict(E.PRESETS["gb9704"])
    cfg["要素"] = dict(cfg["要素"])
    size = float(cfg["size_title"])
    W = E.text_width_pt(cfg)
    font = E.pick_font(cfg["font_title"], E.installed_fonts())
    print("版心 %.1f 磅，标题字号 %.1f，字体 %s，量宽可用 %s"
          % (W, size, font, ME.available()))

    ok("GDI 量宽可用", ME.available(), ME.last_error())
    ok("汉字宽度≈字号", abs((ME.text_width_pt("国", font, size) or 0) - size) < 1.0,
       "%r" % ME.text_width_pt("国", font, size))

    opt = cfg["要素"]["标题回行"]
    ratio = float(opt.get("末行下限_比例") or 0.5)
    for t in CASES:
        lines = E.title_lines(t, cfg, size, font=font)
        short = t[:14]
        ok("「%s…」需要回行" % short, bool(lines))
        if not lines:
            continue
        joined = "".join(lines)
        ok("  文字一字不改", joined == t, joined)
        ws = [ME.text_width_pt(x, font, size) for x in lines]
        ok("  每行不超版心", all(w <= W + 0.6 for w in ws),
           " / ".join("%.1f" % w for w in ws))
        ok("  上长下短", all(ws[i] >= ws[i + 1] - 0.6 for i in range(len(ws) - 1)),
           " / ".join("%.1f" % w for w in ws))
        floor = max(2, int(round(len(lines[0]) * ratio)))
        ok("  末行不少于首行 %.0f%%" % (ratio * 100), len(lines[-1]) >= floor,
           "首行 %d 字，末行 %d 字（下限 %d）" % (len(lines[0]), len(lines[-1]), floor))
        bad = [i for i in range(len(lines) - 1)
               if lines[i] and lines[i + 1] and lines[i][-1].isalnum()
               and lines[i][-1].isascii() and lines[i + 1][0].isascii()]
        ok("  没把数字/英文劈开", not bad, str([lines[i][-3:] for i in bad]))
        print("      " + " / ".join(lines))

    # 短标题不回行
    ok("短标题不回行", E.title_lines("关于放假的通知", cfg, size, font=font) is None)

    # 量不到就回落按字数估：结果与不传 font 完全一致
    real = ME.text_width_pt
    try:
        ME.text_width_pt = lambda *a, **k: None
        a = E.title_lines(CASES[0], cfg, size, font=font)
        b = E.title_lines(CASES[0], cfg, size)
        ok("量不到时回落按字数估", a == b and a, "%r vs %r" % (a, b))
    finally:
        ME.text_width_pt = real

    # 关掉回行
    cfg2 = dict(cfg)
    cfg2["要素"] = dict(cfg["要素"])
    cfg2["要素"]["标题回行"] = dict(opt)
    cfg2["要素"]["标题回行"]["启用"] = False
    ok("规则关掉后不回行", E.title_lines(CASES[0], cfg2, size, font=font) is None)

    print("\n结果：%s" % ("全部通过" if not FAILS else
                        "失败 %d 项：\n  %s" % (len(FAILS), "\n  ".join(FAILS))))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())

