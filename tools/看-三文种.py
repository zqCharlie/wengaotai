# -*- coding: utf-8 -*-
"""看一眼三份样本：识别成哪些段、校验结论与不合规项。探索用。"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))

from wengao.doc import gw_engine as E      # noqa: E402
from wengao.check import gw_check as C       # noqa: E402

for name in ("13-请示.docx", "14-函.docx", "15-纪要.docx"):
    src = os.path.join(ROOT, "tests", "样稿", name)
    dst = os.path.join(os.environ["TEMP"], "gw_types", name)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    cfg = dict(E.PRESETS["gb9704"])
    cfg["header"] = {"enabled": False}
    logs = []
    E.format_docx(src, dst, cfg, fonts=E.installed_fonts(), log=lambda s, *a: logs.append(str(s)))
    print("=" * 70)
    print(name)
    for ln in logs:
        if "识别结果" in ln:
            print(" ", ln.strip())
    rep = C.check_docx(dst, cfg=cfg, preset_key="gb9704")
    print("  结论:", rep.verdict)
    for it in rep.items:
        if it["level"] in (C.ERR, C.WARN):
            print("   [%s] %s / %s" % (it["level"], it["group"], it["title"]))
            print("        %s" % str(it["detail"])[:110])
