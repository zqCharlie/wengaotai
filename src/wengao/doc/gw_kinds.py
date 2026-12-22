# -*- coding: utf-8 -*-
"""文种引擎：先定文种，再定段落序列。

v2.30 之前只有 classify()——它按"这段长得像什么"逐段猜，15 个文种互相污染。
这一层把顺序倒过来：**先认整篇是哪个法定文种，再按该文种的要素序列去要求段落**。
classify() 原样保留，作为置信度不足时的回退。

依据 GB/T 9704-2012 与《党政机关公文处理工作条例》第八条的 15 个法定文种。

设计约束：
- 纯函数，输入是文字列表（或段落对象，只要有 .text），不碰 docx、不碰规则数值；
- 输出必须带置信度和候选，**低于阈值时要求人来选，不许猜**；
- 文种的要素序列写在表里，校验器与引擎读同一张表（M0 铁律 3）。
"""

import re

# ---------------------------------------------------------------- 15 个法定文种
# seq: 必备要素；opt: 可选要素；no_zhu: 不写主送机关；no_wenhao: 不编发文字号
KINDS = {
    "决议": dict(name="决议", tail=("决议",), seq=("title", "passed", "body", "sign", "date")),
    "决定": dict(name="决定", tail=("决定",), seq=("title", "body", "sign", "date"), opt=("zhusong", "passed")),
    "命令": dict(name="命令（令）", tail=("命令", "令"), seq=("title", "body", "sign", "date"), no_zhu=True),
    "公报": dict(name="公报", tail=("公报",), seq=("title", "body"), no_zhu=True, no_wenhao=True),
    "公告": dict(name="公告", tail=("公告",), seq=("title", "body", "sign", "date"), no_zhu=True),
    "通告": dict(name="通告", tail=("通告",), seq=("title", "body", "sign", "date"), no_zhu=True),
    "意见": dict(name="意见", tail=("意见",), seq=("title", "zhusong", "body", "sign", "date")),
    "通知": dict(name="通知", tail=("通知",), seq=("title", "zhusong", "body", "sign", "date")),
    "通报": dict(name="通报", tail=("通报",), seq=("title", "zhusong", "body", "sign", "date")),
    "报告": dict(name="报告", tail=("报告",), seq=("title", "zhusong", "body", "sign", "date")),
    "请示": dict(name="请示", tail=("请示",), seq=("title", "zhusong", "body", "sign", "date"), one_zhu=True),
    "批复": dict(name="批复", tail=("批复",), seq=("title", "zhusong", "body", "sign", "date"), one_zhu=True),
    "议案": dict(name="议案", tail=("议案",), seq=("title", "zhusong", "body", "sign", "date")),
    "函": dict(name="函", tail=("函",), seq=("title", "zhusong", "body", "sign", "date"), one_zhu=True),
    "纪要": dict(name="纪要", tail=("纪要",), seq=("title", "body", "roster"), no_zhu=True, no_wenhao=True),
}

# 识别用的强特征（标题词尾）与弱特征（结构）
RE_ROSTER = re.compile(r"^\s*(出席|请假|列席|分送|主持人|记录人)\s*[：:]")
RE_WENHAO_ANY = re.compile(r"[〔\[]\s*\d{4}\s*[〕\]]\s*\d{1,4}\s*号")
RE_LING = re.compile(r"^\s*(第\s*\d+\s*号|.{2,20}人民政府令)\s*$")
RE_SIGN_PERSON = re.compile(r"^\s*(签署人|签发人)\s*[：:]")
RE_DATE_ONLY = re.compile(r"^\s*(\d{4}|[〇零一二三四五六七八九]{4})\s*年.*?\d{1,2}\s*月.*?\d{1,2}\s*日\s*$")


# 低置信时给的替代候选：同族文种（上行/下行/平行各成一组）
SIBLINGS = {
    "通知": ("通报", "意见"), "通报": ("通知", "决定"), "意见": ("通知", "决定"),
    "报告": ("请示", "意见"), "请示": ("报告", "函"), "批复": ("函", "通知"),
    "函": ("请示", "通知"), "决定": ("决议", "通报"), "决议": ("决定", "公报"),
    "公告": ("通告", "公报"), "通告": ("公告", "通知"), "公报": ("公告", "决议"),
    "命令": ("决定", "公告"), "议案": ("请示", "报告"), "纪要": ("通报", "通知"),
}


def _texts(paras):
    out = []
    for p in paras:
        t = getattr(p, "text", p)
        out.append((t or "").strip())
    return out


def detect(paras):
    """认文种。返回 {kind, name, conf, cands, why}；conf<0.8 时上层必须让人选。"""
    ts = _texts(paras)
    head = ts[:6]
    joined = "\n".join(ts)
    scores = {}

    # ① 标题词尾（最强信号）：前 6 段里凡是"不含标点、不是文号/日期/人头段"的短句都算候选，
    #    逐个候选去比词尾，取最高分——不能只挑一句（正文短句会把标题挤掉）
    cands = []
    for t in ts[:6]:
        if not (4 <= len(t) <= 60):
            continue
        if t.endswith(("。", "；", "：", ":")) or RE_WENHAO_ANY.search(t):
            continue
        if RE_DATE_ONLY.match(t) or RE_ROSTER.match(t) or RE_SIGN_PERSON.match(t):
            continue
        if re.match(r"^\s*(市长|省长|县长|区长|主任|局长)\s", t):
            continue
        cands.append(t)
    title = max(cands, key=len) if cands else ""
    for k, v in KINDS.items():
        for c in cands:
            for tail in v["tail"]:
                if not c.endswith(tail):
                    continue
                bonus = 0.10 if tail == "函" else 0.0
                long_bonus = 0.04 if len(c) >= 12 else 0.0    # 长标题更像正经标题
                scores[k] = max(scores.get(k, 0), 0.62 + bonus + long_bonus)

    # ② 结构信号（每个 +0.08，最多 +0.24）
    def _zhu_like(t):
        t = re.sub(r"\s*[：:]\s*$", "", (t or "").strip())
        if not t or re.search(r"[。；！？]", t) or len(t) > 40:
            return False
        return bool(re.search(r"(各省|各市|各县|各区|各部门|各单位|各直属|人民政府|委员会|办公室|局|厅|部|公司|学校)$", t))
    has_zhu = any(_zhu_like(t) for t in ts[1:5])
    has_roster = any(RE_ROSTER.match(t) for t in ts)
    has_ling = any(RE_LING.match(t) for t in head)
    has_wenhao = bool(RE_WENHAO_ANY.search(joined))
    has_sign_person = any(RE_SIGN_PERSON.match(t) for t in ts)
    is_gazette = any("公报" in t for t in head[:3])

    def bump(k, add):
        if k in scores:
            scores[k] += add

    if has_zhu:
        for k in ("通知", "通报", "报告", "请示", "批复", "意见", "函", "议案"):
            bump(k, 0.08)
    else:
        for k in ("公告", "通告", "公报", "命令", "纪要"):
            bump(k, 0.06)
    if has_roster or is_gazette:
        bump("纪要" if has_roster else "公报", 0.22)
    if has_ling:
        bump("命令", 0.30)
    if has_sign_person:
        bump("命令", 0.10)
    if not has_wenhao:
        for k in ("纪要", "公报"):
            bump(k, 0.05)
    if RE_WENHAO_ANY.search(joined) and re.search(r"函\s*[〔\[]", joined):
        bump("函", 0.10)

    # ③ 序列吻合度（主送/署名/日期/名单是否齐）——由调用方补，识别阶段只看文字
    if "请示" in scores and re.search(r"(请示|请批准|请批复)", joined):
        scores["请示"] += 0.06
    if "报告" in scores and re.search(r"(报告如下|现将.{0,20}报告)", joined):
        scores["报告"] += 0.06

    if not scores:
        return dict(kind=None, name="未识别", conf=0.0, cands=[], why="标题没有法定文种词尾")

    order = sorted(scores.items(), key=lambda kv: -kv[1])
    kind, top = order[0]
    second = order[1][1] if len(order) > 1 else 0.0
    # 与第二名差距小 → 置信度打折，避免"两个都像"时硬猜
    if second:
        conf = round(min(0.99, top - 0.45 * second), 2)          # 两个都像 → 打折
    else:
        conf = round(min(0.99, top + 0.12), 2)                   # 只有一个候选 → 加分
    cands = [(k, round(v, 2)) for k, v in order[:3]]
    if conf < 0.8 and len(cands) < 2:
        # 置信度不足时必须给得出替代项，让人来定；同族文种最可能被误判
        for sib in SIBLINGS.get(kind, ()):
            if all(sib != k for k, _ in cands):
                cands.append((sib, round(top * 0.6, 2)))
            if len(cands) >= 3:
                break
    return dict(kind=kind, name=KINDS[kind]["name"], conf=conf, cands=cands,
                why="标题「%s」命中%s" % (title[-8:] or "—", KINDS[kind]["name"]))


def sequence(kind):
    v = KINDS.get(kind or "") or {}
    return list(v.get("seq") or ())


def spec(kind):
    return KINDS.get(kind or "") or {}


def missing(kind, kinds_present):
    """按文种要素序列算缺哪些要素（kinds_present 是 classify 出来的 kind 集合）"""
    need = sequence(kind)
    if not need:
        return []
    got = set(kinds_present)
    alias = {"title": {"title", "title_cont"}, "sign": {"sign"}, "date": {"date"},
             "zhusong": {"zhusong"}, "roster": {"roster"}, "passed": {"passed"},
             "body": {"body", "h1", "h2", "h3", "h4"}}
    out = []
    for k in need:
        if not (got & alias.get(k, {k})):
            out.append(k)
    return out
