# -*- coding: utf-8 -*-
"""REQ-22：请示 / 函 / 纪要三个文种各跑一遍，认对了、不误报、版式对。

验的是四件事：
  1. 三个文种都能排出来，识别结果符合文种特征（请示有主送与署名、函标题认得、纪要有名单段）；
  2. 校验不误报：三份都没有不合规项（纪要按会议纪要格式豁免主送/署名/日期）；
  3. 名单段顶格：roster 首行缩进 0，正文仍是 2 字；
  4. 「×××函」版头与「关于……的函」标题不再混淆，普通通知不会被当成纪要。

用法：python test_doc_types.py
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))

import docx                     # noqa: E402

from wengao.check import gw_check as C            # noqa: E402
from wengao.doc import gw_engine as E           # noqa: E402
from wengao.doc import gw_layout as LAY         # noqa: E402

样稿 = os.path.join(HERE, "样稿")
输出 = os.path.join(os.environ.get("TEMP", "."), "gw_doc_types")
结果 = []


def 查(项, 实得, 期望=True):
    通过 = 实得 == 期望
    结果.append((项, 通过, 实得, 期望))
    print("  %s %s（%r）" % ("✓" if 通过 else "✗", 项, 实得))


def 排版(name):
    src = os.path.join(样稿, name)
    os.makedirs(输出, exist_ok=True)
    dst = os.path.join(输出, name)
    cfg = dict(E.PRESETS["gb9704"])
    cfg["header"] = {"enabled": False}
    日志 = []
    E.format_docx(src, dst, cfg, fonts=E.installed_fonts(), log=lambda s, *a: 日志.append(str(s)))
    kinds = {}
    for ln in 日志:
        if "识别结果" in ln:
            for part in ln.split("：", 1)[1].split("、"):
                k, _, n = part.strip().partition(" ")
                kinds[k] = int(n.replace("段", "") or 0)
    return dst, cfg, kinds


def 种类(rep):
    return getattr(rep, "_kind_of", {})


def main():
    print("一、三个文种都排得出来、认得出")
    请示, cfg, k1 = 排版("13-请示.docx")
    查("请示：认到主送机关", k1.get("zhusong", 0) >= 1)
    查("请示：认到署名与日期", k1.get("sign", 0) >= 1 and k1.get("date", 0) >= 1)
    查("请示：认到附注（联系人）", k1.get("note", 0) >= 1)

    函, _cfg, k2 = 排版("14-函.docx")
    查("函：认到标题（不再被当版头）", k2.get("title", 0) == 1)
    查("函：认到主送机关与署名", k2.get("zhusong", 0) >= 1 and k2.get("sign", 0) >= 1)

    纪要, _cfg, k3 = 排版("15-纪要.docx")
    查("纪要：认到标题", k3.get("title", 0) == 1)
    查("纪要：认出四条名单/分送", k3.get("roster", 0) == 4)
    查("纪要：没有主送机关", k3.get("zhusong", 0) == 0)

    print("二、校验不误报")
    for name, path in (("请示", 请示), ("函", 函), ("纪要", 纪要)):
        rep = C.check_docx(path, cfg=cfg, preset_key="gb9704")
        查("%s：0 项不合规（%s）" % (name, rep.verdict), rep.count(C.ERR), 0)
    纪要rep = C.check_docx(纪要, cfg=cfg, preset_key="gb9704")
    查("纪要：报「会议纪要格式」通过项",
       any(i["group"] == "要素" and "纪要" in i["title"] for i in 纪要rep.items))

    print("三、名单段顶格，正文仍缩进两字")
    fm = {"body": "仿宋", "title": "宋体", "h1": "黑体", "h2": "楷体"}
    r = LAY.paragraph_spec("roster", cfg, fm, "出席：李××、张××")
    b = LAY.paragraph_spec("body", cfg, fm, "正文段落")
    查("roster 首行缩进 0", r["first"], 0)
    查("roster 左缩进 0", r["left"], 0)
    查("body 首行缩进 2 字", b["first"], 2)

    print("四、函版头与标题、纪要与其他文种不串")
    查("「关于……的函」不算版头", C._cover_like(None, "关于申请追加经费的函"), False)
    查("「××市统计局函」算版头", C._cover_like(None, "××市统计局函"), True)
    查("「×××人民政府文件」算版头", C._cover_like(None, "深圳市×××人民政府文件"), True)
    查("普通通知标题不算版头", C._cover_like(None, "关于开展公文格式自查的通知"), False)

    d13 = docx.Document(请示)
    d15 = docx.Document(纪要)
    查("请示不被当纪要", C._is_minutes(d13.paragraphs,
        list(range(len(d13.paragraphs))), {"title_idx": 0}), False)
    查("纪要被认出", C._is_minutes(d15.paragraphs,
        list(range(len(d15.paragraphs))), {"title_idx": 0}), True)

    失败 = [x for x in 结果 if not x[1]]
    print("")
    if 失败:
        print("不通过 %d 项：" % len(失败))
        for 项, _ok, 实得, 期望 in 失败:
            print("  ✗ %s：实得 %r，期望 %r" % (项, 实得, 期望))
        return 1
    print("结果：全部通过（%d 项）" % len(结果))
    return 0


if __name__ == "__main__":
    sys.exit(main())
