"""REQ-23 边界用例：200 页大稿 + 只读目录。

三件事必须可测：
① 200 页量级排版耗时（本机实测 4.4s），上限 60s；
② 页数与 Word 导出的 PDF 对照（自绘 182 / Word 191，差 4.7%，根因见文档 30）；
③ 只读目录导出给「换一个输出目录」提示，不崩、不挂死。

用法：python test_bounds.py [--no-word]（--no-word 跳过 Word 导 PDF 的页数对照）
"""
import importlib.util
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))

from wengao.infra import gw_config as C          # noqa: E402
from wengao.doc import gw_engine as E          # noqa: E402
from wengao.doc import gw_docx as D            # noqa: E402
from wengao.doc import gw_paint as P           # noqa: E402

OK = []
BAD = []

WANT_PAGES = 200
TIME_LIMIT = 60.0
PAGE_TOL = 0.06                # 与 Word 页数允许 6% 偏差（实测 4.7%）


def ok(name, cond, detail=""):
    (OK if cond else BAD).append(name)
    print("  %s %s%s" % ("✓" if cond else "✗", name, ("：" + detail) if detail else ""))
    return cond


def _gen():
    spec = importlib.util.spec_from_file_location(
        "bigdoc", os.path.join(ROOT, "tools", "造-两百页.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_big():
    print("\n[1] 200 页大稿")
    box = tempfile.mkdtemp(prefix="gwbig_")
    src, n_para = _gen().build(WANT_PAGES, dst=os.path.join(box, "两百页.docx"))
    ok("造得出 200 页量级样稿", os.path.getsize(src) > 30000,
       "%d 段正文，%d 字节" % (n_para, os.path.getsize(src)))

    cfg = C.preset("gb9704")
    cfg["_check"] = dict(C.CHECK)
    t0 = time.time()
    dst, _ = E.process_file(src, os.path.join(box, "out"), cfg, E.installed_fonts(), False,
                            lambda *a: None)
    cost = time.time() - t0
    ok("排版耗时可接受", cost < TIME_LIMIT, "%.1fs（上限 %ds）" % (cost, TIME_LIMIT))
    ok("产物非空且完整性可读", os.path.getsize(dst) > 40000,
       "%d 字节" % os.path.getsize(dst))

    import docx
    n_out = len([p for p in docx.Document(dst).paragraphs if p.text.strip()])
    ok("段落没丢", n_out >= n_para * 0.99, "源 %d 段 → 产物 %d 段" % (n_para, n_out))

    t0 = time.time()
    geo, pages = P._paginate_uncached(dst)
    paint_cost = time.time() - t0
    ok("离线预览能排出整份", len(pages) > 100,
       "%d 页，分页 %.1fs" % (len(pages), paint_cost))
    ok("离线预览分页不慢", paint_cost < 30, "%.1fs" % paint_cost)

    if "--no-word" in sys.argv or not D.word_available():
        print("  · 跳过 Word 页数对照（--no-word 或本机无 Word）")
        return
    t0 = time.time()
    pdf = os.path.join(box, "out", "两百页.pdf")
    D.export_pdf_checked(dst, pdf, log=lambda *a: None)
    import pypdfium2 as pdfium
    n_word = len(pdfium.PdfDocument(pdf))
    ok("Word 导 PDF 页数可对照", n_word > 100, "%d 页，导出 %.1fs" % (n_word, time.time() - t0))
    diff = abs(len(pages) - n_word) / float(n_word)
    ok("自绘页数与 Word 差 ≤ %d%%" % int(PAGE_TOL * 100), diff <= PAGE_TOL,
       "自绘 %d / Word %d，差 %.1f%%" % (len(pages), n_word, diff * 100))


def test_readonly():
    print("\n[2] 只读目录")
    box = tempfile.mkdtemp(prefix="gwro_")
    ro = os.path.join(box, "只读目录")
    os.makedirs(ro)
    user = os.environ.get("USERNAME")
    cfg = C.preset("gb9704")
    cfg["_check"] = dict(C.CHECK)
    src = os.path.join(ROOT, "samples", "示例-下行文.docx")
    deny = subprocess.run(["icacls", ro, "/deny", "%s:(W)" % user], capture_output=True)
    if deny.returncode != 0 or D.dir_writable(ro):
        subprocess.run(["icacls", ro, "/remove:d", user], capture_output=True)
        print("  · 跳过：本机拿不到「拒绝写入」的目录（可能是管理员或 ACL 不可改）")
        return
    ok("探测函数认出只读", not D.dir_writable(ro),
       "os.access 报 %s（这就是不能用它的原因）" % os.access(ro, os.W_OK))
    try:
        t0 = time.time()
        E.process_file(src, ro, cfg, E.installed_fonts(), False, lambda *a: None)
        ok("只读目录应当拦下", False, "竟然写进去了")
    except E.EngineError as exc:
        ok("只读目录给 PERMISSION 而不是 LOCKED", exc.code == "PERMISSION", exc.code)
        ok("文案点名目录不可写", "不可写" in exc.message, exc.message)
        ok("提示是「换一个输出目录」", "换一个输出目录" in exc.hint, exc.hint)
        ok("不挂死", time.time() - t0 < 10, "%.2fs" % (time.time() - t0))
    finally:
        subprocess.run(["icacls", ro, "/remove:d", user], capture_output=True)

    ok("去掉只读后可写", D.dir_writable(ro))
    dst, _ = E.process_file(src, box, cfg, E.installed_fonts(), False, lambda *a: None)
    ok("正常目录照旧能出稿", os.path.getsize(dst) > 20000, os.path.basename(dst))

    as_file = os.path.join(box, "这是个文件.txt")
    open(as_file, "w", encoding="utf-8").write("x")
    try:
        E.process_file(src, as_file, cfg, E.installed_fonts(), False, lambda *a: None)
        ok("把文件当目录用应当拦下", False)
    except E.EngineError as exc:
        ok("把文件当目录用 → PERMISSION", exc.code == "PERMISSION", exc.code)
        ok("同样提示换目录", "换一个输出目录" in exc.hint)


def test_missing_dir():
    print("\n[3] 目录不存在")
    box = tempfile.mkdtemp(prefix="gwmk_")
    deep = os.path.join(box, "a", "b", "c")
    dst, _ = E.process_file(os.path.join(ROOT, "samples", "示例-下行文.docx"), deep,
                            C.preset("gb9704"), E.installed_fonts(), False, lambda *a: None)
    ok("多级目录自动建出来", os.path.exists(dst), deep)


if __name__ == "__main__":
    test_big()
    test_readonly()
    test_missing_dir()
    print("\n结果：%s（通过 %d 项，失败 %d 项）"
          % ("全部通过" if not BAD else "有失败项", len(OK), len(BAD)))
    if BAD:
        for n in BAD:
            print("  失败：%s" % n)
    sys.exit(1 if BAD else 0)
