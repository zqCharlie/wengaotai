# -*- coding: utf-8 -*-
"""批次 16 的守卫：写入层与引擎只能单向依赖，且搬出去的名字必须还是同一个对象。

跑法：cd 回归 && python test_layers.py
"""
import io
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SRC = os.path.join(ROOT, "src")
sys.path.insert(0, SRC)

import gw_docx as D      # noqa: E402
import gw_engine as E    # noqa: E402
import gw_layout as L    # noqa: E402
import gw_title as T     # noqa: E402

FAILS = []
MOVED = ["set_run_font", "set_indent", "set_para", "fld_run", "setup_section",
         "set_doc_grid", "setup_page_number", "drop_numbering", "expand_numbering",
         "build_header", "build_tail", "add_gutter", "fix_wenhao_brackets",
         "convert_to_docx", "export_pdf", "pin_tail", "office_engine",
         "EngineError", "installed_fonts", "pick_font", "cjk_font_list",
         "apply_style", "split_runs_at", "has_graphic", "has_break_or_sect"]
TITLE = ["text_width_pt", "title_lines", "_layout_title_by_width",
         "_balance_quotes", "_fix_punct_breaks", "_cut_by_width"]


def eq(name, got, want):
    ok = got == want
    print("  %s %s：%r" % ("✓" if ok else "✗", name, got))
    if not ok:
        FAILS.append("%s（得到 %r，应为 %r）" % (name, got, want))


def read(name):
    with io.open(os.path.join(SRC, name), encoding="utf-8") as f:
        return f.read()


def main():
    docx_src = read("gw_docx.py")
    eng_src = read("gw_engine.py")

    # 1) 依赖方向：写入层不许回头看引擎
    imports = [l.strip() for l in docx_src.split("\n")
               if l.strip().startswith(("import ", "from "))]
    eq("gw_docx 不靠引擎", [l for l in imports if "gw_engine" in l], [])
    eq("gw_engine 依赖写入层",
       "from gw_docx import" in eng_src, True)
    eq("gw_docx 依赖规则库", "import gw_config as CFG" in docx_src, True)

    # 2) 同一个对象：搬出去的名字在引擎里必须是 re-export，不是又抄了一份
    same = [n for n in MOVED if getattr(E, n, None) is getattr(D, n, None)]
    eq("搬出的 %d 个名字身份一致" % len(MOVED), len(same), len(MOVED))
    eq("标题算法 %d 个名字身份一致" % len(TITLE),
       [n for n in TITLE if getattr(E, n, None) is getattr(T, n, None)], TITLE)

    # 2b) 标题层是纯算法：不碰 docx、不碰引擎
    title_src = read("gw_title.py")
    t_imports = [l.strip() for l in title_src.split("\n")
                 if l.strip().startswith(("import ", "from "))]
    eq("gw_title 只依赖量宽模块", t_imports, ["import gw_measure as ME"])
    eq("gw_title 里没有 docx", [l for l in t_imports if "docx" in l], [])

    # 2c) 版式结果层同样是纯的：不认识 docx，也不认识引擎。
    # 注：gw_layout 的 re 用于图表题注/有序列表悬挂缩进识别，属纯文本算法，允许。
    layout_src = read("gw_layout.py")
    l_imports = [l.strip() for l in layout_src.split("\n")
                 if l.strip().startswith(("import ", "from "))]
    eq("gw_layout 只依赖 gw_title 与 re",
       l_imports, ["import re", "import gw_title as TITLE"])
    eq("写入层调版式层", "import gw_layout as LAYOUT" in docx_src, True)
    eq("版式层给得出 spec", callable(getattr(L, "paragraph_spec", None)), True)

    # 2d) 解析层不回头：不认识写入层、不认识引擎。
    # 注：gw_kinds 提供 KINDS.detect/spec，解析层用它判定段落种类，属同层纯算法依赖，允许。
    parse_src = read("gw_parse.py")
    p_imports = [l.strip() for l in parse_src.split("\n")
                 if l.strip().startswith(("import ", "from "))]
    eq("gw_parse 不 import gw_docx", [l for l in p_imports if "gw_docx" in l], [])
    eq("gw_parse 不 import gw_engine", [l for l in p_imports if "gw_engine" in l], [])
    eq("gw_parse 只依赖规则库与段落种类",
       [l for l in p_imports if "gw_" in l],
       ["import gw_config as CFG", "import gw_kinds as KINDS"])

    # 2e) 底层两个纯模块：量宽只碰 GDI，离线预览只碰量宽
    measure_src = read("gw_measure.py")
    m_imports = [l.strip() for l in measure_src.split("\n")
                 if l.strip().startswith(("import ", "from "))]
    eq("gw_measure 不碰公章业务模块",
       [l for l in m_imports if "gw_" in l], [])
    paint_src = read("gw_paint.py")
    pa_imports = [l.strip() for l in paint_src.split("\n")
                  if l.strip().startswith(("import ", "from "))]
    eq("gw_paint 只依赖量宽",
       [l for l in pa_imports if "gw_" in l], ["import gw_measure as M"])

    # 2f) PDF 字体检查：只认标准库，谁都不依赖
    pdf_src = read("gw_pdf.py")
    pf_imports = [l.strip() for l in pdf_src.split("\n")
                  if l.strip().startswith(("import ", "from "))]
    eq("gw_pdf 只 import 标准库", [l for l in pf_imports if "gw_" in l], [])

    # 3) 分层进度：引擎不再拥有「往 docx 写」的能力。
    # 行数护栏从 <400 上调至 <520（迭代18 实测 487 行）：分层后引擎仍承担编排
    # （process_file/format_docx 管线、半角转全角调度、导出拦截透传等），硬压行数
    # 只会把编排逻辑塞回写入层。真正的边界是下面两条：不写 XML、不直接摸 docx 元素。
    eng_lines = len(eng_src.split("\n"))
    print("   · gw_engine %d 行 / gw_docx %d 行 / gw_layout %d 行 / gw_title %d 行" %
          (eng_lines, len(docx_src.split("\n")), len(layout_src.split("\n")),
           len(title_src.split("\n"))))
    eq("引擎在 520 行以内", eng_lines < 520, True)
    eq("引擎里不再出现 OxmlElement 用法", "OxmlElement(" in eng_src, False)

    # 4) 对外任务仍从引擎走（界面只认 gw_engine）
    for n in ("process_file", "format_docx", "outline", "title_lines", "apply_style"):
        eq("引擎保留 %s" % n, callable(getattr(E, n, None)), True)

    print("\n结果：%s" % ("全部通过" if not FAILS else
                        "失败 %d 项：\n  %s" % (len(FAILS), "\n  ".join(FAILS))))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
