# -*- coding: utf-8 -*-
"""结构识别：只看文字，不碰 docx。

这一层回答两个问题——这段是什么（标题 / 主送 / 一级标题 / 二级标题 / 署名 / 日期 / 正文），
以及整篇的骨架在哪（标题在第几段、主送在第几段、结尾哪几段是署名和日期）。

刻意保持"纯函数"：输入是段落对象（只要有 .text 就行）和文字，输出是字符串、
字典、整数。不写 XML、不改段落、不读规则文件以外的外部状态。这样识别逻辑可以单独
测、可以喂假数据，也不用担心它把文档改坏。

引擎（gw_engine）负责按识别结果改格式，校验器（gw_check）也复用这里的判断——
两边看到的"这是什么段"必须是同一套答案，否则排版和校验会互相打架。
"""

import re

from wengao.infra import gw_config as CFG
from wengao.doc import gw_kinds as KINDS

# ---------------------------------------------------------------- 段落开头形态
RE_H1 = re.compile(r"^\s*[一二三四五六七八九十百]+\s*、")
RE_H2 = re.compile(r"^\s*[（(]\s*[一二三四五六七八九十百]+\s*[）)]")
RE_H3 = re.compile(r"^\s*\d{1,2}\s*[.．、](?!\d)")
RE_H4 = re.compile(r"^\s*[（(]\s*\d{1,2}\s*[）)]")
# 段落首句就是二级标题：（一）水环境综合治理项目。后面紧跟正文（同一段里）
# 「」里最多 38 个字，避免把正文里长的括注句误判成标题
RE_H2_SENT = re.compile(r"^[（(]\s*[一二三四五六七八九十百]+\s*[）)][^。；！？]{0,38}。")
# 整段就是一句「（一）……。」，没有后续正文——这种按普通二级标题排
RE_H2_ONLY = re.compile(r"^[（(]\s*[一二三四五六七八九十百]+\s*[）)][^。；！？]{1,38}。\s*$")

# ---------------------------------------------------------------- 日期与文号
RE_DATE = re.compile(
    r"^\s*(\d{4}|[〇零一二三四五六七八九]{4})\s*年.*?(\d{1,2}|[一二三四五六七八九十]{1,3})\s*月"
    r".*?(\d{1,2}|[一二三四五六七八九十]{1,3})\s*日\s*$"
)
RE_DATE_ISO = re.compile(r"^\s*\d{4}\s*[-/.]\s*\d{1,2}\s*[-/.]\s*\d{1,2}\s*$")
RE_WENHAO = re.compile(r"^\s*.{0,16}[〔\[]\s*\d{4}\s*[〕\]]\s*\d{1,4}\s*号\s*$")
# 版头里的非红字要素（上行文最常见：份号、密级★期限、紧急程度、文号、签发人、单独一个★）
RE_FENHAO = re.compile(r"^\s*\d{6}\s*$")
RE_MIJI = re.compile(r"^\s*(绝密|机密|秘密)\s*(★\s*[0-9]+\s*年?)?\s*$")
RE_JINJI = re.compile(r"^\s*(特急|加急|平急)\s*$")
RE_STAR = re.compile(r"^\s*[★☆]\s*$")
# 文号后面常常接一个制表符再写「签发人：张××」，所以这里不收尾锚点，只认开头
RE_WENHAO_HEAD = re.compile(r"^\s*.{0,16}[〔\[]\s*\d{4}\s*[〕\]]\s*\d{1,4}\s*号")

# ---------------------------------------------------------------- 法定要素
# 附件正文的页首标识：整段只有「附件」「附件1」，不带说明文字。
# 「附件：」后面跟着「1.×××」是附件说明，不是页首标识，靠有没有冒号区分。
RE_ATTACH_PAGE = re.compile(r"^附件\s*[0-9０-９]{0,2}\s*$")
RE_ATTACH_PAGE_N = re.compile(r"^附件\s*[0-9０-９]{1,2}\s*[：:]\s*$")
# 附注：整段用一对圆括号包起来（全角或半角），如「（此件公开发布）」
RE_NOTE = re.compile(r"^\s*[（(][^（()）]{1,58}[）)]\s*$")
# 会议纪要里的人头段：出席/请假/列席/分送/主持人/记录人，顶格起、不缩进
RE_ROSTER = re.compile(r"^\s*(出席|请假|列席|分送|主持人|记录人)\s*[：:]")
# 会议通过说明：「（2026年12月10日局党组会议通过）」「（×××会议审议通过）」。
# 它长得像附注，但是决议/决定的法定要素，居中排在正文之后，右对齐是错的。
RE_PASSED = re.compile(
    r"^\s*[（(][^（()）]{0,24}?第?[一二三四五六七八九十百\d]{1,4}次?会议"
    r"[^（()）]{0,12}?(通过|审议通过)[）)]\s*$")
RE_PASSED_ALT = re.compile(r"^\s*[（(][^（()）]{2,40}?会议[^（()）]{0,12}?通过[）)]\s*$")
# 公报类版头：「×××人民政府公报」独占一段，后面跟「2026年第12期」
RE_GAZETTE = re.compile(r"^\s*.{2,20}公报\s*$")
RE_GAZETTE_ISSUE = re.compile(r"^\s*\d{4}\s*年第?\s*\d+\s*期\s*$")

# ---------------------------------------------------------------- 词表
ORG_WORDS = ("局", "委", "办", "厅", "部", "院", "政府", "公司", "中心", "集团",
             "协会", "学校", "大学", "支队", "大队", "分局", "委员会", "办公室")
# 主送机关句不会这样开头（这些词开头的是正文里的"根据……："）
_ZHU_LEAD = ("根据", "按照", "依据", "现将", "为了", "为", "经", "遵照", "结合")
# 也不会这样结尾（"……通知："其实是"现将有关事项通知如下"的变体）
_ZHU_TAIL = ("如下", "以下", "通知", "意见", "要求", "安排", "计划", "方案", "情况")
# 句末标点：有这些说明是完整句子，不是标题或称谓
_SENT_END = ("。", "！", "？", "；", "：", "，", "、", ";", "!", "?", ",")

# ---------------------------------------------------------------- 字数阈值
# 这些"多长算短句"的判断散在各处最容易走样，所以集中成一组取名函数，
# 数值来自 规则\出厂规则.json 的「识别」，用户可以自己调。
def limits():
    """当前生效的识别阈值。每次现取，改规则立刻生效"""
    d = CFG.FACTORY["识别"]
    live = CFG.IDENT

    def t(key):
        return live.get(key, d[key])

    return {
        "title_max": float(t("标题最长字数")),
        "title_cont_max": float(t("标题续行最长字数")),
        "short_line": float(t("短行字数")),
        "heading_max": float(t("标题短句字数")),
        "zhu_max": float(t("主送机关最长字数")),
        "zhu_short": float(t("主送短行字数")),
        "sign_max": float(t("署名行字数")),
        "allow_period": bool(t("标题可带句末标点")),
    }


def sentence_end(t):
    return t.endswith(_SENT_END)


def is_heading(t):
    return bool(RE_H1.match(t) or RE_H2.match(t) or RE_H3.match(t) or RE_H4.match(t))


def is_zhusong(s):
    """判断一段是否为「主送机关」行（如：各市州人民政府，省政府各部门：）"""
    s = s.strip()
    if not s.endswith(("：", ":")):
        return False
    head = s[:-1].strip()
    if not head or len(head) > limits()["zhu_max"]:
        return False
    if head.startswith(_ZHU_LEAD) or head.endswith(_ZHU_TAIL):
        return False
    if head.startswith(("各", "所属", "有关", "全体", "各处", "各科")):
        return True
    if any(w in head for w in ORG_WORDS) and not re.search(r"[，,。；;！？]", head):
        return True
    return False


def is_header_part(text):
    """这一段是不是版头要素（份号 / 密级 / 紧急程度 / 文号 / 签发人 / 单独的★）。

    上行文开头常是这五六行，红头反而是黑色字之前、红字之后各有一段；
    只看「是不是红字」会把份号「000123」当成标题，后面整篇的骨架就全歪了。
    """
    t = (text or "").strip()
    if not t:
        return False
    if RE_FENHAO.match(t) or RE_MIJI.match(t) or RE_JINJI.match(t) or RE_STAR.match(t):
        return True
    if t.startswith("签发人"):
        return True
    return bool(RE_WENHAO_HEAD.match(t))


def header_lead(paras, red_idx=()):
    """开头属于版头的段落下标：红头、份号、密级、紧急、文号、签发人、★。

    原文版头保留时这几段一个字都不动——清缩进、刷对齐只对正文做，
    否则份号会被抹成顶格小字，看着像手误。
    """
    lead = set()
    for i, p in enumerate(paras):
        t = p.text.strip()
        if not t:
            continue
        if i in red_idx or is_header_part(t):
            lead.add(i)
        else:
            break
    return lead


def build_context(paras, skip=None, cfg=None):
    """找出整篇的骨架：标题段、标题续行、主送段、结尾的署名与日期段。

    返回 {"title_idx": 下标或 None, "title_cont": set, "zhu_idx": 下标或 None,
          "sign_idx": {下标: "sign" 或 "date"},
          "note_idx": set, "attach_page": set, "attach_title": set}
    """
    skip = skip or set()
    lim = limits()
    el = (cfg or {}).get("要素") or {}
    note_on = bool((el.get("附注") or {}).get("启用", True))
    attach_on = bool((el.get("附件") or {}).get("启用", True))
    ctx = {"title_idx": None, "title_cont": set(), "zhu_idx": None, "sign_idx": {},
           "note_idx": set(), "attach_page": set(), "attach_title": set()}
    idxs = [i for i, p in enumerate(paras) if p.text.strip() and i not in skip]
    if not idxs:
        return ctx

    # 开头的份号 / 密级 / 紧急程度 / 文号 / ★ 是版头要素，不是标题：
    # 跳过它们再找标题，否则「000123」会被当成标题，真标题降成正文
    while idxs and is_header_part(paras[idxs[0]].text):
        idxs.pop(0)
    # 公报类：报头「×××人民政府公报」+「2026年第12期」也是版头，不是标题。
    # 以前首段公报报头被当成标题，真标题（关于……的通知）降成 16 磅右对齐。
    while idxs and (RE_GAZETTE.match(paras[idxs[0]].text.strip())
                    or RE_GAZETTE_ISSUE.match(paras[idxs[0]].text.strip())):
        idxs.pop(0)
    if not idxs:
        return ctx

    first = idxs[0]
    t = paras[first].text.strip()
    if not is_heading(t) and len(t) <= lim["title_max"] and not sentence_end(t):
        ctx["title_idx"] = first
        # 标题被手工拆成两三个短段（常见于长标题），后续居中短行延续标题
        for i in idxs[1:4]:
            s = paras[i].text.strip()
            if is_heading(s) or len(s) > lim["title_cont_max"] or sentence_end(s):
                break
            if RE_DATE.match(s) or RE_DATE_ISO.match(s):
                break
            if any(w in s for w in ORG_WORDS) and len(s) <= lim["sign_max"]:
                break
            ctx["title_cont"].add(i)

    start = (ctx["title_idx"] + 1) if ctx["title_idx"] is not None else 0
    for i in idxs:
        if i < start or i in ctx["title_cont"]:
            continue
        s = paras[i].text.strip()
        if is_zhusong(s) or (len(s) <= lim["zhu_short"] and not sentence_end(s)
                             and s.startswith(("各", "所属", "有关", "全体", "各处", "各科"))):
            ctx["zhu_idx"] = i
        break

    for i in reversed(idxs[-6:]):
        s = paras[i].text.strip()
        if i in ctx["sign_idx"] or i == ctx["zhu_idx"] or i == ctx["title_idx"]:
            continue
        if RE_PASSED.match(s) or RE_PASSED_ALT.match(s):
            continue
        if RE_DATE.match(s) or RE_DATE_ISO.match(s):
            ctx["sign_idx"][i] = "date"
        elif (len(s) <= lim["sign_max"] and not sentence_end(s)
              and any(w in s for w in ORG_WORDS)):
            ctx["sign_idx"][i] = "sign"

    # 附注与附件会把日期挤出「末尾 6 段」，所以再按日期本身找回署名：
    # 全文最后一条日期上方 3 段之内，短行、带机关词、不带句末标点的，就是署名。
    all_dates = [i for i in idxs
                 if RE_DATE.match(paras[i].text.strip())
                 or RE_DATE_ISO.match(paras[i].text.strip())]
    if all_dates:
        last = all_dates[-1]
        for j in [x for x in idxs if last - 3 <= x < last]:
            if j in ctx["sign_idx"] or j == ctx["zhu_idx"] or j == ctx["title_idx"]:
                continue
            s = paras[j].text.strip()
            if RE_PASSED.match(s) or RE_PASSED_ALT.match(s):
                continue
            if (len(s) <= lim["sign_max"] and not sentence_end(s)
                    and any(w in s for w in ORG_WORDS)):
                ctx["sign_idx"][j] = "sign"

    # 附注：整段被一对圆括号包住的短段（「（此件公开发布）」这种），位于正文后半段。
    # 不要求前面一定有日期——日期常常落在末尾 6 段之外，那样就漏判了。
    dates = [i for i, k in ctx["sign_idx"].items() if k == "date"]
    anchor = max(dates) if dates else (ctx["zhu_idx"] if ctx["zhu_idx"] is not None else 0)
    for i in idxs:
        if not note_on:
            break
        if i <= anchor or i == ctx["title_idx"] or i in ctx["title_cont"]:
            continue
        tt = paras[i].text.strip()
        if RE_PASSED.match(tt) or RE_PASSED_ALT.match(tt):
            continue
        if RE_NOTE.match(tt):
            ctx["note_idx"].add(i)

    # 附件正文：整段只有「附件」「附件1」，后面紧跟的那一段是附件标题
    for i in idxs:
        if not attach_on:
            break
        s = paras[i].text.strip()
        if not (RE_ATTACH_PAGE.match(s) or RE_ATTACH_PAGE_N.match(s)):
            continue
        ctx["attach_page"].add(i)
        after = [j for j in idxs if j > i]
        if after:
            t = paras[after[0]].text.strip()
            if t and not sentence_end(t) and len(t) <= lim["title_cont_max"]:
                ctx["attach_title"].add(after[0])

    # 文种：先认整篇是哪个法定文种，再让校验器按该文种的要素序列查缺
    k = KINDS.detect(paras)
    ctx["kind"] = k["kind"]
    ctx["kind_name"] = k["name"]
    ctx["kind_conf"] = k["conf"]
    ctx["kind_cands"] = k["cands"]
    ctx["kind_why"] = k["why"]
    ctx["kind_spec"] = KINDS.spec(k["kind"])
    return ctx


def inline_h2_cut(text, cfg=None):
    """段落以「（一）……。」开头时，返回标题句的结束位置（字符数）；不是这种情况返回 0。

    只认短句：括号序号到第一个句号之间不超过 38 字，且整段不是只有这一句。
    这样「（一）水环境综合治理项目。共 7 个……」的标题句会单独按二级标题排，
    后面那句仍是正文，一个字都不动。
    """
    if cfg is not None and not cfg.get("inline_h2", True):
        return 0
    m = RE_H2_SENT.match(text or "")
    if not m:
        return 0
    if not text[m.end():].strip():
        return 0            # 整段就是这一句，按普通二级标题排即可
    return m.end()


def classify(idx, text, ctx, prev_kind=None, cfg=None):
    """给一段定性：title / title_cont / zhusong / sign / date / attach /
    attach_cont / attach_page / attach_title / note / h1..h4 / body"""
    t = text.strip()
    lim = limits()
    if idx in (ctx.get("attach_page") or ()):
        return "attach_page"
    if idx in (ctx.get("attach_title") or ()):
        return "attach_title"
    if idx in (ctx.get("note_idx") or ()):
        return "note"
    if ctx.get("title_idx") == idx:
        return "title"
    if idx in (ctx.get("title_cont") or ()):
        return "title_cont"
    if ctx["zhu_idx"] == idx:
        return "zhusong"
    if ctx["sign_idx"].get(idx):
        return ctx["sign_idx"][idx]
    # 会议纪要的名单/分送段：顶格、不缩进，别按正文排成「空两字」
    if RE_ROSTER.match(t):
        return "roster"
    # 会议通过说明：居中，不能当署名（含「局/委」等机关词也不能）
    if RE_PASSED.match(t) or RE_PASSED_ALT.match(t):
        return "passed"
    if t.startswith("附件") and ("：" in t or ":" in t) and len(t) <= lim["short_line"]:
        return "attach"
    if prev_kind in ("attach", "attach_cont") and len(t) <= lim["short_line"] and re.match(r"^\s*\d{1,2}\s*[.．、]\s*\S", t):
        return "attach_cont"
    # 首句即二级标题：「（一）水环境综合治理项目。共 7 个……」——整段按二级标题处理，
    # 标题句用楷体、其余仍用仿宋，由 apply_style 在同一段里分 run 排
    if RE_H2_SENT.match(t) and (cfg is None or cfg.get("inline_h2", True)):
        return "h2"
    # 标题都是短句：一、xxx 这种长句子多半是正文里引用条款，按正文排。
    # 「一、」「（一）」一律不带句号；「1.」「（1）」在开关打开时允许带句号——
    # 三级、四级标题写全句在公文里很常见，一级标题带句号多半是正文段落。
    base = len(t) <= lim["heading_max"] and not t.endswith(("；", "！", "？"))
    plain = base and not t.endswith("。")
    digit = base and (lim["allow_period"] or not t.endswith("。"))
    if plain and RE_H1.match(t):
        return "h1"
    if plain and RE_H2.match(t):
        return "h2"
    if digit and RE_H4.match(t):
        return "h4"
    if digit and RE_H3.match(t):
        return "h3"
    return "body"
