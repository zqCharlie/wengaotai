# -*- coding: utf-8 -*-
"""查一份 PDF 的字体嵌入情况（不依赖 pypdf）。

用法：
    python 工具\查-PDF字体.py 某文件.pdf
    python 工具\查-PDF字体.py 示例\示例-下行文.pdf --strict

退出码：0 = 中文字体全部嵌入；1 = 有中文字体没嵌入；2 = 文件读不了。
`--strict` 时连标准西文基础字体也要求嵌入。
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))

from wengao.doc import gw_pdf as PF          # noqa: E402


def main(argv):
    args = [a for a in argv[1:] if not a.startswith("--")]
    strict = "--strict" in argv
    if not args:
        print(__doc__)
        return 2
    code = 0
    for path in args:
        try:
            res = PF.scan(path)
        except PF.PdfError as exc:
            print("%s：%s" % (os.path.basename(path), exc.msg))
            code = max(code, 2)
            continue
        print(PF.text_report(path))
        good = res["all_embedded"] if strict else res["ok"]
        if not good:
            code = max(code, 1)
        print()
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv))
