# -*- coding: utf-8 -*-
"""临时验证：装订线是否真的画进了产物（导出 PDF，再把第 1 页画成 PNG 看）"""
import copy
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))

from wengao.doc import gw_engine as E      # noqa: E402
from wengao.ui import gw_preview as PV    # noqa: E402

src = os.path.join(ROOT, "tests", "样稿", "01-下行文.docx")
out = tempfile.mkdtemp(prefix="gw_gutter_")

cfg = copy.deepcopy(E.PRESETS["gb9704"])
cfg["page_numbers"] = True
cfg["remove_blank"] = True
cfg["inline_h2"] = True
cfg["header"] = {"enabled": False}
cfg["版记"] = dict(cfg.get("版记") or {}, **{"启用": False})
cfg["部件"] = {"装订线": {"启用": True, "距左_mm": 10, "线粗_八分之一磅": 8},
               "六角括号": {"启用": True}}

fonts = E.installed_fonts()
dst, pdf = E.process_file(src, out, cfg, fonts, True, lambda m: print(m))
print("产物：", dst, "PDF：", pdf)
img, total = PV.render_page(dst, 1, 900, 1270)
png = os.path.join(ROOT, "docs", "截图", "批次12-装订线.png")
img.save(png)
print("页数", total, "→", png)
