# -*- coding: utf-8 -*-
"""结构识别的单元测试：只用假段落，不开 Word、不建 docx。

这是把识别拆到 gw_parse 的直接好处——以前这些判断藏在排版流程里，只能靠
"排完看结果"间接验证；现在喂几行文字就能确认它对不对。

跑法：cd 回归 && python test_parse.py
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "src"))

from wengao.doc import gw_parse as P   # noqa: E402

FAILS = []


class Para(object):
    """只提供 .text 的假段落，够 gw_parse 用了"""

    def __init__(self, text):
        self.text = text


def eq(name, got, want):
    good = got == want
    print("  %s %s：%r" % ("✓" if good else "✗", name, got))
    if not good:
        FAILS.append("%s（得到 %r，应为 %r）" % (name, got, want))


def kinds(paras, cfg=None, skip=None):
    ctx = P.build_context(paras, skip)
    out, prev = [], None
    for i, p in enumerate(paras):
        if not p.text.strip() or (skip and i in skip):
            out.append("-")
            continue
        k = P.classify(i, p.text, ctx, prev, cfg)
        out.append(k)
        prev = k
    return out, ctx


def main():
    # 1 完整一篇的骨架：标题 / 主送 / 三级标题 / 正文 / 署名 / 日期
    doc = [
        "关于进一步加强城区排水管网维护管理的通知",
        "各市州人民政府，省政府各部门：",
        "一、总体要求",
        "（一）指导思想。坚持以人民为中心的发展思想，把管网维护作为民生工程抓实抓好。",
        "1.明确责任",
        "具体内容若干，这里只作占位。",
        "某某省人民政府",
        "2026年12月15日",
    ]
    got, ctx = kinds([Para(t) for t in doc])
    eq("标题", got[0], "title")
    eq("主送机关", got[1], "zhusong")
    eq("一级标题", got[2], "h1")
    eq("首句二级标题", got[3], "h2")
    eq("三级标题", got[4], "h3")
    eq("正文", got[5], "body")
    eq("署名", got[6], "sign")
    eq("成文日期", got[7], "date")
    eq("标题下标", ctx["title_idx"], 0)
    eq("主送下标", ctx["zhu_idx"], 1)

    # 2 长标题拆成两段：第二段应算标题续行
    got, _ = kinds([Para(t) for t in [
        "关于印发某某省城市供水应急预案",
        "（2026—2030年）的通知",
        "各有关单位：",
        "正文。",
    ]])
    eq("标题续行", got[1], "title_cont")

    # 3 「根据……：」不是主送机关，是正文引子
    got, _ = kinds([Para(t) for t in [
        "关于做好冬季供暖保障工作的通知",
        "根据省政府统一部署，现将有关事项通知如下：",
        "正文第一段。",
    ]])
    eq("引子不当主送", got[1], "body")

    # 4 长句引条款按正文排，不当标题
    got, _ = kinds([Para(t) for t in [
        "关于某事的通知",
        "各有关单位：",
        "一、本通知所称排水设施，是指城市建成区内所有雨水、污水管道及其附属构筑物。",
    ]])
    eq("长句不当标题", got[2], "body")

    # 5 附件说明与附件条目
    got, _ = kinds([Para(t) for t in [
        "关于某事的通知",
        "各有关单位：",
        "正文。",
        "附件：1.任务分工表",
        "2.进度安排表",
    ]])
    eq("附件说明", got[3], "attach")
    eq("附件条目", got[4], "attach_cont")

    # 6 首句二级标题的切点：只切标题句，后面正文一个字不动
    t = "（一）水环境综合治理项目。共 7 个，总投资 3.2 亿元。"
    cut = P.inline_h2_cut(t, None)
    eq("切点位置", cut, t.index("共"))
    eq("切出的标题句", t[:cut], "（一）水环境综合治理项目。")
    eq("关掉开关就不切", P.inline_h2_cut(t, {"inline_h2": False}), 0)
    eq("整段只有一句不切", P.inline_h2_cut("（一）总体要求。", None), 0)

    # 7 主送机关的排除规则
    eq("通知如下：不是主送", P.is_zhusong("现将有关事项通知如下："), False)
    eq("各市州人民政府：是主送", P.is_zhusong("各市州人民政府："), True)
    eq("无冒号不是主送", P.is_zhusong("各市州人民政府"), False)

    # 8 空文档不炸
    ctx = P.build_context([])
    eq("空文档骨架", (ctx["title_idx"], ctx["zhu_idx"]), (None, None))

    # 9 带句号的三、四级标题按标题排（批次 03 修正；开关在「识别.标题可带句末标点」）
    got, _ = kinds([Para(t) for t in [
        "关于某事的通知", "各有关单位：", "1.明确责任。", "正文。",
    ]])
    eq("带句号的三级标题", got[2], "h3")
    saved = P.CFG.IDENT["标题可带句末标点"]
    try:
        P.CFG.IDENT["标题可带句末标点"] = False
        got, _ = kinds([Para(t) for t in [
            "关于某事的通知", "各有关单位：", "1.明确责任。", "正文。",
        ]])
        eq("关掉开关带回老口径", got[2], "body")
    finally:
        P.CFG.IDENT["标题可带句末标点"] = saved

    print("\n结果：%s" % ("全部通过" if not FAILS else "失败 %d 项：\n  %s" % (len(FAILS), "\n  ".join(FAILS))))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
