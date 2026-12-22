# -*- coding: utf-8 -*-
"""批次 19：几何校验（gw_geom）的断言。

量的是「渲染出来的样子」：纸面尺寸、版心四边、行距、页码。

输入 PDF 的来源（质检第五节 S3 整改）：
  示例/ 里只放源 docx，不放生成物（PDF 属生成物、体积大且会过期）。
  所以这里不假定仓库里有 PDF，而是按需从示例 docx 现导一份到临时目录。
  本机没有 Word/WPS 才是真跳过（那时量化项无从量起），并且会把「跳过」
  记进结果，不再只是一行打印——避免出现「整段断言没跑，结论仍写全部通过」。

跑法：cd 回归 && python test_geom.py
"""
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, HERE)

from wengao.check import gw_check as CK      # noqa: E402
from wengao.infra import gw_config as C      # noqa: E402
from wengao.doc import gw_docx as D        # noqa: E402
from wengao.check import gw_geom as G        # noqa: E402

FAILS = []
SKIPPED = []
DOCX = os.path.join(ROOT, "samples", "示例-下行文.docx")
DOCX2 = os.path.join(ROOT, "samples", "示例-上行文.docx")
CFG = C.preset("gb9704")
CFG["_check"] = dict(C.CHECK)


def ensure_pdf(docx_path):
    """把示例 docx 导成 PDF 放进临时目录，返回路径；导不出来返回 None。

    先看仓库里有没有现成的（开发机历史产物），没有就现导——两条路都不写
    示例/ 目录，生成物一律落 %TEMP%，仓库里永远只有源 docx。
    """
    if not os.path.exists(docx_path):
        return None
    builtin = os.path.splitext(docx_path)[0] + ".pdf"
    if os.path.exists(builtin):
        return builtin
    out = os.path.join(tempfile.gettempdir(), "gw_geom_test",
                       os.path.splitext(os.path.basename(docx_path))[0] + ".pdf")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    if os.path.exists(out) and os.path.getsize(out) > 1024:
        return out                      # 同一次跑里第二遍直接复用
    try:
        D.export_pdf(docx_path, out)
    except Exception as exc:
        print("  · 导不出 PDF（%s）：%s" % (type(exc).__name__, exc))
        return None
    return out if os.path.exists(out) else None


PDF = ensure_pdf(DOCX)
PDF2 = ensure_pdf(DOCX2)


def eq(name, got, want):
    ok = got == want
    print("  %s %s：%r" % ("✓" if ok else "✗", name, got))
    if not ok:
        FAILS.append("%s（得到 %r，应为 %r）" % (name, got, want))


def near(name, got, want, tol):
    ok = abs(got - want) <= tol
    print("  %s %s：%s（应 %s ± %s）" % ("✓" if ok else "✗", name, got, want, tol))
    if not ok:
        FAILS.append("%s（得到 %s，应为 %s ± %s）" % (name, got, want, tol))


def items(pdf, cfg=None, pages=2):
    return G.check_pdf(pdf, dict(cfg or CFG), pages=pages)


def pick(rows, *keys):
    """条目标题里含任一关键词就算命中（同一项在不同结论下标题不同）"""
    for it in rows:
        if any(k in it["title"] for k in keys):
            return it
    return None


def main():
    print("一、规则判据")
    for key in ("行距容差_mm", "越界容差_mm", "采样页数", "页边距容差_mm"):
        eq("规则里有 %s" % key, key in C.CHECK, True)
    ok, msgs = _verify_bad_rules()
    eq("越界容差超范围被拒", ok, True)

    if not PDF:
        # 量化项一条都没跑，就不能对外说「全部通过」——那是最坏的一种绿：
        # 断言没执行、结论却是通过。这里必须留痕，并且退出码不为 0。
        SKIPPED.append("示例 docx 导不出 PDF（本机无 Word/WPS），二～五项量化断言未执行")
        print("  - 导不出示例 PDF，量化项未执行（不是通过）")
        return _finish()

    print("\n二、量一份真 PDF")
    got = G.measure(PDF, CFG, pages=2)
    eq("读到页数", got["pages"] >= 1, True)
    near("纸面宽 mm", got["paper_mm"][0], 210.0, 0.5)
    near("纸面高 mm", got["paper_mm"][1], 297.0, 0.5)
    near("行距 mm", got["sampled"][1]["pitch_mm"], got["want"]["pitch"], 0.3)
    eq("第 2 页有页脚墨迹", got["sampled"][1]["footer_bands"] > 0, True)

    print("\n三、正常稿不该报硬错")
    rows = items(PDF)
    eq("没有不合规", [i for i in rows if i["level"] == "err"], [])
    eq("纸面一项通过", pick(rows, "纸面")["level"], "ok")
    eq("左边距最差只到提示", pick(rows, "左边距", "左边框")["level"] in ("ok", "warn"), True)
    eq("行距一项通过", pick(rows, "行距")["level"], "ok")
    eq("页码一项通过", pick(rows, "页码")["level"], "ok")

    print("\n四、故意量错标准要能发现")
    wrong = dict(CFG, margins_mm=dict(CFG["margins_mm"], left=36.0))
    rows = items(PDF, wrong)
    eq("左边距报不合规", pick(rows, "左边距", "左边框")["level"], "err")
    wrong = dict(CFG, margins_mm=dict(CFG["margins_mm"], right=32.0))
    rows = items(PDF, wrong)
    eq("右边距报不合规", pick(rows, "右边距", "右边框")["level"], "err")
    wrong = dict(CFG, margins_mm=dict(CFG["margins_mm"], bottom=60.0))
    rows = items(PDF, wrong)
    eq("版心下沿报不合规", pick(rows, "底边距", "略压")["level"], "err")
    wrong = dict(CFG, line_mode="fixed", line_value=36.0)
    rows = items(PDF, wrong)
    eq("行距不符报提示", pick(rows, "行距")["level"], "warn")

    print("\n五、页码范围与缺件")
    rows = items(PDF, dict(CFG, page_numbers=False))
    eq("关掉页码就不查页码", pick(rows, "页码"), None)
    rows = G.check_pdf(os.path.join(ROOT, "samples", "根本没有.pdf"), dict(CFG))
    eq("缺 PDF 只记未检查", rows[0]["level"], "skip")

    print("\n六、接进校验器")
    rep = CK.check_docx(DOCX, cfg=dict(CFG), preset_key="gb9704")
    geo = [i for i in rep.items if i["group"] == "几何"]
    eq("不传 PDF 时记一条跳过", len(geo), 1)
    eq("跳过项是未检查", geo[0]["level"], "skip")
    if PDF2:
        rep = CK.check_docx(DOCX2, cfg=dict(CFG), preset_key="gb9704",
                            pdf=PDF2, geom_pages=2)
        geo = [i for i in rep.items if i["group"] == "几何"]
        eq("传 PDF 后有几何项", len(geo) >= 5, True)
        eq("几何里没有不合规", [i for i in geo if i["level"] == "err"], [])
        # sibling_pdf 找的是「同名 PDF 与 docx 放一起」；示例/ 现在只放源 docx，
        # 这里用临时目录造一对同名文件来验这条契约，不再依赖仓库里的生成物。
        pair = os.path.join(tempfile.gettempdir(), "gw_geom_test", "同名对")
        os.makedirs(pair, exist_ok=True)
        d2 = os.path.join(pair, "示例-上行文.docx")
        if not os.path.exists(d2):
            shutil.copyfile(DOCX2, d2)
        shutil.copyfile(PDF2, os.path.splitext(d2)[0] + ".pdf")
        eq("同名 PDF 能被找到", CK.sibling_pdf(d2) is not None, True)
    else:
        SKIPPED.append("示例-上行文.docx 导不出 PDF，第六项同名 PDF 契约未验")
        print("  - 无 PDF2，同名 PDF 契约未验")

    return _finish()


def _verify_bad_rules():
    from wengao.doc import gw_rules as R
    _data, _warns, errs = R.validate({"校验": {"越界容差_mm": 999}})
    return bool(errs), errs


def _finish():
    if SKIPPED:
        print("\n未执行：\n  - " + "\n  - ".join(SKIPPED))
    print("\n结果：%s" % (
        "全部通过" if not FAILS and not SKIPPED else
        "失败 %d 项：\n  %s" % (len(FAILS), "\n  ".join(FAILS)) if FAILS else
        "未跑完（%d 段未执行，见上）" % len(SKIPPED)))
    return 0 if not FAILS and not SKIPPED else 1


if __name__ == "__main__":
    sys.exit(main())
