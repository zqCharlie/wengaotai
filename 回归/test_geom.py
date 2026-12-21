# -*- coding: utf-8 -*-
"""批次 19：几何校验（gw_geom）的断言。

量的是「渲染出来的样子」：纸面尺寸、版心四边、行距、页码。
用仓库里现成的示例 PDF，不重新排版；没有 PDF 的项自动跳过。

跑法：cd 回归 && python test_geom.py
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, HERE)

import gw_check as CK      # noqa: E402
import gw_config as C      # noqa: E402
import gw_geom as G        # noqa: E402

FAILS = []
PDF = os.path.join(ROOT, "示例", "示例-下行文.pdf")
PDF2 = os.path.join(ROOT, "示例", "示例-上行文.pdf")
CFG = C.preset("gb9704")
CFG["_check"] = dict(C.CHECK)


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

    if not os.path.exists(PDF):
        print("  - 缺 %s，跳过量化项" % os.path.basename(PDF))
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
    rows = G.check_pdf(os.path.join(ROOT, "示例", "根本没有.pdf"), dict(CFG))
    eq("缺 PDF 只记未检查", rows[0]["level"], "skip")

    print("\n六、接进校验器")
    rep = CK.check_docx(os.path.join(ROOT, "示例", "示例-下行文.docx"),
                        cfg=dict(CFG), preset_key="gb9704")
    geo = [i for i in rep.items if i["group"] == "几何"]
    eq("不传 PDF 时记一条跳过", len(geo), 1)
    eq("跳过项是未检查", geo[0]["level"], "skip")
    if os.path.exists(PDF2):
        rep = CK.check_docx(os.path.join(ROOT, "示例", "示例-上行文.docx"),
                            cfg=dict(CFG), preset_key="gb9704",
                            pdf=PDF2, geom_pages=2)
        geo = [i for i in rep.items if i["group"] == "几何"]
        eq("传 PDF 后有几何项", len(geo) >= 5, True)
        eq("几何里没有不合规", [i for i in geo if i["level"] == "err"], [])
        eq("同名 PDF 能被找到", CK.sibling_pdf(
            os.path.join(ROOT, "示例", "示例-上行文.docx")) is not None, True)

    return _finish()


def _verify_bad_rules():
    import gw_rules as R
    _data, _warns, errs = R.validate({"校验": {"越界容差_mm": 999}})
    return bool(errs), errs


def _finish():
    print("\n结果：%s" % ("全部通过" if not FAILS else
                        "失败 %d 项：\n  %s" % (len(FAILS), "\n  ".join(FAILS))))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
