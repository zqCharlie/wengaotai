# -*- coding: utf-8 -*-
"""批次 18：版式结果层（gw_layout）的断言——只算值，不开文档。

跑法：cd 回归 && python test_layout_spec.py
"""
import io
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SRC = os.path.join(ROOT, "src")
sys.path.insert(0, SRC)

from wengao.infra import gw_config as C     # noqa: E402
from wengao.doc import gw_layout as L     # noqa: E402

FAILS = []
CFG = C.preset("gb9704")
FM = {"body": "仿宋", "title": "宋体", "h1": "黑体", "h2": "楷体",
      "latin": "Times New Roman"}


def eq(name, got, want):
    ok = got == want
    print("  %s %s：%r" % ("✓" if ok else "✗", name, got))
    if not ok:
        FAILS.append("%s（得到 %r，应为 %r）" % (name, got, want))


def spec(kind, text="", graphic=False):
    return L.paragraph_spec(kind, CFG, FM, text, graphic)


def main():
    nb = float(CFG["size_body"])
    nt = float(CFG["size_title"])
    # 「空一行」的期望值必须和 gw_layout.one_line 同一套换算：先落到 twips（1/20 pt）
    # 再换回磅，否则 28.99 会被算成 28.99 而实际写下的是 28.95（580 twips）。
    one = ((int(float(CFG["line_value"]) * 20) / 20.0)
           if CFG["line_mode"] == "fixed" else nb * 1.5)

    s = spec("body")
    eq("正文两端对齐", s["align"], L.JUSTIFY)
    eq("正文首行缩 2 字", s["first"], CFG["indent_chars"])
    eq("正文字号", s["size"], nb)
    eq("正文左缩进不设", s["left"], None)

    s = spec("title", "关于进一步加强全区机关公文格式规范管理工作有关事项的紧急通知")
    eq("标题居中", s["align"], L.CENTER)
    eq("标题段后一个行高", s["after"], one)
    eq("标题字号", s["size"], nt)
    eq("标题用标题字体", s["font"], FM["title"])
    eq("标题左缩进清零", s["left"], 0)
    eq("标题走回行", isinstance(s["lines"], list), True)

    eq("标题续行居中", spec("title_cont")["align"], L.CENTER)
    eq("主送机关左对齐", spec("zhusong")["align"], L.LEFT)
    eq("主送左缩进清零", spec("zhusong")["left"], 0)

    eq("一级标题用 h1 字体", spec("h1")["font"], FM["h1"])
    eq("二级标题用 h2 字体", spec("h2")["font"], FM["h2"])
    eq("三级标题加粗", spec("h3")["bold"], CFG.get("h3_bold", True))
    eq("四级标题不加粗", spec("h4")["bold"], False)

    eq("附件说明段前空一行", spec("attach")["before"], one)
    eq("附件条目左缩 2 字", spec("attach_cont")["left"], CFG["indent_chars"])
    eq("附件正文另起页", spec("attach_page")["page_break"],
       bool(((CFG.get("要素") or {}).get("附件") or {}).get("另起页", True)))
    eq("附件标题居中", spec("attach_title")["align"], L.CENTER)

    eq("署名右对齐", spec("sign")["align"], L.RIGHT)
    eq("署名右空", spec("sign")["right"], CFG.get("sign_right_chars", 4))
    eq("署名段前空一行", spec("sign")["before"], one)
    eq("日期右空", spec("date")["right"], CFG.get("date_right_chars", 2))

    s = spec("note")
    eq("附注左空两字", s["left"], 2.0)
    eq("附注字号跟随正文", s["size"], nb)

    s = spec("body", "", True)
    eq("纯图片段居中", s["align"], L.CENTER)
    eq("纯图片段单倍行距", s["tight"], True)
    eq("纯图片段类型保持 figure", s["figure"], True)
    eq("纯图片段段后留一行", s["after"], one)

    # 版式层必须是纯的：只依赖 gw_title 与标准库 re。
    # 注：re 用于图表题注（`图 1` / `表 2`）与有序列表悬挂缩进的纯文本识别，
    # 不引入文档对象依赖，与「只依赖 gw_title」的纯度要求不冲突。
    with io.open(os.path.join(SRC, "wengao", "doc", "gw_layout.py"), encoding="utf-8") as f:
        src = f.read()
    imports = [l.strip() for l in src.split("\n") if l.strip().startswith(("import ", "from "))]
    eq("gw_layout 只依赖 gw_title 与 re", imports,
       ["import re", "from wengao.doc import gw_title as TITLE"])

    print("\n结果：%s" % ("全部通过" if not FAILS else
                        "失败 %d 项：\n  %s" % (len(FAILS), "\n  ".join(FAILS))))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
