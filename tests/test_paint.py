# -*- coding: utf-8 -*-
"""批次 23：离线预览（gw_paint + gw_preview 回退）的断言。

验的是三件事：
  ① 不借 Office 也能把整页文字与版心框画出来；
  ② 页数与 Word 导出的 PDF 一致（仓库里现成的两份 PDF 当参照）；
  ③ 没装 Word / WPS 时不留堆栈，自动落到自绘。

跑法：cd 回归 && python test_paint.py
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, HERE)

from wengao.doc import gw_engine as E       # noqa: E402
from wengao.doc import gw_paint as P        # noqa: E402
from wengao.ui import gw_preview as PV     # noqa: E402

FAILS = []


def eq(name, got, want):
    ok = got == want
    print("  %s %s：%r" % ("✓" if ok else "✗", name, got))
    if not ok:
        FAILS.append("%s（得到 %r，应为 %r）" % (name, got, want))


def true(name, ok, extra=""):
    print("  %s %s%s" % ("✓" if ok else "✗", name, ("：" + extra) if extra else ""))
    if not ok:
        FAILS.append(name + (("（%s）" % extra) if extra else ""))


def ex(name):
    return os.path.join(ROOT, "samples", name)


def samples():
    out = []
    for base in (os.path.join(ROOT, "tests", "样稿"), os.path.join(ROOT, "samples")):
        if not os.path.isdir(base):
            continue
        for fn in sorted(os.listdir(base)):
            if fn.lower().endswith(".docx") and not fn.startswith("~$"):
                out.append(os.path.join(base, fn))
    return out


print("一、页数与 Word 导出的 PDF 对齐")
for docx, pdf, want in (("示例-下行文.docx", "示例-下行文.pdf", 2),
                        ("示例-上行文.docx", "示例-上行文.pdf", 3)):
    got = P.page_count(ex(docx))
    eq("%s 自绘页数" % docx, got, want)
    if os.path.exists(ex(pdf)):
        import pypdfium2 as pdfium
        d = pdfium.PdfDocument(ex(pdf))
        eq("%s 的 PDF 页数（参照）" % docx, len(d), want)
        d.close()

print("二、整页画得出来，且版心框在")
img, total = P.render_page(ex("示例-下行文.docx"), 1, 620, 880)
eq("第 1 页出图宽度", img.width > 300, True)
true("总页数 ≥ 1", total >= 1, "%d 页" % total)
hist = img.convert("L").histogram()
dark = sum(hist[:160])
true("有文字墨迹", dark > 2000, "暗像素 %d" % dark)
gray = sum(hist[191:215])
true("有版心虚线", gray > 200, "灰像素 %d" % gray)

print("三、排出来的字不越出版心")
geo, pages = P.paginate(ex("示例-下行文.docx"))
inner = geo["w"] - geo["left"] - geo["right"]
worst = 0.0
for page in pages:
    for it in page:
        if it.get("rule") or not it["text"].strip():
            continue
        worst = max(worst, it["x"] + it["w"] - inner)
true("任何一行右边界都没出框", worst <= 0.05, "最大越界 %.2fmm" % worst)

print("四、16 份样稿都能自绘，不抛异常")
bad = []
allc = samples()
for path in allc:
    try:
        n = P.page_count(path)
        if n < 1:
            bad.append("%s（0 页）" % os.path.basename(path))
    except Exception as exc:
        bad.append("%s（%s）" % (os.path.basename(path), exc))
eq("出错份数", len(bad), 0)
if bad:
    for b in bad:
        print("      ·", b)
true("样稿份数够", len(allc) >= 16, "%d 份" % len(allc))

print("五、gw_preview 选择器与回退")
PV.set_engine("paint")
eq("选 paint 就走 paint", PV.mode()[0], "paint")
_v = PV.render_page(ex("示例-下行文.docx"), 1, 520, 640)
eq("paint 出图", isinstance(_v, tuple) and _v[0].width > 200, True)
eq("记下了用的是自绘", PV.last_mode(), "paint")

_old = E.office_engine
try:
    E.office_engine = lambda key="auto": False          # 假装这台机器没装 Office
    PV.set_engine("auto")
    how, why = PV.mode()
    eq("没 Office 时自动落自绘", how, "paint")
    true("并给出中文原因", ("Office" in why or "Word" in why), why)
    try:
        _v = PV.render_page(ex("示例-上行文.docx"), 1, 520, 640)
        eq("没 Office 也能画", _v[1] >= 1, True)
    except PV.PreviewError as exc:
        FAILS.append("没 Office 时不该报错，实际 %s：%s" % (exc.code, exc.msg))
        print("  ✗ 没 Office 时不该报错：%s %s" % (exc.code, exc.msg))
finally:
    E.office_engine = _old
    PV.set_engine("paint")

print("六、差异清单交得出手")
d = PV.diffs()
true("差异条数 ≥ 3", len(d) >= 3, "%d 条" % len(d))
true("写明了页数口径", any("页数" in x for x in d))

print()
if FAILS:
    print("✗ %d 项没通过：" % len(FAILS))
    for f in FAILS:
        print("  ·", f)
    sys.exit(1)
print("✓ 全部通过")
