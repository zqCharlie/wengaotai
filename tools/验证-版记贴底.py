# -*- coding: utf-8 -*-
"""验证：版记末条线是否落在版心下边缘。

做法：开版记 + 贴版心，排一份稿子 → 导 PDF → 渲染最后一页 → 从下往上找第一条
深色横线，量它离页底的毫米数，跟规则的「下边距」比。
"""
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
out = tempfile.mkdtemp(prefix="gw_tail_")

cfg = copy.deepcopy(E.PRESETS["gb9704"])
cfg["page_numbers"] = True
cfg["remove_blank"] = True
cfg["header"] = {"enabled": False}
cfg["版记"] = dict(cfg.get("版记") or {},
                 **{"启用": True, "抄送": "市委办公室，市人大常委会办公厅，市政协办公厅。",
                    "印发机关": "深圳市人民政府办公厅", "印发日期": "2026年12月15日"})
cfg["部件"] = {"装订线": {"启用": False, "距左_mm": 10, "线粗_八分之一磅": 6},
               "六角括号": {"启用": True}}

fonts = E.installed_fonts()
dst, pdf = E.process_file(src, out, cfg, fonts, True, lambda m: print(m))
print("产物：", dst)
print("PDF：", pdf)

# R3：原来这里写 `PV.render_page(dst, total - 1 if False else 1, 900, 1270)`，
# total 还没被赋值就用，运行时直接 NameError。先渲第 1 页拿到总页数，
# 再把末页（版记所在页）渲出来。
_img1, total = PV.render_page(dst, 1, 900, 1270)
# 版记在最后一页，先看总页数再渲染末页
img, total = PV.render_page(dst, total, 900, 1270)
px_per_mm = img.height / float(cfg["paper_h_mm"])
bottom_mm = None
w, h = img.size
rgb = img.convert("RGB")
for y in range(h - 1, int(h * 0.5), -1):
    dark = 0
    for x in range(int(w * 0.15), int(w * 0.85), 2):
        r, g, b = rgb.getpixel((x, y))
        if r < 120 and g < 120 and b < 120:
            dark += 1
    if dark > w * 0.25:
        bottom_mm = (h - y) / px_per_mm
        break
print("总页数", total)
print("页底往上第一条长横线距页底：%s mm；规则下边距 %.0f mm"
      % ("?" if bottom_mm is None else "%.1f" % bottom_mm, cfg["margins_mm"]["bottom"]))
png = os.path.join(ROOT, "docs", "截图", "批次14-版记贴底.png")
img.save(png)
print("→", png)
