# -*- coding: utf-8 -*-
"""批次 12 的引擎测试：装订线与六角括号。

跑法：cd 回归 && python test_parts.py
"""
import copy
import os
import re
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))

from wengao.doc import gw_engine as E          # noqa: E402
from docx import Document      # noqa: E402

FAILS = []
S_BRACKET = os.path.join(HERE, "样稿", "12-方括号文号.docx")
S_PLAIN = os.path.join(HERE, "样稿", "01-下行文.docx")


def eq(name, got, want):
    ok = got == want
    print("  %s %s：%r" % ("✓" if ok else "✗", name, got))
    if not ok:
        FAILS.append("%s（得到 %r，应为 %r）" % (name, got, want))


def ok(name, cond, note=""):
    print("  %s %s%s" % ("✓" if cond else "✗", name, ("（%s）" % note) if note else ""))
    if not cond:
        FAILS.append(name + ("（%s）" % note if note else ""))


def cfg_for(gutter=False, dist=10, w=6, bracket=True):
    cfg = copy.deepcopy(E.PRESETS["gb9704"])
    cfg["page_numbers"] = True
    cfg["remove_blank"] = True
    cfg["inline_h2"] = True
    cfg["header"] = {"enabled": False}
    cfg["版记"] = dict(cfg.get("版记") or {}, **{"启用": False})
    cfg["部件"] = {"装订线": {"启用": gutter, "距左_mm": dist, "线粗_八分之一磅": w},
                   "六角括号": {"启用": bracket}}
    return cfg


def run(src, cfg):
    out = tempfile.mkdtemp(prefix="gw_parts_")
    dst, _ = E.process_file(src, out, cfg, E.installed_fonts(), False, lambda m: None)
    return Document(dst)


def main():
    texts_src = [p.text for p in Document(S_BRACKET).paragraphs]

    # --- 六角括号：开
    d = run(S_BRACKET, cfg_for(bracket=True))
    t = [p.text for p in d.paragraphs]
    eq("文号改成〔〕", t[0].strip(), "深府〔2026〕18号")
    ok("正文里的方括号不动", any("附件[1]" in x for x in t))
    eq("除文号外文字逐段不变", [x for x in t if x.strip() != "深府〔2026〕18号"],
       [x for x in texts_src if x.strip() != "深府[2026]18号"])

    # --- 六角括号：关
    d = run(S_BRACKET, cfg_for(bracket=False))
    eq("关掉后文号保持方括号", [p.text for p in d.paragraphs][0].strip(), "深府[2026]18号")

    # --- 已经是〔〕的不重复加工
    d = run(S_PLAIN, cfg_for(bracket=True))
    wen = [p.text.strip() for p in d.paragraphs if "号" in p.text and "〔" in p.text]
    ok("已规范的文号不出现双括号", all("〔〔" not in w and "〕〕" not in w for w in wen),
       str(wen[:2]))

    # --- 装订线：开
    d = run(S_PLAIN, cfg_for(gutter=True, dist=10, w=8))
    xml = d.sections[0].header._element.xml
    ok("页眉里有装订线形状", "gw_gutter" in xml)
    m = re.search(r'margin-left:([\d.]+)pt', xml)
    got_left = float(m.group(1)) if m else -1
    want_left = (28 - 10) * E.MM2PT
    ok("横坐标 = 左页边距 − 距左", abs(got_left - want_left) < 0.5,
       "%.2f / %.2f" % (got_left, want_left))
    m = re.search(r'strokeweight="([\d.]+)pt"', xml)
    ok("线粗 8/8 = 1 磅", m and abs(float(m.group(1)) - 1.0) < 1e-6, m.group(1) if m else "无")
    m = re.search(r'margin-top:([\d.]+)pt', xml)
    ok("上端 = 上页边距", m and abs(float(m.group(1)) - 37 * E.MM2PT) < 0.5,
       m.group(1) if m else "无")
    m = re.search(r'to="0,([\d.]+)"', xml)
    want_h = (297 - 37 - 35) * E.MM2PT
    ok("线长 = 版心高度", m and abs(float(m.group(1)) - want_h) < 0.5,
       "%.2f / %.2f" % (float(m.group(1)) if m else -1, want_h))

    # --- 装订线：关
    d2 = run(S_PLAIN, cfg_for(gutter=False))
    ok("关掉后页眉里没有装订线", "gw_gutter" not in d2.sections[0].header._element.xml)
    dg = run(S_PLAIN, cfg_for(gutter=True))
    eq("开不开都不改正文段数", len(dg.paragraphs), len(d2.paragraphs))

    print("\n结果：%s" % ("全部通过" if not FAILS else
                        "失败 %d 项：\n  %s" % (len(FAILS), "\n  ".join(FAILS))))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
