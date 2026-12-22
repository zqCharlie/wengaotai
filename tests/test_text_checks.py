# -*- coding: utf-8 -*-
"""批次 20：文字口径校验（文号年份、序号连续、标点习惯、主送冒号、段中空格）的断言。

手造两份稿：一份「毛病齐全」，一份「干净」，看校验器报的与不报的对不对。

跑法：cd 回归 && python test_text_checks.py
"""
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))

from docx import Document                            # noqa: E402
from docx.enum.text import WD_ALIGN_PARAGRAPH as AL  # noqa: E402
from docx.shared import Pt                           # noqa: E402

from wengao.check import gw_check as CK                                # noqa: E402
from wengao.infra import gw_config as C                                # noqa: E402

FAILS = []
CFG = C.preset("gb9704")

BAD = [
    ("关于进一步加强全区公文格式规范管理工作的通知", "title"),
    ("深府〔2025〕15号", "wen"),
    ("各区人民政府", "zs"),
    ("一、总体要求", "h1"),
    ("各单位要按本标准执行。(一)先自查。", "body"),
    ("二、主要任务", "h1"),
    ("四、工作要求", "h1"),
    ("任务要落地。。不得推诿、。", "body"),
    ("深圳市×××人民政府办公室", "sign"),
    ("2026年12月15日", "date"),
]

GOOD = [
    ("关于进一步加强全区公文格式规范管理工作的通知", "title"),
    ("深府〔2026〕15号", "wen"),
    ("各区人民政府：", "zs"),
    ("一、总体要求", "h1"),
    ("各单位要按本标准执行（一）先自查，增长 3.5% 以上。", "body"),
    ("二、主要任务", "h1"),
    ("三、工作要求", "h1"),
    ("（一）加强领导", "h2"),
    ("（二）压实责任", "h2"),
    ("1.明确分工", "h3"),
    ("2.跟踪问效", "h3"),
    ("深圳市×××人民政府办公室", "sign"),
    ("2026年12月15日", "date"),
]


def eq(name, got, want):
    ok = got == want
    print("  %s %s：%r" % ("✓" if ok else "✗", name, got))
    if not ok:
        FAILS.append("%s（得到 %r，应为 %r）" % (name, got, want))


def near(name, cond, note=""):
    print("  %s %s%s" % ("✓" if cond else "✗", name, ("：" + note) if note else ""))
    if not cond:
        FAILS.append(name + ("（" + note + "）" if note else ""))


def build(rows, tag):
    path = os.path.join(tempfile.gettempdir(), "gw_text_%s.docx" % tag)
    doc = Document()
    for text, kind in rows:
        p = doc.add_paragraph()
        r = p.add_run(text)
        r.font.size = Pt(22 if kind == "title" else 16)
        if kind == "title":
            p.alignment = AL.CENTER
    doc.save(path)
    return path


def check(rows, tag):
    path = build(rows, tag)
    rep = CK.check_docx(path, cfg=CFG, preset_key="gb9704")
    return {i["title"]: i for i in rep.items}, rep


def main():
    print("一、毛病齐全的稿子")
    got, rep = check(BAD, "bad")
    it = got.get("文号年份与成文日期不一致")
    near("报了文号年份不一致", it is not None and it["level"] == "err",
         (it or {}).get("detail", "没报"))
    it = got.get("序号不连续")
    near("报了序号不连续", it is not None and it["level"] == "warn",
         (it or {}).get("detail", "没报"))
    near("序号差一被指出来", it is not None and "「四」" in it["detail"]
         and "「三」" in it["detail"])
    it = got.get("标点重复连用")
    near("报了标点重复", it is not None and it["level"] == "warn")
    it = got.get("中文里用了半角括号")
    near("报了半角括号", it is not None and it["level"] == "warn")
    it = got.get("主送机关末尾没有冒号")
    near("报了主送缺冒号", it is not None and it["level"] == "warn")

    print("\n二、干净稿子不该误报")
    got, rep = check(GOOD, "good")
    for title in ("文号年份与成文日期不一致", "序号不连续", "标点重复连用",
                  "中文里用了半角括号", "中文里用了半角引号", "主送机关末尾没有冒号",
                  "段中用全角空格对位"):
        eq("没有「%s」" % title, title in got, False)
    eq("主送冒号通过项在", "主送机关收尾冒号" in got, True)
    eq("三级标题连号不报", "序号不连续" in got, False)

    print("\n三、边界：数字比点不算半角标点")
    only = GOOD + [("占比提高 12.5%，其中 3.14 个百分点来自一线。", "body")]
    got, rep = check(only, "num")
    eq("小数不误报半角标点", "中文里混用半角标点" in got, False)
    near("也没有半角括号误报", "中文里用了半角括号" not in got)

    print("\n四、真样例回归")
    sample = os.path.join(ROOT, "samples", "示例-下行文.docx")
    if os.path.exists(sample):
        rep = CK.check_docx(sample, cfg=CFG, preset_key="gb9704")
        titles = {i["title"] for i in rep.items}
        for title in ("文号年份与成文日期不一致", "标点重复连用", "中文里用了半角括号"):
            eq("样例没有「%s」" % title, title in titles, False)
    else:
        print("  - 缺示例稿，跳过")

    print("\n结果：%s" % ("全部通过" if not FAILS else
                        "失败 %d 项：\n  %s" % (len(FAILS), "\n  ".join(FAILS))))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
