# -*- coding: utf-8 -*-
"""批次 24：PDF 字体嵌入回读（gw_pdf）的断言。

两头都要验：
  ① 真 PDF 能扫出字体、判得出嵌入；
  ② 手搓的最小 PDF 里，「嵌了」「没嵌」两种情况都能判对——证明判据不是碰运气。

第①类的输入按需从示例 docx 现导（质检第五节 S3：示例/ 只放源、不放生成物）。
本机没有 Word/WPS 时这一头会记进「未执行」，不再静默算通过。

跑法：cd 回归 && python test_pdf_fonts.py
"""
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, HERE)

from wengao.doc import gw_pdf as PF         # noqa: E402

FAILS = []
SKIPPED = []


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


def ensure_pdf(docx_name):
    """示例 docx → PDF（临时目录）。仓库里有现成的就先用，没有就拿 Word 现导。"""
    docx_path = ex(docx_name)
    builtin = os.path.splitext(docx_path)[0] + ".pdf"
    if os.path.exists(builtin):
        return builtin
    if not os.path.exists(docx_path):
        return None
    out = os.path.join(tempfile.gettempdir(), "gw_geom_test",
                       os.path.splitext(docx_name)[0] + ".pdf")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    if os.path.exists(out) and os.path.getsize(out) > 1024:
        return out
    try:
        from wengao.doc import gw_docx as D
        D.export_pdf(docx_path, out)
    except Exception as exc:
        print("  · 导不出 %s 的 PDF（%s）：%s" % (docx_name, type(exc).__name__, exc))
        return None
    return out if os.path.exists(out) else None


# ------------------------------------------------------------------ 手搓 PDF
def tiny_pdf(fonts):
    """fonts: [(BaseFont, 是否带字体文件)]，返回最小可用 PDF 的字节"""
    objs = []
    objs.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objs.append(b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>")
    objs.append(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
                b"/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>")
    objs.append(b"<< /Length 0 >>\nstream\n\nendstream")
    desc_nums = []
    for i, (base, embedded) in enumerate(fonts):
        desc_nums.append(6 + i * 2)
    fdict = b""
    for i, (base, embedded) in enumerate(fonts):
        fdict += b"<< /Type /Font /Subtype /TrueType /BaseFont /" + base.encode() + \
                 b" /FontDescriptor %d 0 R >>" % desc_nums[i]
        # 占位，稍后按序号拼成对象（这里只是先算编号）
        objs_padding = None
    # 重新按「先占位再填」的方式拼：5 = 第一个字体
    out = list(objs)
    out.append(b"")                                  # 4 号索引留给第一个字体（占位）
    o = 4
    font_objs = []
    desc_objs = []
    for i, (base, embedded) in enumerate(fonts):
        fnum = 5 + i * 2
        dnum = 6 + i * 2
        font_objs.append((fnum, b"<< /Type /Font /Subtype /TrueType /BaseFont /" +
                          base.encode() + b" /FontDescriptor %d 0 R >>" % dnum))
        body = b"<< /Type /FontDescriptor /FontName /" + base.encode() + b" "
        if embedded:
            body += b"/FontFile2 %d 0 R" % (dnum + 100)
        body += b" >>"
        desc_objs.append((dnum, body))
    items = [(1, objs[0]), (2, objs[1]), (3, objs[2]), (4, objs[3])]
    items += font_objs + desc_objs
    for i, (base, embedded) in enumerate(fonts):
        if embedded:
            items.append((6 + i * 2 + 100,
                          b"<< /Length 8 /Length1 8 >>\nstream\nABCDEFGH\nendstream"))
    buf = bytearray(b"%PDF-1.4\n")
    for num, body in items:
        buf += b"%d 0 obj\n" % num + body + b"\nendobj\n"
    buf += b"trailer\n<< /Root 1 0 R /Size 200 >>\n%%EOF\n"
    while len(buf) < 1200:                            # 太小的 PDF 会被当空文件
        buf += b"%" + b"0" * 79 + b"\n"
    return bytes(buf)


print("一、真 PDF：两份 Word 导出的示例")
for fn in ("示例-下行文.docx", "示例-上行文.docx"):
    path = ensure_pdf(fn)
    if not path:
        SKIPPED.append("%s 导不出 PDF，真 PDF 的四条断言未执行" % fn)
        print("  - 无 %s 的 PDF，本节该稿的断言未执行（不是通过）" % fn)
        continue
    res = PF.scan(path)
    true("%s 扫到字体" % fn, res["count"] >= 4, "%d 款" % res["count"])
    true("%s 中文字体全部嵌入" % fn, res["ok"],
         "、".join(f["name"] for f in res["cjk_missing"]) or "无缺失")
    true("%s 认出了子集" % fn, any(f["subset"] for f in res["fonts"]))
    true("%s 认出中文/西文分类" % fn,
         any(f["grade"] == "cjk" for f in res["fonts"])
         and any(f["grade"].startswith("latin") for f in res["fonts"]))

print("二、手搓 PDF：嵌入与不嵌入都要判对")
tmp = tempfile.mkdtemp(prefix="gwp_")
allok = os.path.join(tmp, "全嵌入.pdf")
some = os.path.join(tmp, "缺中文.pdf")
open(allok, "wb").write(tiny_pdf([("ABCDEF+SimSun", True), ("ABCDEF+TimesNewRoman", True)]))
open(some, "wb").write(tiny_pdf([("ABCDEF+SimSun", False), ("ABCDEF+TimesNewRoman", True)]))

r1 = PF.scan(allok)
eq("全嵌入 → ok", r1["ok"], True)
eq("全嵌入 → all_embedded", r1["all_embedded"], True)
true("结论里写着「全部嵌入」", "全部嵌入" in PF.summary(r1), PF.summary(r1))
true("子集前缀被认出来", all(f["subset"] for f in r1["fonts"]))

r2 = PF.scan(some)
eq("缺中文 → ok 为假", r2["ok"], False)
eq("缺中文 → 记进 cjk_missing", len(r2["cjk_missing"]), 1)
eq("缺中文 → 西文不算硬伤", r2["latin_missing"], [])
true("结论点名了哪款没嵌入", "SimSun" in PF.summary(r2), PF.summary(r2))
true("正文报告列出 ✗", "✗" in PF.text_report(some))

print("三、只缺标准西文字体的那档")
onlylatin = os.path.join(tmp, "缺西文.pdf")
open(onlylatin, "wb").write(tiny_pdf([("ABCDEF+SimSun", True), ("TimesNewRoman", False)]))
r3 = PF.scan(onlylatin)
eq("缺标准西文 → ok 仍为真", r3["ok"], True)
eq("缺标准西文 → all_embedded 为假", r3["all_embedded"], False)
true("说明了「阅读器自带」", "阅读器自带" in PF.summary(r3), PF.summary(r3))

print("四、坏文件要报清楚，不许抛堆栈")
try:
    PF.scan(os.path.join(tmp, "没有这个文件.pdf"))
    print("  ✗ 不存在的文件没报错")
    FAILS.append("不存在的文件没报错")
except PF.PdfError as exc:
    eq("不存在 → NOFILE", exc.code, "NOFILE")
bad = os.path.join(tmp, "不像PDF.pdf")
open(bad, "wb").write(b"not a pdf at all" * 100)
try:
    PF.scan(bad)
    print("  ✗ 假 PDF 没报错")
    FAILS.append("假 PDF 没报错")
except PF.PdfError as exc:
    eq("文件头不对 → NOT_PDF", exc.code, "NOT_PDF")

print("五、命令行入口")
sys.path.insert(0, os.path.join(ROOT, "tools"))
import importlib.util          # noqa: E402
spec = importlib.util.spec_from_file_location(
    "chk", os.path.join(ROOT, "tools", "查-PDF字体.py"))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
eq("全嵌入退出码 0", mod.main(["x", allok]), 0)
eq("缺中文退出码 1", mod.main(["x", some]), 1)
eq("strict 下缺西文也退出 1", mod.main(["x", onlylatin, "--strict"]), 1)

print("六、没装 Office 时导 PDF：要给人话，不要堆栈")
from wengao.doc import gw_docx as D          # noqa: E402
from wengao.doc import gw_engine as E        # noqa: E402
from wengao.infra import gw_config as C        # noqa: E402

_cfg = C.preset("gb9704")
_cfg["_check"] = dict(C.CHECK)
_old = D.office_engine
try:
    D.office_engine = lambda key="auto": None        # 假装本机 Word / WPS 都没装
    try:
        E.process_file(ex("示例-下行文.docx"), tempfile.mkdtemp(prefix="gwe_"), _cfg,
                       E.installed_fonts(), True, lambda m: None)
        print("  ✗ 没装 Office 却没报错")
        FAILS.append("没装 Office 时导 PDF 没有报错")
    except E.EngineError as exc:
        eq("报的是 NO_OFFICE", exc.code, "NO_OFFICE")
        true("提示里给了一条条可走的路",
             ("装 Word" in exc.hint) and ("docx" in exc.hint), exc.hint)
        true("提示不是英文堆栈", "Traceback" not in exc.message, exc.message)
finally:
    D.office_engine = _old

print()
if SKIPPED:
    print("· %d 段未执行：" % len(SKIPPED))
    for s in SKIPPED:
        print("  ·", s)
if FAILS:
    print("✗ %d 项没通过：" % len(FAILS))
    for f in FAILS:
        print("  ·", f)
    sys.exit(1)
if SKIPPED:
    # 有段没跑就不能说「全部通过」——静默绿是回归体系里最贵的谎言。
    print("△ 已跑的部分全部通过，但有 %d 段未执行（见上）" % len(SKIPPED))
    sys.exit(1)
print("✓ 全部通过")
