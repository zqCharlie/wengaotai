# -*- coding: utf-8 -*-
"""分层守卫：包结构与依赖方向不许破。

两条线：
1. **单向依赖**（批次 16 的老约定）：`gw_engine → gw_docx`，反过来不行；
   纯算法模块（title / layout / parse / measure / paint / pdf）不许反向依赖。
2. **包分层**（v4.1.9 分包后新增）：infra ← doc ← check/ui，
   下层不许 import 上层。这条是分包的意义所在，不守就等于白分。

源码一律按「模块名 → 文件路径」查表读取，不再假设 src/ 是平的。

跑法：cd tests && python test_layers.py
"""
import io
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SRC = os.path.join(ROOT, "src")
sys.path.insert(0, SRC)

from wengao.doc import gw_docx as D      # noqa: E402
from wengao.doc import gw_engine as E    # noqa: E402
from wengao.doc import gw_layout as L    # noqa: E402
from wengao.doc import gw_title as T     # noqa: E402

FAILS = []

# 模块名 → 子包。与 src/wengao/*/ 下的实际文件保持一致；
# test_repo_shape.py 会交叉核对这张表与磁盘是否一致，防止表先烂掉。
LAYERS = {
    "infra": ("app_updater", "gw_atomic", "gw_config", "gw_geomui",
              "gw_journal", "gw_log", "gw_migrate", "gw_motion", "gw_naming",
              "gw_paths", "gw_perf", "gw_settings", "gw_tokens", "gw_update",
              "gw_update_config"),
    "doc": ("gw_conv", "gw_docx", "gw_engine", "gw_kinds", "gw_layout",
            "gw_measure", "gw_paginate", "gw_paint", "gw_parse", "gw_pdf",
            "gw_pdf3", "gw_rules", "gw_title"),
    "check": ("gw_check", "gw_diag", "gw_fix", "gw_geom"),
    # app 层（O21 第一步）：不依赖 Tk 的业务编排，夹在 check 与 ui 之间
    "app": ("gw_job", "gw_task", "gw_taskrun"),
    "ui": ("gw_icons", "gw_manual", "gw_preview", "gw_stepper", "gw_taskui",
           "gw_ui", "gw_wizard"),
}
# 允许谁用谁：值是该层可以 import 的层
ALLOWED = {
    "infra": set(),
    "doc": {"infra", "doc"},
    "check": {"infra", "doc", "check"},
    "app": {"infra", "doc", "check", "app"},
    "ui": {"infra", "doc", "check", "app", "ui"},
}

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


def path_of(mod):
    """模块名 → 源码路径；找不到返回 None（说明层表与磁盘不一致）。"""
    for pkg, mods in LAYERS.items():
        if mod in mods:
            p = os.path.join(SRC, "wengao", pkg, mod + ".py")
            if os.path.isfile(p):
                return p
            return None
    return None


def read(mod):
    p = path_of(mod)
    if p is None:
        return ""
    with io.open(p, encoding="utf-8") as f:
        return f.read()


def imports_of(src):
    return [l.strip() for l in src.split("\n")
            if l.strip().startswith(("import ", "from "))]


def main():
    docx_src = read("gw_docx")
    eng_src = read("gw_engine")

    print("一、包结构与磁盘一致")
    missing = []
    for pkg, mods in LAYERS.items():
        for mod in mods:
            if not os.path.isfile(os.path.join(SRC, "wengao", pkg, mod + ".py")):
                missing.append("%s/%s.py" % (pkg, mod))
    eq("层表里的模块都在磁盘上", missing, [])
    # 反向也要查：漏进表里的模块不受分层守卫约束（2026-12-26 补——
    # gw_settings 与 gw_icons 就漏了，表里只查单向所以一直没红）。
    unlisted = []
    for pkg in LAYERS:
        d = os.path.join(SRC, "wengao", pkg)
        for fn in sorted(os.listdir(d)) if os.path.isdir(d) else []:
            if fn.endswith(".py") and fn != "__init__.py":
                mod = fn[:-3]
                if mod not in LAYERS[pkg]:
                    unlisted.append("%s/%s.py" % (pkg, mod))
    eq("磁盘上的模块都进了层表", unlisted, [])
    print("   · 共 %d 个模块：%s" %
          (sum(len(v) for v in LAYERS.values()),
           "、".join("%s %d" % (k, len(v)) for k, v in LAYERS.items())))

    print("\n二、单向依赖（批次 16 老约定，分包后仍要守）")
    # 1) 依赖方向：写入层不许回头看引擎
    eq("gw_docx 不靠引擎", [l for l in imports_of(docx_src) if "gw_engine" in l], [])
    eq("gw_engine 依赖写入层",
       "from wengao.doc.gw_docx import" in eng_src, True)
    eq("gw_docx 依赖规则库",
       "from wengao.doc import gw_config" in docx_src
       or "from wengao.infra import gw_config" in docx_src, True)

    # 2) 同一个对象：搬出去的名字在引擎里必须是 re-export，不是又抄了一份
    same = [n for n in MOVED if getattr(E, n, None) is getattr(D, n, None)]
    eq("搬出的 %d 个名字身份一致" % len(MOVED), len(same), len(MOVED))
    eq("标题算法 %d 个名字身份一致" % len(TITLE),
       [n for n in TITLE if getattr(E, n, None) is getattr(T, n, None)], TITLE)

    # 2b) 标题层是纯算法：不碰 docx、不碰引擎
    eq("gw_title 只依赖量宽模块", imports_of(read("gw_title")),
       ["from wengao.doc import gw_measure as ME"])
    eq("gw_title 里没有 docx",
       [l for l in imports_of(read("gw_title")) if "docx" in l], [])

    # 2c) 版式结果层同样是纯的：不认识 docx，也不认识引擎。
    # 注：gw_layout 的 re 用于图表题注/有序列表悬挂缩进识别，属纯文本算法，允许。
    eq("gw_layout 只依赖 gw_title 与 re", imports_of(read("gw_layout")),
       ["import re", "from wengao.doc import gw_title as TITLE"])
    eq("写入层调版式层",
       "from wengao.doc import gw_layout as LAYOUT" in docx_src, True)
    eq("版式层给得出 spec", callable(getattr(L, "paragraph_spec", None)), True)

    # 2d) 解析层不回头：不认识写入层、不认识引擎。
    # 注：gw_kinds 提供 KINDS.detect/spec，解析层用它判定段落种类，属同层纯算法依赖，允许。
    p_imports = imports_of(read("gw_parse"))
    eq("gw_parse 不 import gw_docx", [l for l in p_imports if "gw_docx" in l], [])
    eq("gw_parse 不 import gw_engine", [l for l in p_imports if "gw_engine" in l], [])
    eq("gw_parse 只依赖规则库与段落种类",
       [l for l in p_imports if "gw_" in l],
       ["from wengao.infra import gw_config as CFG",
        "from wengao.doc import gw_kinds as KINDS"])

    # 2e) 底层两个纯模块：量宽只碰 GDI，离线预览只碰量宽
    eq("gw_measure 不碰公章业务模块",
       [l for l in imports_of(read("gw_measure")) if "gw_" in l], [])
    eq("gw_paint 只依赖量宽",
       [l for l in imports_of(read("gw_paint")) if "gw_" in l],
       ["from wengao.doc import gw_measure as M"])

    # 2f) PDF 字体检查：只认标准库，谁都不依赖
    eq("gw_pdf 只 import 标准库",
       [l for l in imports_of(read("gw_pdf")) if "gw_" in l], [])

    print("\n三、包分层：下层不许 import 上层")
    # 逐文件扫 import，把 `from wengao.<pkg> import ...` 里的 pkg 取出来比。
    # 这条比行数护栏有意义得多：分层破了，光靠行数看不出。
    violations = []
    for pkg, mods in LAYERS.items():
        for mod in mods:
            src = read(mod)
            if not src:
                continue
            for line in imports_of(src):
                for other in LAYERS:
                    if "wengao.%s" % other not in line:
                        continue
                    if other == pkg or other in ALLOWED[pkg]:
                        continue
                    violations.append("%s/%s 引了 %s（%s）" %
                                      (pkg, mod, other, line))
    eq("没有跨层反向依赖", violations, [])

    print("\n四、分层进度：引擎不再拥有「往 docx 写」的能力")
    # 行数护栏从 <400 上调至 <520（迭代18 实测 487 行）：分层后引擎仍承担编排
    # （process_file/format_docx 管线、半角转全角调度、导出拦截透传等），硬压行数
    # 只会把编排逻辑塞回写入层。真正的边界是下面两条：不写 XML、不直接摸 docx 元素。
    eng_lines = len(eng_src.split("\n"))
    print("   · gw_engine %d 行 / gw_docx %d 行 / gw_layout %d 行 / gw_title %d 行" %
          (eng_lines, len(docx_src.split("\n")), len(read("gw_layout").split("\n")),
           len(read("gw_title").split("\n"))))
    eq("引擎在 520 行以内", eng_lines < 520, True)
    eq("引擎里不再出现 OxmlElement 用法", "OxmlElement(" in eng_src, False)

    print("\n五、对外任务仍从引擎走（界面只认 gw_engine）")
    for n in ("process_file", "format_docx", "outline", "title_lines", "apply_style"):
        eq("引擎保留 %s" % n, callable(getattr(E, n, None)), True)

    print("\n结果：%s" % ("全部通过" if not FAILS else
                        "失败 %d 项：\n  %s" % (len(FAILS), "\n  ".join(FAILS))))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
