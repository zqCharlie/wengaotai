# -*- coding: utf-8 -*-
"""批次 15：结构页认 .doc / .rtf（先转 docx 再列段落，结果要和 docx 一致）。

需要本机 Word（用 COM 把样稿另存成 .doc / .rtf）。
跑法：cd 回归 && python test_struct_filetypes.py
"""
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))

from wengao.doc import gw_engine as E          # noqa: E402
from wengao.infra import gw_config as C          # noqa: E402

FAILS = []
SRC = os.path.join(HERE, "样稿", "01-下行文.docx")


def eq(name, got, want):
    ok = got == want
    print("  %s %s：%r" % ("✓" if ok else "✗", name, got))
    if not ok:
        FAILS.append("%s（得到 %r，应为 %r）" % (name, got, want))


def save_as(src, dst, fmt):
    """fmt：0=doc 97-2003，6=rtf"""
    import win32com.client as W
    word = W.DispatchEx("Word.Application")
    word.Visible = False
    word.DisplayAlerts = 0
    try:
        d = word.Documents.Open(src, ReadOnly=True, AddToRecentFiles=False)
        try:
            d.SaveAs2(dst, FileFormat=fmt)
        finally:
            d.Close(False)
    finally:
        try:
            word.Quit()
        except Exception:
            pass


def flat(rows):
    return [(r["i"], r["kind"], r["text"]) for r in rows]


def main():
    if not E.word_available():
        print("本机没有 Word，跳过（这项必须有 Office 才能转格式）")
        return 0
    cfg = C.preset("gb9704")
    tmp = tempfile.mkdtemp(prefix="gwft_")
    try:
        base = flat(E.outline(SRC, cfg))
        eq("docx 能列出结构", len(base) > 3, True)

        for ext, fmt in ((".doc", 0), (".rtf", 6)):
            dst = os.path.join(tmp, "样稿" + ext)
            save_as(SRC, dst, fmt)
            eq("%s 已生成" % ext, os.path.exists(dst), True)

            conv = E.ensure_docx(dst)
            eq("%s 转出 docx" % ext, conv.lower().endswith(".docx") and os.path.exists(conv), True)
            eq("%s 转第二次走缓存" % ext, E.ensure_docx(dst), conv)

            rows = flat(E.outline(dst, cfg))
            eq("%s 段数同 docx" % ext, len(rows), len(base))
            eq("%s 类型序列同 docx" % ext, [r[1] for r in rows], [r[1] for r in base])
            eq("%s 文字同 docx" % ext, [r[2] for r in rows], [r[2] for r in base])

            # 改判键是预处理后的段号，.doc 与 .docx 必须同一套
            ov_rows = E.outline(dst, cfg, overrides={rows[1][0]: "zhusong"})
            got = [r for r in ov_rows if r["i"] == rows[1][0]][0]
            eq("%s 改判生效" % ext, (got["kind"], got["fixed"]), ("zhusong", True))

        # 原生 docx 不该被转，直接原路返回
        eq("docx 原样返回", E.ensure_docx(SRC), SRC)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n结果：%s" % ("全部通过" if not FAILS else
                        "失败 %d 项：\n  %s" % (len(FAILS), "\n  ".join(FAILS))))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
