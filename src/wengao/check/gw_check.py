# -*- coding: utf-8 -*-
"""公文格式校验器。

读一份 docx，按规则配置逐项核对，产出可读清单与 Markdown 报告。
只读文件，不改内容；规则数值全部来自 gw_engine.PRESETS，不在这里抄第二份。
"""

import hashlib
import json
import os
import re
import time

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH as AL
from docx.oxml.ns import qn

from wengao.doc import gw_engine as E
from wengao.doc import gw_parse as P
from wengao.doc import gw_rules as R

OK, WARN, ERR, SKIP = "ok", "warn", "err", "skip"
LEVEL_CN = {OK: "通过", WARN: "提示", ERR: "不合规", SKIP: "未检查"}

ALIGN_CN = {
    "left": "左对齐", "center": "居中", "right": "右对齐",
    "justify": "两端对齐", "distribute": "分散对齐", "both": "两端对齐", None: "左对齐",
}
SIZE_CN = {22.0: "二号", 16.0: "三号", 15.0: "小三", 14.0: "四号", 12.0: "小四",
           10.5: "五号", 9.0: "小五", 18.0: "小二", 26.0: "一号"}

EMU_MM = 36000.0


def _tol():
    """判据每次现取，规则文件改了立刻生效；缺项直接回落到出厂规则，不在代码里留数"""
    c = getattr(R, "CHECK", {}) or {}
    d = R.CHECK_DEFAULT

    def pick(key):
        return c.get(key, d[key])

    return (float(pick("页边距容差_mm")), float(pick("字号容差_磅")),
            float(pick("纸张宽_mm")), float(pick("纸张高_mm")),
            int(pick("每页行数")), int(pick("每行字数")))

KIND_CN = {
    "title": "标题", "title_cont": "标题续行", "zhusong": "主送机关", "h1": "一级标题",
    "h2": "二级标题", "h3": "三级标题", "h4": "四级标题", "body": "正文",
    "attach": "附件说明", "attach_cont": "附件条目", "sign": "发文机关署名",
    "date": "成文日期", "figure": "图片段",
    "note": "附注", "attach_page": "附件页首标识", "attach_title": "附件标题",
    "roster": "名单/分送",
}


# ------------------------------------------------------------------ 小工具
def _mm(v):
    try:
        return float(v) / EMU_MM
    except Exception:
        return 0.0


def size_cn(pt):
    if pt is None:
        return "未知"
    name = SIZE_CN.get(round(float(pt), 1))
    return ("%s %.4g" % (name, float(pt))) if name else ("%.4g 磅" % float(pt))


def _run_font(run, para):
    """返回 (中文字体名, 字号pt, 是否加粗, 颜色)"""
    name, size, bold, color = None, None, None, None
    try:
        rPr = run._r.rPr
        if rPr is not None:
            rf = rPr.find(qn("w:rFonts"))
            if rf is not None:
                name = rf.get(qn("w:eastAsia")) or rf.get(qn("w:ascii"))
            c = rPr.find(qn("w:color"))
            if c is not None:
                color = (c.get(qn("w:val")) or "").upper() or None
    except Exception:
        pass
    try:
        if run.font.size is not None:
            size = float(run.font.size.pt)
    except Exception:
        pass
    try:
        if run.font.bold is not None:
            bold = bool(run.font.bold)
    except Exception:
        pass
    if size is None:
        try:
            size = float(para.style.font.size.pt) if para.style.font.size else None
        except Exception:
            size = None
    return name, size, bold, color


def _first_run(p):
    for r in p.runs:
        if (r.text or "").strip():
            return r
    return p.runs[0] if p.runs else None


def _ind(p):
    """返回 dict：first / left / right（单位：字符，None 表示未设置）"""
    out = {"first": None, "left": None, "right": None}
    try:
        pPr = p._p.pPr
        if pPr is None:
            return out
        ind = pPr.find(qn("w:ind"))
        if ind is None:
            return out
        for key, attr in (("first", "w:firstLineChars"), ("left", "w:leftChars"),
                          ("right", "w:rightChars")):
            v = ind.get(qn(attr))
            if v is not None:
                out[key] = int(v) / 100.0
        # 悬挂缩进（hanging*）等价于负的首行缩进，否则带编号的条目永远判不过
        hc = ind.get(qn("w:hangingChars"))
        if hc is not None:
            out["first"] = -int(hc) / 100.0
        else:
            h = ind.get(qn("w:hanging"))
            if h is not None:
                sz = 16.0
                try:
                    sz = float(p.runs[0].font.size.pt) if p.runs and p.runs[0].font.size else sz
                except Exception:
                    pass
                out["first"] = -(int(h) / 20.0) / sz
    except Exception:
        pass
    return out


def _align(p):
    try:
        a = p.alignment
    except Exception:
        a = None
    if a is None:
        return None
    return {AL.LEFT: "left", AL.CENTER: "center", AL.RIGHT: "right",
            AL.JUSTIFY: "justify", AL.DISTRIBUTE: "distribute"}.get(a, "left")


def _line_rule(p):
    """返回 (模式, 值)：('fixed', 29.0) / ('multiple', 1.5) / (None, None)"""
    try:
        pf = p.paragraph_format
        if pf.line_spacing is None:
            return None, None
        ls = pf.line_spacing
        if hasattr(ls, "pt"):
            return "fixed", float(ls.pt)
        return "multiple", float(ls)
    except Exception:
        return None, None


def _grid_info(doc):
    """文档网格：返回 (类型, linePitch 磅) — 只有 lines / linesAndChars 才算真网格"""
    try:
        sect = doc.sections[0]
        el = sect._sectPr.find(qn("w:docGrid"))
        if el is None:
            return None, None
        typ = el.get(qn("w:type")) or "default"
        pitch = el.get(qn("w:linePitch"))
        val = (float(int(pitch)) / 20.0) if pitch else None
        return typ, val
    except Exception:
        return None, None


COVER_RE = re.compile(r"(份号|密级|保密期限|紧急程度|特急|加急|签发人|〔\d{4}〕|★)")


def _cover_like(p, text):
    """版头要素（文件头、文号、签发人、密级、份号…）：识别标题时要跳过，否则会被当成标题"""
    if P.is_header_part(text):          # 份号 000123 / 秘密★1年 / 特急 / 单独的★ / 签发人
        return True
    if E.RE_WENHAO.match(text):
        return True
    if len(text) <= 30 and text.endswith("文件"):
        return True
    # 公报式版头：报头「×××人民政府公报」与期号「2026年第12期」都不是正文
    if len(text) <= 30 and "公报" in text:
        return True
    if re.match(r"^.{0,20}第\s*[0-9一二三四五六七八九十]{1,3}\s*期$", text):
        return True
    # 信函式版头「×××函」与文种为函的标题「关于……的函」长得像，只能靠句式分开：
    # 标题一律带「关于」或以「的函」收尾，版头两样都不带。
    if len(text) <= 30 and text.endswith("函") and "关于" not in text and not text.endswith("的函"):
        return True
    if len(text) <= 40 and COVER_RE.search(text):
        return True
    return False


MINUTES_MARKS = ("出席：", "出席:", "请假：", "请假:", "列席：", "列席:",
                 "分送：", "分送:", "主持人：", "记录人：")


def _is_minutes(paras, idxs, ctx):
    """会议纪要：标题以「纪要」收尾，或末尾有人头段。纪要按 GB/T 9704 附录的
    会议纪要格式，本来就没有主送机关、发文机关署名和成文日期，不该判缺。"""
    ti = ctx.get("title_idx")
    if ti is not None and paras[ti].text.strip().endswith("纪要"):
        return True
    tail = idxs[-6:] if len(idxs) > 6 else idxs
    return any(paras[i].text.strip().startswith(MINUTES_MARKS) for i in tail)


def _para_has_graphic(p):
    return E.has_graphic(p)


def _has_red(p):
    try:
        for r in p.runs:
            c = r._r.rPr.find(qn("w:color")) if r._r.rPr is not None else None
            if c is not None and (c.get(qn("w:val")) or "").upper() in E.RED_HEXES:
                return True
    except Exception:
        pass
    return False


def _footer_has_page(sec, need_even=False):
    """页脚里有没有 PAGE 域。

    奇偶页不同时，奇数页和偶数页是两份页脚（footer/even_page_footer），
    以前用 any() 判，删掉一侧也照样"通过"。need_even=True 时两份都得有。
    """
    probe = {}
    for name in ("footer", "even_page_footer", "first_page_footer"):
        try:
            f = getattr(sec, name)
            if f is None:
                continue
            probe[name] = f._element.xml
        except Exception:
            continue
    if not probe:
        return False
    if need_even:
        return all("PAGE" in v for k, v in probe.items()
                   if k in ("footer", "even_page_footer"))
    return any("PAGE" in x for x in probe.values())


def _font_plan(cfg):
    """字体降级清单（判据在写入层，报告不自己算）"""
    try:
        from wengao.doc import gw_docx as D
        return D.font_plan(cfg or {})
    except Exception:
        return []


# ---------------------------------------------------------------- 判据注册表
# 71 处判据要"能被读、被查、被关"：第一次跑时按 组｜标题 生成 ID 落盘到 rules/判据表.json，
# 之后以文件为准（可改 enabled=false 关掉某条、可补 why/fix 让人看得懂）。
def _rules_dir():
    """规则目录：开发时是源码根下的 rules/，打包后是解包目录（或 exe 旁边的 rules/）

    以前这里写死 `__file__/../规则`，打包成单文件 exe 之后 __file__ 落在临时解包
    目录里，`..` 一退就退到解包目录外面去了 —— 判据表读不到，校验整块哑掉。
    现在一律走 gw_config 的查找链，它同时认 rules/ 与老名字 规则/。
    """
    try:
        from wengao.infra import gw_config as C
        path, _tried = C.find_file()
        return os.path.dirname(path)
    except Exception:
        here = os.path.dirname(os.path.abspath(__file__))
        for name in ("rules", "规则"):
            cand = os.path.join(here, "..", name)
            if os.path.isdir(cand):
                return os.path.abspath(cand)
        return os.path.join(here, "..", "rules")


REG_PATH = os.path.join(_rules_dir(), "判据表.json")
# O03：判据表带自己的 schema 版本。v1 是「只有 版本/说明/判据」的老表；
# v2 起每条判据记 `origin`（factory / user / judge_registry），报告能说清
# 这条结论来自出厂判据、用户自建，还是本次运行现登记的新判据。
JUDGE_SCHEMA = 2
_REG = None
_REG_ORIGIN_KEYS = set()      # 载入时表里已有的键；之后新出现的键就是运行期登记的


def _user_reg():
    """用户判据表：数据根 config/（gw_paths），不再写 %APPDATA%\\GongwenStudio"""
    from wengao.infra import gw_paths as P
    return P.judge_file()


def _reg_read_path():
    """打包后优先用户目录那一份：解包目录是临时的，在那里改的开关关不住"""
    if getattr(__import__("sys"), "frozen", False) and os.path.isfile(_user_reg()):
        return _user_reg()
    return REG_PATH


def _reg_write_path():
    if getattr(__import__("sys"), "frozen", False):
        d = os.path.dirname(_user_reg())
        try:
            os.makedirs(d, exist_ok=True)
            return _user_reg()
        except Exception:
            return REG_PATH
    return REG_PATH


def judge_hash(reg=None):
    """判据表指纹：只对「id → 组/标题/开关」做摘要，与文件里的行序无关。

    O03：把两行判据在 JSON 里换个位置，指纹必须不变——否则「顺序变了」
    会被误读成「判据变了」，历史报告就没法比。反过来，改标题或关掉一条，
    指纹必须变，这样报告才有审计价值。
    """
    reg = _load_reg() if reg is None else reg
    rows = []
    for item in (reg.get("判据") or {}).values():
        if not isinstance(item, dict):
            continue
        rows.append([str(item.get("id") or ""), str(item.get("group") or ""),
                     str(item.get("title") or ""), bool(item.get("enabled", True))])
    rows.sort()
    raw = json.dumps(rows, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha1(raw).hexdigest()[:12]


# 兼容旧名：报告里用的是「判据表哈希」这个说法，函数名留两个入口
_judge_hash = judge_hash


def _migrate_reg(reg):
    """判据表 schema 迁移：老表补 `schema`/`origin`，返回 (新表, 是否有改动)。

    只补字段，不动任何 id —— 「禁止按首次出现顺序悄悄重排既有编号」是硬约束，
    历史报告指向的 R0xx 必须一直是同一条判据。
    """
    if not isinstance(reg, dict):
        return {"版本": JUDGE_SCHEMA, "说明": "", "判据": {}}, True
    changed = False
    if reg.get("schema") != JUDGE_SCHEMA:
        reg["schema"] = JUDGE_SCHEMA
        changed = True
    if int(reg.get("版本") or 1) < JUDGE_SCHEMA:
        reg["版本"] = JUDGE_SCHEMA
        changed = True
    for item in (reg.get("判据") or {}).values():
        if isinstance(item, dict) and not item.get("origin"):
            # 老表里的条目都来自随包发布的判据表
            item["origin"] = "user" if item.get("custom") else "factory"
            changed = True
    return reg, changed


def _backup_reg(path):
    """写新表前留一份 .bak：迁移出错时能原样退回。"""
    try:
        if os.path.isfile(path):
            import shutil
            shutil.copy2(path, path + ".bak")
            return path + ".bak"
    except Exception:
        pass
    return ""


def _load_reg():
    global _REG, _REG_ORIGIN_KEYS
    if _REG is not None:
        return _REG
    path = _reg_read_path()
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as f:
                reg = json.load(f)
            reg, changed = _migrate_reg(reg)
            _REG_ORIGIN_KEYS = set((reg.get("判据") or {}).keys())
            _REG = reg
            if changed:
                # 迁移只在内存里补字段；真正落盘交给 save_reg（它会先备份）。
                # 这样「只看一眼校验结果」不会因为读表就把用户的文件改了。
                pass
            return _REG
        except Exception:
            pass
    _REG = {"schema": JUDGE_SCHEMA, "版本": JUDGE_SCHEMA,
            "说明": "判据注册表：id 稳定、enabled 可关、why/fix 给人看", "判据": {}}
    _REG_ORIGIN_KEYS = set()
    return _REG


def save_reg():
    """写回判据表。重号一律拒绝——宁可这次不写，也不能把表写成有两行同号。

    O03：`--disable R072` 命中两条判据的根因就是重号被静默写回；
    这里在入口处拦住，并按 id 排序，保证文件行序稳定、指纹可比。
    """
    global _REG_ORIGIN_KEYS
    reg = _load_reg()
    dups = duplicate_rule_ids(reg)
    if dups:
        detail = "；".join("%s → %s" % (rid, "、".join(keys)) for rid, keys in sorted(dups.items()))
        raise ValueError("判据表里有重号，已拒绝写回：%s" % detail)
    reg["判据"] = dict(sorted(reg["判据"].items(), key=lambda kv: kv[1]["id"]))
    path = _reg_write_path()
    _backup_reg(path)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(reg, f, ensure_ascii=False, indent=1)
    _REG_ORIGIN_KEYS = set(reg["判据"].keys())
    return path


def _next_rule_id(reg):
    """分配一个未被占用的判据编号。

    R06：原来是 `len(reg["判据"]) + 1`——一旦有条目被删掉，长度回退，
    新条目就会拿到一个**已经在用**的编号（本机就是这样撞出两个 R072 的）。
    改成「现有最大号 +1」，并且跳过任何已占用的号，保证只增不撞。
    """
    used = set()
    for item in (reg.get("判据") or {}).values():
        if isinstance(item, dict):
            rid = str(item.get("id") or "")
            if rid:
                used.add(rid)
    top = 0
    for rid in used:
        if rid.startswith("R") and rid[1:].isdigit():
            top = max(top, int(rid[1:]))
    n = top + 1
    while ("R%03d" % n) in used:
        n += 1
    return "R%03d" % n


def duplicate_rule_ids(reg=None):
    """查判据表里的重号：返回 {id: [key1, key2, ...]}，没有重号返回空字典。

    R06：`--disable R072` 会命中所有同号条目，误关无关规则；
    所以加载时要把重号找出来（界面/命令行据此告警）。
    """
    reg = _load_reg() if reg is None else reg
    groups = {}
    for key, item in (reg.get("判据") or {}).items():
        if isinstance(item, dict) and item.get("id"):
            groups.setdefault(str(item["id"]), []).append(key)
    return {rid: keys for rid, keys in groups.items() if len(keys) > 1}


def _norm_title(title):
    """判据键的归一化：标题里的数字与引号都不算语义差异。"""
    t_norm = re.sub(r"[\u300c\u300d\u201c\u201d]", "", title or "")
    return re.sub(r"\d+(\.\d+)?", "#", t_norm)


def rule_of(group, title):
    """返回 (id, enabled)；新判据自动登记"""
    rid, enabled, _src = rule_of_ex(group, title)
    return rid, enabled


def rule_of_ex(group, title):
    """返回 (id, enabled, source)。

    O03 的 `source` 就是报告里每条结论的 `rule_source`：
      - `factory`          随包发布的判据表里本来就有；
      - `user`             用户在判据表里加/改过的条目；
      - `judge_registry`   本次运行第一次遇到、当场登记的新判据。
    有了它，「这条结论依据哪条规则」不用再去翻判据表对号。
    """
    reg = _load_reg()
    # 标题里带数字（"版心 152 × 229 mm"、"字体字号 7 处不符"）会一份文档一个 ID，
    # 归一成 # 再登记，判据表才不会随文档膨胀
    # 引号不算语义：同一句话用「」还是“”写，必须是同一条判据
    # （v3.0 改文案时曾因换引号凭空多出 18 个 ID，覆盖统计直接掉到 80%）
    key = "%s｜%s" % (group, _norm_title(title))
    item = reg["判据"].get(key)
    if item is None:
        item = {"id": _next_rule_id(reg), "group": group, "title": _norm_title(title),
                "enabled": True, "why": "", "fix": "", "origin": "judge_registry"}
        reg["判据"][key] = item
    src = item.get("origin") or ("factory" if key in _REG_ORIGIN_KEYS else "judge_registry")
    return item["id"], bool(item.get("enabled", True)), src


# ------------------------------------------------------------------ 报告小工具
def _app_version():
    """当前版本号。取不到（模块被单独 import）就留空，不编一个假的。"""
    try:
        from wengao.infra import gw_update_config as U
        return str(U.APP_VERSION)
    except Exception:
        return ""


def _make_locator(text, snippet, para):
    """O01：把「段落下标 + 片段」反算成字符区间与上下文。

    `snippet` 是校验器截的前 40/60 字，在段内不一定唯一（同一段两处同样的错）。
    因此这里只在**能唯一定位**时给区间：片段出现两次以上、或片段被截断导致
    尾部对不上原文时，`char_start/char_end` 留 None，只保留段落级坐标。
    宁可只给到段，也不要指错词——指错比不指更让人不信任结果。
    """
    if para is None:
        return None
    occ = []
    if snippet:
        pos = text.find(snippet)
        while pos >= 0 and len(occ) < 3:
            occ.append(pos)
            pos = text.find(snippet, pos + 1)
    if len(occ) == 1:
        start = occ[0]
        end = start + len(snippet)
    else:
        start = end = None       # 没片段 / 片段重复：只给到段，不猜字位
    loc = {"para_index_source": int(para), "para_index_processed": int(para),
           "char_start": start, "char_end": end,
           "context_before": "", "context_after": "", "page": None}
    if start is not None:
        loc["context_before"] = text[max(0, start - 12):start]
        loc["context_after"] = text[end:end + 12]
    return loc


def _pos_text(it):
    """报告「位置」列：第 N 段（+ 第 a–b 字）。没有段落坐标就写「全文」。"""
    p = it.get("para")
    if p is None:
        return "全文"
    s = "第 %d 段" % (p + 1)
    loc = it.get("locator") or {}
    a, b = loc.get("char_start"), loc.get("char_end")
    if a is not None and b is not None:
        s += "第 %d–%d 字" % (a + 1, b)
    return s


def _md_cell(s):
    """Markdown 表格单元：竖线与换行会把表格撑坏，先转义掉。"""
    return (str(s or "").replace("|", "\\|").replace("\r", " ")
            .replace("\n", " ").strip())



class Report(object):
    """一份校验结果。

    O01/O02/O03 之后，它不只是「给人看的清单」，而是一份**可定位、可机读、
    可溯源**的结果对象：

    - 每条 `items[]` 带 `locator`（段落下标 + 字符区间 + 上下文），界面据此跳转定位；
    - `to_dict()/from_dict()` 是 `check_report_v1` 契约的对称实现，CLI 与任务中心直接吃；
    - `rule_context` 记录这次用的规则文件指纹、判据表版本与哈希、被关掉的判据，
      同一份稿子在不同规则版本下出的报告不再长得一模一样。
    """

    SCHEMA = "check_report_v1"

    def __init__(self, path, cfg, preset_key):
        self.path = path
        self.cfg = cfg
        self.preset_key = preset_key
        self.items = []
        self.paras = 0
        self.chars = 0
        self.generated_at = time.strftime("%Y-%m-%dT%H:%M:%S")
        self.tool_version = _app_version()
        self.rule_context = None          # 由 _read_rule_context() 现算，见 to_dict()
        self._doc = None                  # 定位回填用，不参与序列化

    # ------------------------------------------------------------ 追加条目
    def add(self, level, group, title, detail="", fix="", para=None, snippet="",
            locator=None, expected=None):
        """登记一条结论。

        `locator` 直接给定时原样保存；不给就留 None，等 `check_docx` 收尾时
        由 `fill_locators()` 按 `para` + `snippet` 反算出字符区间——
        这样几十处调用点不必各写一遍偏移计算，也不会有人漏写。
        """
        rid, enabled, source = rule_of_ex(group, title)
        if not enabled:                       # 规则表里关掉的判据：不报，也不占位
            return None
        it = {"id": rid, "level": level, "group": group, "title": title,
              "detail": detail, "fix": fix, "para": para, "snippet": snippet[:60],
              "rule_source": source, "expected": expected or "",
              "locator": locator}
        self.items.append(it)
        return it

    def count(self, level):
        return sum(1 for i in self.items if i["level"] == level)

    @property
    def verdict(self):
        if self.count(ERR):
            return "有 %d 项不合规" % self.count(ERR)
        # 一条结论只能有一个判断：有必改项就不说"通过"，有提示项也不说"全部通过"
        if self.count(WARN):
            return "%d 处需你确认" % self.count(WARN)
        return "校验通过"

    def summary(self):
        return {"total": len(self.items), "ok": self.count(OK), "warn": self.count(WARN),
                "err": self.count(ERR), "skip": self.count(SKIP)}

    # ------------------------------------------------------------ O01 定位
    def fill_locators(self, doc):
        """按 `para` + `snippet` 回填字符区间；找不到就留 None，绝不猜。

        `para` 是 `doc.paragraphs` 的下标（校验器全程直接读原文档，不做预处理），
        所以 source 与 processed 两个下标目前恒等；分开写是为了将来引入
        「预处理后段落序号」时不破坏契约。
        """
        self._doc = doc
        try:
            texts = [p.text for p in doc.paragraphs]
        except Exception:
            return self
        for it in self.items:
            if it.get("locator"):
                continue
            i = it.get("para")
            if i is None or not (0 <= i < len(texts)):
                continue                     # 段落级坐标都没有，就不给 locator
            it["locator"] = _make_locator(texts[i], it.get("snippet") or "", i)
        return self

    def para_text(self, item):
        """取某条结论对应的段落原文（界面预览定位时用）。"""
        i = (item or {}).get("para")
        try:
            paras = self._doc.paragraphs if self._doc is not None else []
            if i is not None and 0 <= i < len(paras):
                return paras[i].text
        except Exception:
            pass
        return ""

    # ------------------------------------------------------------ O03 溯源
    def read_rule_context(self):
        """现算规则上下文：规则文件指纹 + 判据表版本/哈希 + 被关掉的判据。"""
        if self.rule_context is not None:
            return self.rule_context
        ctx = {"app_version": self.tool_version,
               "preset_key": self.preset_key,
               "rule_file": "", "rule_custom": False,
               "rules_schema_version": 0, "rule_hash": "",
               "judge_table_version": 0, "judge_table_hash": "",
               "judge_table_path": REG_PATH,
               "disabled_rules": []}
        try:
            from wengao.doc import gw_rules as _R
            st = _R.state()
            ctx["rule_file"] = st.get("path") or ""
            ctx["rule_custom"] = bool(st.get("custom"))
        except Exception:
            pass
        try:
            from wengao.infra import gw_migrate as _M
            ctx["rules_schema_version"] = int(getattr(_M, "SCHEMA", 0))
            ctx["rule_hash"] = _M.rule_hash(self.cfg)
        except Exception:
            pass
        try:
            reg = _load_reg()
            ctx["judge_table_version"] = int(reg.get("版本") or 0)
            ctx["judge_table_hash"] = _judge_hash(reg)
            ctx["disabled_rules"] = sorted(
                str(it.get("id")) for it in (reg.get("判据") or {}).values()
                if isinstance(it, dict) and it.get("id") and not it.get("enabled", True))
        except Exception:
            pass
        self.rule_context = ctx
        return ctx

    # ------------------------------------------------------------ O02 契约
    def to_dict(self):
        """`check_report_v1`：字段全显式，未知字段由 from_dict 忽略。"""
        return {
            "schema": self.SCHEMA,
            "tool_version": self.tool_version,
            "generated_at": self.generated_at,
            "preset_key": self.preset_key,
            "source_file": self.path,
            "source_name": os.path.basename(self.path or ""),
            "paragraphs": self.paras,
            "chars": self.chars,
            "verdict": self.verdict,
            "summary": self.summary(),
            "rule_context": dict(self.read_rule_context()),
            "items": [dict(it) for it in self.items],
        }

    @classmethod
    def from_dict(cls, data, cfg=None, preset_key=None):
        """与 to_dict 对称：读回来的报告能原样再导出一次。"""
        if not isinstance(data, dict):
            raise ValueError("校验报告必须是 JSON 对象")
        schema = data.get("schema")
        if schema and schema != cls.SCHEMA:
            raise ValueError("不认识的报告格式：%s（支持 %s）" % (schema, cls.SCHEMA))
        rep = cls(data.get("source_file") or "", cfg or {}, preset_key
                  or data.get("preset_key") or "gb9704")
        rep.generated_at = data.get("generated_at") or rep.generated_at
        rep.tool_version = data.get("tool_version") or rep.tool_version
        rep.paras = int(data.get("paragraphs") or 0)
        rep.chars = int(data.get("chars") or 0)
        rep.rule_context = data.get("rule_context") or None
        rep.items = [dict(it) for it in (data.get("items") or [])
                     if isinstance(it, dict)]
        return rep

    def to_markdown(self):
        cfg = self.cfg or {}
        m = (cfg.get("margins_mm") or {}) if cfg else {}
        lines = []
        lines.append("# 公文格式校验报告")
        lines.append("")
        lines.append("- 文件：`%s`" % os.path.basename(self.path or ""))
        if self.chars:
            lines.append("- 正文：%d 段，约 %d 字" % (self.paras, self.chars))
        lines.append("- 标准：%s（%s）" % (cfg.get("name", self.preset_key), self.preset_key))
        if m:
            lines.append("- 版心：A4 %s × %s mm，页边距 上 %.0f / 下 %.0f / 左 %.0f / 右 %.0f mm"
                         % ("210", "297", m.get("top", 0), m.get("bottom", 0),
                            m.get("left", 0), m.get("right", 0)))
        # O03：页眉就把「这报告是哪套规则出的」钉住，历史报告才可比
        rc = self.read_rule_context()
        if rc:
            src = "自定义" if rc.get("rule_custom") else "出厂"
            lines.append("- 规则：%s（schema %s，指纹 `%s`）"
                         % (src, rc.get("rules_schema_version") or "—",
                            rc.get("rule_hash") or "—"))
            lines.append("- 判据表：v%s（指纹 `%s`）%s"
                         % (rc.get("judge_table_version") or "—",
                            rc.get("judge_table_hash") or "—",
                            "，已关 %d 条：%s" % (len(rc["disabled_rules"]),
                                                 "、".join(rc["disabled_rules"]))
                            if rc.get("disabled_rules") else ""))
            lines.append("- 生成：v%s · %s" % (self.tool_version, self.generated_at))
        lines.append("")
        lines.append("## 结论")
        lines.append("")
        s = self.summary()
        lines.append("**%s** — 通过 %d，提示 %d，不合规 %d，未检查 %d"
                     % (self.verdict, s["ok"], s["warn"], s["err"], s["skip"]))
        lines.append("")
        gap = [r for r in _font_plan(cfg) if r["state"] != "ok"]
        if gap:
            lines.append("## 字体替换（本机缺字，成稿用了别的字形）")
            lines.append("")
            lines.append("| 用在哪 | 该用哪款 | 本机找到的 | 结果 |")
            lines.append("|---|---|---|---|")
            for r in gap:
                lines.append("| %s | %s | %s | %s |"
                             % (r["label"], r["want"], r["got"],
                                "用别的顶着" if r["state"] == "near" else "只能用系统默认"))
            lines.append("")
            lines.append("> 这几款字与本机无关，是标准要求的字体没装：字形与字宽会和国标略有出入。"
                         "装好字体后重排一次即可完全一致（版式页「字体体检」可一键安装）。")
            lines.append("")
        # O02：六列。`snippet` 与 `fix` 各占一列，不再互相覆盖——
        # 老版本 `snippet or fix` 让「怎么改」在有任何原文片段时整条消失。
        for level, head in ((ERR, "不合规（必须改）"), (WARN, "提示（建议人工确认）"),
                            (SKIP, "未检查")):
            rows = [i for i in self.items if i["level"] == level]
            if not rows:
                continue
            lines.append("## " + head)
            lines.append("")
            lines.append("| 规则ID | 级别 | 检查项 | 位置 | 实际说明 | 修改建议 |")
            lines.append("|---|---|---|---|---|---|")
            for it in rows:
                actual = it.get("detail") or ""
                snip = it.get("snippet") or ""
                # snippet 往往是 detail 的截断（页边距那条就是），重复贴一遍只是噪音；
                # 只有它带来 detail 里没有的原文时，才作为「原文片段」单独标出。
                if snip and snip not in actual:
                    actual = (actual + "；" if actual else "") + "“%s”" % snip
                lines.append("| %s | %s | %s | %s | %s | %s |"
                             % (it.get("id") or "—",
                                LEVEL_CN.get(level, level),
                                _md_cell(it.get("title") or ""),
                                _md_cell(_pos_text(it)),
                                _md_cell(actual),
                                _md_cell(it.get("fix") or "")))
            lines.append("")
        oks = [i for i in self.items if i["level"] == OK]
        if oks:
            lines.append("## 通过项")
            lines.append("")
            for it in oks:
                lines.append("- %s %s：%s" % (it.get("id") or "", it["group"], it["title"]))
            lines.append("")
        note = "> 校验只读文件，不改内容。规则数值来自「%s」预设" % cfg.get("name", "")
        try:
            from wengao.doc import gw_rules as _R
            _st = _R.state()
            if _st.get("custom"):
                note += "＋你自定义的规则文件"
            elif _st.get("error"):
                note += "（规则文件有误，已按出厂值）"
        except Exception:
            pass
        note += "，人工改过版式的地方以你单位模板为准。"
        lines.append(note)
        return "\n".join(lines)


# ------------------------------------------------------------------ 几何
def add_geometry(rep, pdf_path, cfg=None, pages=None):
    """把 PDF 上量出来的几何结果并进报告；没有 PDF 就记一条「未检查」"""
    cfg = cfg or rep.cfg
    if not pdf_path or not os.path.exists(pdf_path):
        rep.add(SKIP, "几何", "几何核对跳过",
                "没找到同名 PDF，量不了实际排版", "点「导 PDF」后再校验一次")
        return rep
    try:
        from wengao.check import gw_geom as G
    except Exception as exc:
        rep.add(SKIP, "几何", "几何核对不可用", str(exc), "")
        return rep
    cfg = dict(cfg)
    cfg["_check"] = dict(getattr(R, "CHECK", {}) or {})
    for it in G.check_pdf(pdf_path, cfg, pages=pages):
        rep.add(it["level"], it["group"], it["title"], it["detail"], it["fix"])
    return rep


def check_docx(path, cfg=None, preset_key=None, log=None, pdf=None, geom_pages=None):
    """校验一份 docx，返回 Report

    pdf 给定时额外做几何核对（量渲染后的版心、行距、页码）；
    geom_pages 限定采样页数，不传就是规则里的「采样页数」。
    """
    preset_key = preset_key or (cfg or {}).get("_preset") or "gb9704"
    if cfg is None:
        cfg = dict(E.PRESETS.get(preset_key, E.PRESETS["gb9704"]))
    cfg = dict(cfg)
    cfg.setdefault("name", E.PRESETS.get(preset_key, {}).get("name", preset_key))
    fonts = E.installed_fonts()

    if not os.path.exists(path):
        r = Report(path, cfg, preset_key)
        r.add(ERR, "文件", "文件不存在", "找不到这个文件", "确认路径是否正确",
              expected="能读到的 .docx 文件")
        return r

    try:
        doc = Document(path)
    except Exception as exc:
        r = Report(path, cfg, preset_key)
        r.add(ERR, "文件", "文件打不开", "不是有效的 .docx 或已损坏：%s" % exc,
              "用 Word / WPS 打开另存一次再校验", expected="能正常打开的 .docx")
        return r

    rep = Report(path, cfg, preset_key)
    if log:
        log("校验：%s" % os.path.basename(path))

    _check_page(rep, doc, cfg)
    _check_numbering(rep, doc, cfg)
    _check_body(rep, doc, cfg, fonts)
    _check_tail(rep, doc, cfg)
    _check_elements(rep, doc, cfg)
    _check_text(rep, doc)
    _check_tables(rep, doc, cfg)

    if geom_pages is None:
        geom_pages = int((getattr(R, "CHECK", {}) or {}).get(
            "采样页数", R.CHECK_DEFAULT.get("采样页数", 3)))
    add_geometry(rep, pdf, cfg, pages=geom_pages)

    # O01：所有检查跑完再统一回填 locator。放在这里而不是每个 add() 里，
    # 是为了让几十处调用点保持原样——漏写一处就少一条定位，很难发现。
    rep.fill_locators(doc)

    if log:
        log("  %s（通过 %d / 提示 %d / 不合规 %d）"
            % (rep.verdict, rep.count(OK), rep.count(WARN), rep.count(ERR)))
    return rep


def _check_page(rep, doc, cfg):
    m = cfg["margins_mm"]
    secs = list(doc.sections)
    if not secs:
        rep.add(ERR, "页面", "没有页面设置", "文档缺少节属性", "用 Word 重新保存")
        return
    bad, notes = [], []
    tol_mm, _tol_pt, pw_want, ph_want, _lines, _chars = _tol()
    paper_tol = float((getattr(R, "CHECK", {}) or {}).get(
        "纸张容差_mm", R.CHECK_DEFAULT["纸张容差_mm"]))
    for n, sec in enumerate(secs, 1):
        pw, ph = _mm(sec.page_width), _mm(sec.page_height)
        if pw > ph:                      # 横版页（附表、表格页）：保留原样，不算错
            notes.append("第 %d 节横版 %0.0f×%0.0fmm" % (n, pw, ph))
            continue
        if abs(pw - pw_want) > paper_tol or abs(ph - ph_want) > paper_tol:
            bad.append("第 %d 节纸张 %0.0f×%0.0fmm" % (n, pw, ph))
        for key, label in (("top", "上"), ("bottom", "下"), ("left", "左"), ("right", "右")):
            want = float(m[key])
            got = _mm(getattr(sec, key + "_margin"))
            if abs(got - want) > tol_mm:
                bad.append("第 %d 节%s边距 %.1fmm（应 %.0fmm）" % (n, label, got, want))
    if bad:
        rep.add(ERR, "页面", "纸张与页边距", "；".join(bad[:4]),
                "版式页重新设页边距后重排", snippet="；".join(bad[:4]))
    else:
        rep.add(OK, "页面", "A4 纸张、四边页边距",
                "上 %.0f 下 %.0f 左 %.0f 右 %.0f mm%s"
                % (m["top"], m["bottom"], m["left"], m["right"],
                   ("；" + "、".join(notes)) if notes else ""))

    # 版心
    try:
        sec = secs[0]
        w = _mm(sec.page_width) - _mm(sec.left_margin) - _mm(sec.right_margin)
        h = _mm(sec.page_height) - _mm(sec.top_margin) - _mm(sec.bottom_margin)
        rep.add(OK, "页面", "版心 %.0f × %.0f mm" % (w, h), "由纸张与页边距推出")
    except Exception:
        pass


def _check_numbering(rep, doc, cfg):
    """每页行数 / 每行字数：有文档网格按网格算，没有就按版心与行距推算"""
    typ, pitch_pt = _grid_info(doc)
    body_pt = float(cfg["size_body"])
    try:
        sec = doc.sections[0]
        h_pt = (_mm(sec.page_height) - _mm(sec.top_margin) - _mm(sec.bottom_margin)) * 72 / 25.4
        w_pt = (_mm(sec.page_width) - _mm(sec.left_margin) - _mm(sec.right_margin)) * 72 / 25.4
    except Exception:
        return
    mode = cfg.get("line_mode", "fixed")
    line_pt = (float(cfg["line_value"]) if mode == "fixed"
               else body_pt * float(cfg["line_value"]))
    grid_on = typ in ("lines", "linesAndChars") and pitch_pt
    lines = int(round(h_pt / (pitch_pt if grid_on else line_pt)))
    chars = int(round(w_pt / body_pt))
    rule = ("固定行距 %.4g 磅" % line_pt) if mode == "fixed" else ("%.4g 倍行距" % line_pt / body_pt)
    if grid_on:
        base = "文档网格 %s，行距 %s" % ("每页 %d 行" % lines, rule)
    else:
        base = "按%s与版心推算（未启用文档网格）" % rule
    want = _tol()[4] if rep.preset_key == "gb9704" else None
    if want is not None and lines != want:
        rep.add(WARN, "网格", "每页 %d 行 / 每行约 %d 字" % (lines, chars),
                base, "标准为每页 %d 行；差 1 行以上请检查行距或页边距" % want)
    else:
        tail = ""
        cpl = _tol()[5]
        if rep.preset_key == "gb9704" and abs(chars - cpl) > 1:
            tail = "；每行 %d 字与标准 %d 字有差距，多因正文字号或版心宽度不同" % (chars, cpl)
        rep.add(OK, "网格", "每页 %d 行 / 每行约 %d 字" % (lines, chars), base + tail)


def _tail_size(cfg):
    bj = cfg.get("版记") or {}
    try:
        return float(bj.get("字号_磅") or 0)
    except (TypeError, ValueError):
        return 0.0


def _has_line(p):
    """段落有没有上/下横线（版记的两条线）"""
    pPr = p._p.find(qn("w:pPr"))
    if pPr is None:
        return False
    bdr = pPr.find(qn("w:pBdr"))
    if bdr is None:
        return False
    return bdr.find(qn("w:top")) is not None or bdr.find(qn("w:bottom")) is not None


def _is_tail_para(p, text, cfg, near_end=False):
    """是不是版记里的段落：挂了 framePr、以「抄送」开头，或带横线且字号等于版记字号"""
    pPr = p._p.pPr
    if pPr is not None and pPr.find(qn("w:framePr")) is not None:
        return True
    if text.startswith("抄送") or text.startswith("抄报"):
        return True
    # 印发行：「…2026年12月15日印发」；没有它就没版记
    if re.search(r"(印发|翻印)\s*$", text) and len(text) <= 60:
        return True
    # 「（此页无正文）」是排版占位，不是正文，别按正文比缩进
    if re.match(r"^[（(]\s*此页无正文\s*[）)]$", text):
        return True
    # 印发机关单独成段（"×××办公室"，与日期同排）——只在文末几段认，免得把发文机关署名当版记
    # 必须同一行带印发日期才算印发行；否则「××集团有限公司办公室」这种发文机关署名片会被当成版记吞掉
    if (near_end and len(text) <= 40
            and re.search(r"(办公室|办公厅|秘书局|秘书处)", text)
            and re.search(r"\d{4}\s*年\s*\d{1,2}\s*月", text)):
        return True
    size = _tail_size(cfg)
    if not size or not _has_line(p):
        return False
    for r in p.runs:
        if r.font.size and abs(r.font.size.pt - size) < 0.05:
            return True
    return False


def _check_tail(rep, doc, cfg):
    """版记：抄送、印发机关和印发日期、上下两条线"""
    bj = cfg.get("版记") or {}
    size = _tail_size(cfg)
    want = int(round(float(bj.get("线粗_八分之一磅") or 0)))
    cc = []
    issuer = []
    for n, p in enumerate(doc.paragraphs):
        t = p.text.strip()
        if not t:
            continue
        if t.startswith("抄送：") or t.startswith("抄送:"):
            cc.append((n, p))
        elif "\t" in p.text and _has_line(p):
            issuer.append((n, p))

    if not cc and not issuer:
        if bj.get("启用"):            rep.add(WARN, "版记", "没有找到版记", "规则里开了版记，但文里没有抄送行，也没有印发行",
                    "在文末补上「抄送：…」或「印发机关 + 印发日期」")
        return

    # 抄送行被删掉「抄送：」前缀：版记区里既不是印发行、又不以抄送开头的实义行
    for n, p in enumerate(doc.paragraphs):
        t = p.text.strip()
        if not t or t.startswith(("抄送", "抄报")):
            continue
        if "\t" in p.text or re.search(r"\d{4}\s*年\s*\d{1,2}\s*月.*(印发|翻印)", t):
            continue
        tailish = (p._p.pPr is not None and p._p.pPr.find(qn("w:framePr")) is not None) or \
                  (size and _has_line(p) and any(r.font.size and abs(r.font.size.pt - size) < 0.05 for r in p.runs))
        if tailish and n >= len(doc.paragraphs) - 5 and ("，" in t or "、" in t or len(t) >= 16):
            rep.add(WARN, "版记", "抄送行缺「抄送：」标识",
                    "第 %d 段：%s" % (n + 1, t[:30]), "版记抄送行以「抄送：」起头，末尾用句号")

    if cc and not issuer:
        rep.add(ERR, "版记", "版记缺印发机关和印发日期",
                "有抄送行，但文末没写印发机关和印发日期（如「办公室　2026年12月15日印发」）",
                "版记最后一行补上印发机关和印发日期")

    def sz_of(p, tag):
        pPr = p._p.find(qn("w:pPr"))
        bdr = pPr.find(qn("w:pBdr")) if pPr is not None else None
        el = bdr.find(qn(tag)) if bdr is not None else None
        return int(el.get(qn("w:sz"))) if el is not None else 0

    if cc:
        n, p = cc[0]
        t = p.text.strip()
        if t in ("抄送：", "抄送:"):
            rep.add(ERR, "版记", "抄送是空的", "只有「抄送：」没有单位名", "补上抄送单位")
        else:
            rep.add(OK, "版记", "抄送", t[:40])
            if not t.endswith("。"):
                rep.add(WARN, "版记", "抄送行末尾缺句号",
                        "第 %d 段：%s" % (n + 1, t[:30]),
                        "抄送机关之间用顿号，末尾用句号")
        if not sz_of(p, "w:top"):
            rep.add(ERR, "版记", "抄送行缺上线", "抄送上方应有第一条细线", "在抄送段加下边框线（位于段上）")
        elif want and sz_of(p, "w:top") != want:
            rep.add(WARN, "版记", "上线粗细不符", "%d（1/8 磅），规则为 %d" % (sz_of(p, "w:top"), want),
                    "按规则值调整线粗")

    for n, p in issuer:
        t = p.text.replace("\t", " ").strip()
        rep.add(OK, "版记", "印发机关和日期", t[:40])
        if not sz_of(p, "w:bottom"):
            rep.add(ERR, "版记", "印发行缺下线", "版记最后一条线应在印发行下方",
                    "在印发行加下边框线")
        elif want and sz_of(p, "w:bottom") != want:
            rep.add(WARN, "版记", "下线粗细不符", "%d（1/8 磅），规则为 %d" % (sz_of(p, "w:bottom"), want),
                    "按规则值调整线粗")
        if size:
            got = [r.font.size.pt for r in p.runs if r.font.size]
            if got and all(abs(g - size) > 0.05 for g in got):
                rep.add(WARN, "版记", "版记字号", "%.1f 磅，规则为 %.1f 磅" % (got[0], size),
                        "版记字号一般比正文小一号")
    if not issuer and cc:
        rep.add(WARN, "版记", "没有印发机关和日期", "只找到抄送行", "文末补「印发机关 + 印发日期」")
    # 末段过短 + 后面紧跟署名日期，很容易出现"此页无正文"，提前提示
    if cc or issuer:
        _check_orphan_tail(rep, doc, cfg, cc + issuer)
    # 版记要钉在版心下边缘（末条线与版心下缘重合），否则导出后版记浮在正文下面
    if bj.get("贴版心", True) and (cc or issuer):
        _check_tail_pin(rep, cc + issuer, cfg)


def _check_seal(rep, doc, cfg):
    """印章：直径 42mm±0.5、衬于文字下方、锚在日期段"""
    sy = cfg.get("印章") or {}
    if not sy.get("启用"):
        # 只有"配了章却没启用"才提醒；两者都没有＝电子版，不打扰
        if sy.get("图片"):
            rep.add(WARN, "印章", "配了印章图片但没启用", "印章.启用=false",
                    "需要盖章就打开开关，不需要就把图片路径清空")
        return
    want = float(sy.get("直径_mm") or 42.0)
    got = []
    for dr in doc.element.body.iter(qn("w:drawing")):
        ext = dr.find(".//" + qn("wp:extent"))
        anc = dr.find(".//" + qn("wp:anchor"))
        if ext is None or anc is None:
            continue
        cx = int(ext.get("cx") or 0)
        mm = cx / 914400.0 * 25.4
        got.append((round(mm, 1), anc.get("behindDoc")))
    if not got:
        rep.add(ERR, "印章", "开了印章但文档里没有印章图片", "全文没有浮动图",
                "检查图片路径是否存在，或重新排版")
        return
    mm, behind = got[-1]
    if abs(mm - want) > 0.5:
        rep.add(WARN, "印章", "印章直径 %.1f mm" % mm, "规则要求 %.1f mm（±0.5）" % want,
                "按实际章径改「印章.直径_mm」，或换一张等比图")
    if behind != "1":
        rep.add(WARN, "印章", "印章没有衬于文字下方", "behindDoc=%s" % behind,
                "改为 behindDoc=1，让日期压在章上（骑年盖月）")
    if abs(mm - want) <= 0.5 and behind == "1":
        rep.add(OK, "印章", "印章 %.1f mm、衬于文字下方" % mm, "锚在日期段，符合骑年盖月")


def _check_orphan_tail(rep, doc, cfg, tail):
    """末页可能只剩署名/日期/版记：给出「（此页无正文）」提示"""
    tail_ps = set(id(x[1] if isinstance(x, tuple) else x) for x in tail)
    body = [p for p in doc.paragraphs if p.text.strip() and id(p) not in tail_ps]
    if not body:
        return
    last = body[-1].text.strip()
    if len(last) <= 20:
        rep.add(WARN, "版记", "可能出现「此页无正文」",
                "末段正文只有 %d 字（%s…），署名日期容易单独落到一页"
                % (len(last), last[:10]),
                "排版后翻到最后一页确认；若只剩署名日期，在末页正文下加「（此页无正文）」说明")


ELEMENT_CN = {"title": "标题", "zhusong": "主送机关", "body": "正文",
              "sign": "发文机关署名", "date": "成文日期", "roster": "出席/分送名单",
              "passed": "会议通过说明"}


def _check_kind(rep, ctx, paras, idxs, cfg):
    """文种判据：认没认出来、置信度够不够、该文种的要素齐不齐、有没有写不该写的部分"""
    kind = ctx.get("kind")
    name = ctx.get("kind_name") or "未识别"
    conf = float(ctx.get("kind_conf") or 0)
    if not kind:
        rep.add(WARN, "文种", "没认出文种", ctx.get("kind_why") or "标题里没有法定文种词尾",
                "手动选文种后重排；或补齐标题里的“关于……的××”")
        return
    rep.add(OK, "文种", "识别为“%s”" % name,
            "置信度 %.2f；%s" % (conf, ctx.get("kind_why") or ""))
    if conf < 0.8:
        cands = "、".join("%s(%.2f)" % (E.KINDS.KINDS[k]["name"], v)
                         for k, v in (ctx.get("kind_cands") or []) if k in E.KINDS.KINDS)
        rep.add(WARN, "文种", "文种识别置信度低（%.2f）" % conf,
                "候选：%s" % (cands or "—"), "请人工确认文种后再定要素序列")
    seen = {E.classify(i, paras[i].text, ctx, cfg=cfg) for i in idxs}
    miss = E.KINDS.missing(kind, seen)
    if miss:
        rep.add(WARN, "文种", "“%s”缺法定要素" % name,
                "缺：%s" % "、".join(ELEMENT_CN.get(m, m) for m in miss),
                "按该文种要素序列补齐，或改用更合适的文种")
    if (ctx.get("kind_spec") or {}).get("no_zhu") and ctx.get("zhu_idx") is not None:
        rep.add(ERR, "文种", "该文种不写主送机关",
                "“%s”按条例不标主送，第 %d 段却写了“%s”"
                % (name, ctx["zhu_idx"] + 1, paras[ctx["zhu_idx"]].text.strip()[:20]),
                "删掉主送段；需要指名受文单位的改用通知/函", para=ctx["zhu_idx"])


def _check_tail_pin(rep, tail, cfg):
    """版记是否贴版心下边缘：认三种做法——framePr 锚页面底、浮动图框、正文尾部自然到位"""
    if not tail:
        return
    for p in [x[1] if isinstance(x, tuple) else x for x in tail]:
        pPr = p._p.pPr
        if pPr is not None:
            fr = pPr.find(qn("w:framePr"))
            if fr is not None and fr.get(qn("w:vAnchor")) == "page":
                rep.add(OK, "版记", "贴版心下边缘", "framePr 锚定页面底（y=%s 缇）"
                        % fr.get(qn("w:y")))
                return
    rep.add(WARN, "版记", "版记未贴版心下边缘", "版记各段都没有 framePr 锚定页面底",
            "给版记首段挂 framePr（vAnchor=page），或用 Word 量高后钉到版心下缘")
    texts = [(x[1] if isinstance(x, tuple) else x).text.strip() for x in tail]
    cc = [t for t in texts if t.startswith(("抄送", "抄报"))]
    for t in cc:
        if not t.startswith(("抄送：", "抄送:", "抄报：", "抄报:")):
            rep.add(WARN, "版记", "抄送缺「抄送：」前缀", t[:30],
                    "版记首行写「抄送：单位名」，全角冒号，末尾不加句号")
    if cc and not any(re.search(r"印发\s*$", t) for t in texts):
        rep.add(ERR, "版记", "缺印发机关和印发日期", "有抄送但没找到「…印发」行",
                "版记最后一行：印发机关 + 空格 + 印发日期 + 「印发」")


def _body_size(cfg):
    return float(cfg["size_body"])


def _note_size(cfg):
    opt = (cfg.get("要素") or {}).get("附注") or {}
    return float(opt.get("字号_磅") or cfg["size_body"])


def _note_left(cfg):
    opt = (cfg.get("要素") or {}).get("附注") or {}
    return float(opt.get("左空_字", 2))


def _check_body(rep, doc, cfg, fonts):
    paras = list(doc.paragraphs)
    skip = set()
    filled = [i for i, p in enumerate(paras) if p.text.strip()]
    cover_zone = set(filled[:6])
    _pos = {i: k for k, i in enumerate(filled)}          # 只在前 6 个非空段里找版头要素
    for i, p in enumerate(paras):
        text = p.text.strip()
        if not text or _has_red(p):
            skip.add(i)
            continue
        if i in cover_zone and _cover_like(p, text):
            skip.add(i)
            continue
        if _is_tail_para(p, text, cfg, near_end=(_pos.get(i, 0) >= len(filled) - 5)):
            skip.add(i)
    ctx = E.build_context(paras, skip, cfg)
    idxs = [i for i in range(len(paras)) if i not in skip]
    rep.paras = len(idxs)
    rep.chars = sum(len(re.sub(r"\s", "", paras[i].text)) for i in idxs)
    _check_kind(rep, ctx, paras, idxs, cfg)
    _check_seal(rep, doc, cfg)

    # 段内多余空格：正文实义段里连续 2 个及以上空格（全角/半角混排也算）
    bad_gap = []
    for i in idxs:
        t = paras[i].text
        if not re.search(r"[\u4e00-\u9fa5]", t):
            continue
        for m in re.finditer(r"[\u3000 ]{2,}", t):
            if m.start() == 0 or m.end() == len(t):
                continue                   # 段首段尾的留白由缩进/对齐控制
            bad_gap.append((i, t[max(0, m.start() - 6):m.end() + 6]))
            break
    if bad_gap:
        rep.add(WARN, "空格", "段中多余空格 %d 处" % len(bad_gap),
                "；".join("第 %d 段「…%s…」" % (i + 1, s.replace("　", "□")) for i, s in bad_gap[:3]),
                "中文段落内不加空格，删除多余空白")

    f_body = E.pick_font(cfg["font_body"], fonts)
    f_title = E.pick_font(cfg["font_title"], fonts)
    f_h1 = E.pick_font(cfg["font_h1"], fonts)
    f_h2 = E.pick_font(cfg["font_h2"], fonts)
    c_title = list(cfg["font_title"])
    c_h1 = list(cfg["font_h1"])
    c_h2 = list(cfg["font_h2"])
    c_body = list(cfg["font_body"])
    nb, nt = float(cfg["size_body"]), float(cfg["size_title"])
    ind = float(cfg.get("indent_chars", 2))
    fixed_pt = float(cfg["line_value"]) if cfg.get("line_mode") == "fixed" else None
    _gb = E.PRESETS["gb9704"]
    sign_r = cfg.get("sign_right_chars", _gb["sign_right_chars"])
    date_r = cfg.get("date_right_chars", _gb["date_right_chars"])
    # 右空跟排版层用同一条口径（盖章件署名以日期居中；不盖章件日期右移 2 字），
    # 否则校验器会拿"不盖章"的期望值去判"盖章件"的产物，自己打自己
    _sg = _dt = None
    for _i, _k in (ctx.get("sign_idx") or {}).items():
        if _k == "sign" and _sg is None:
            _sg = paras[_i].text
        elif _k == "date":
            _dt = paras[_i].text
    try:
        _sr, _dr = E.LAYOUT.sign_date_right(cfg, _sg, _dt)
        if _sr is not None:
            sign_r, date_r = _sr, _dr
    except Exception:
        pass

    # kind -> (字体候选链, 字号, 对齐, 首行缩进, 左缩进, 右缩进)
    want = {
        "title": (c_title, nt, "center", 0, None, None),
        "title_cont": (c_title, nt, "center", 0, None, None),
        "zhusong": (c_body, nb, "left", 0, None, None),
        "h1": (c_h1, nb, "left", ind, None, None),
        "h2": (c_h2, nb, "left", ind, None, None),
        "h3": (c_body, nb, "left", ind, None, None),
        "h4": (c_body, nb, "left", ind, None, None),
        "body": (c_body, nb, "justify", ind, None, None),
        "roster": (c_body, nb, "justify", 0, 0, None),
        "attach": (c_body, nb, "left", 0, ind, None),
        "attach_cont": (c_body, nb, "left", 0, ind, None),
        "attach_page": (c_body, nb, "left", 0, 0, None),
        "attach_title": (c_title, nt, "center", 0, 0, None),
        "note": (c_body, _note_size(cfg), "left", 0, _note_left(cfg), None),
        "sign": (c_body, nb, "right", None, 0, sign_r),
        "date": (c_body, nb, "right", None, 0, date_r),
        "figure": (c_body, nb, "center", 0, 0, None),
    }

    bad_font, bad_indent, bad_align, bad_line = [], [], [], []
    degraded = []
    kinds = {}
    kind_of = {}
    prev = None
    for i in idxs:
        p = paras[i]
        text = p.text.strip()
        kind = E.classify(i, p.text, ctx, prev, cfg)
        prev = kind
        kind_of[i] = kind
        kinds[kind] = kinds.get(kind, 0) + 1
        if kind not in want:
            continue
        run = _first_run(p)
        if run is None:
            continue
        fname, fsize, _bold, _color = _run_font(run, p)
        cands, wsize, walign, wind, wleft, wright = want[kind]
        # 字体：以标准首选比对；首选未装而按候选链降级的，单独记一条说明
        if cands and fname and fname != cands[0]:
            substituted = (cands[0] not in fonts) and fname == E.pick_font(cands, fonts)
            if substituted:
                degraded.append((KIND_CN.get(kind, kind), cands[0], fname))
            else:
                pos = cands.index(fname) if fname in cands else -1
                # 候选链不在结论里铺开（那是规则文件的实现细节）：
                # 先说该用哪一款，其余同族替代品放括号最后一句
                label = cands[0] if len(cands) == 1 else "%s（或同族 %s）" % (
                    cands[0], cands[1])
                bad_font.append((i, KIND_CN.get(kind, kind), label, fname, pos > 0))
        # 字号
        if fsize is not None and abs(fsize - wsize) > _tol()[1]:
            bad_font.append((i, KIND_CN.get(kind, kind), "%s" % size_cn(wsize),
                             size_cn(fsize), False))
        if _para_has_graphic(p):
            # 图片/题注段的行与缩进由图片本身定位，不套正文口径
            continue
        got = _ind(p)
        # 附件条目带「1.」编号时是悬挂缩进：左空=2字+编号宽，首行=-编号宽（与排版同一算法）
        if kind in ("attach", "attach_cont"):
            _m = re.match(r"^\s*(\d{1,2}\s*[.．、])", paras[i].text.strip())
            if _m:
                _hang = len(re.sub(r"\s", "", _m.group(1)))
                wleft = float(ind) + _hang
                wind = -float(_hang)
        got_first = got["first"] if got["first"] is not None else 0.0
        if wind is not None and abs(got_first - wind) > 0.05:
            bad_indent.append((i, KIND_CN.get(kind, kind), "首行缩进 %.1f 字符" % wind,
                               "首行缩进 %.1f 字符" % got_first))
        if wleft is not None and got["left"] is not None and abs(got["left"] - wleft) > 0.05:
            bad_indent.append((i, KIND_CN.get(kind, kind), "左缩进 %.1f 字符" % wleft,
                               "左缩进 %.1f 字符" % got["left"]))
        if wright is not None and got["right"] is not None and abs(got["right"] - wright) > 0.05:
            bad_indent.append((i, KIND_CN.get(kind, kind), "右缩进 %.1f 字符" % wright,
                               "右缩进 %.1f 字符" % got["right"]))
        a = _align(p) or "left"
        if a != walign:
            bad_align.append((i, KIND_CN.get(kind, kind), ALIGN_CN.get(walign),
                              ALIGN_CN.get(a)))
        mode, val = _line_rule(p)
        if fixed_pt is not None and kind != "figure" and not _para_has_graphic(p):
            if mode == "fixed" and val is not None and abs(val - fixed_pt) > 0.2:
                bad_line.append((i, KIND_CN.get(kind, kind), "固定行距 %.4g 磅" % fixed_pt,
                                 "固定行距 %.4g 磅" % val))
            elif mode in ("multiple", "auto") and val is not None:
                bad_line.append((i, KIND_CN.get(kind, kind), "固定行距 %.4g 磅" % fixed_pt,
                                 "%s 倍行距（未固定）" % ("%g" % val)))

    def flush(group, rows, level, group_name=None):
        if not rows:
            return
        head = rows[:6]
        txt = "；".join("第 %d 段%s 应 %s，实际 %s" % (r[0] + 1, r[1], r[2], r[3])
                       for r in head)
        more = "（另有 %d 处）" % (len(rows) - 6) if len(rows) > 6 else ""
        rep.add(level, group_name or group, "%s %d 处不符" % (group, len(rows)),
                txt + more, "用本工具按当前标准重排一次即可统一",
                para=head[0][0], snippet=paras[head[0][0]].text.strip()[:40])

    hard = [r for r in bad_font if r[4] is False]
    soft = [r for r in bad_font if r[4] is not False]
    if hard:
        flush("字体字号", hard, ERR)
    if soft:
        flush("字体与字号", soft, WARN)
    if bad_indent:
        flush("缩进", bad_indent, ERR)
    if bad_align:
        flush("对齐", bad_align, WARN)
    if bad_line:
        flush("行距", bad_line, ERR)

    if not (bad_font or bad_indent or bad_align or bad_line):
        rep.add(OK, "字符格式", "字体、字号、缩进、对齐、行距",
                "逐段核对 %d 段全部符合" % len(idxs))

    if degraded:
        uniq = []
        for row in degraded:
            if row not in uniq:
                uniq.append(row)
        rep.add(OK, "字体", "首选字体没装，改用了候选",
                "；".join("%s用「%s」代替「%s」" % (r[0], r[2], r[1]) for r in uniq[:4])
                + ("（另有 %d 类）" % (len(uniq) - 4) if len(uniq) > 4 else ""),
                "装齐字体后可与标准完全一致（版式页「字体体检」可一键安装）")

    if kinds:
        rep.add(OK, "识别", "结构识别",
                "、".join("%s %d 段" % (KIND_CN.get(k, k), v)
                          for k, v in sorted(kinds.items(), key=lambda x: -x[1])))
    rep._ctx = ctx
    rep._paras = paras
    rep._idxs = idxs
    rep._kinds = kinds
    rep._kind_of = kind_of


def _check_elements(rep, doc, cfg):
    ctx = getattr(rep, "_ctx", {})
    paras = getattr(rep, "_paras", [])
    idxs = getattr(rep, "_idxs", [])
    if not idxs:
        rep.add(ERR, "要素", "文档没有正文", "除版头外没有可排内容", "检查文件是否有正文")
        return

    has_title = ctx.get("title_idx") is not None
    rep.add(OK if has_title else ERR, "要素", "标题",
            "第 %d 段：%s" % (ctx["title_idx"] + 1, paras[ctx["title_idx"]].text.strip()[:30])
            if has_title else "没识别到标题（首段是层级标题或以标点结尾）",
            "" if has_title else "标题应单独成段、不加序号、末尾不加标点")

    zhu = ctx.get("zhu_idx")
    minutes = _is_minutes(paras, idxs, ctx)
    if minutes:
        # 会议纪要本来就没有主送、署名、成文日期这三样，不按这三条报缺
        rep.add(OK, "要素", "会议纪要格式",
                "按会议纪要格式：不设主送机关、发文机关署名与成文日期，末尾为出席/请假/列席/分送")
    else:
        rep.add(OK if zhu is not None else WARN, "要素", "主送机关",
                "第 %d 段：%s" % (zhu + 1, paras[zhu].text.strip()[:30]) if zhu is not None
                else "没识别到主送机关（顶格、全角冒号结尾）",
                "" if zhu is not None else "上行文、下行文一般都要主送机关；普发性文件可省")
    if zhu is not None and paras[zhu].text.strip().endswith(":"):
        rep.add(WARN, "文字", "主送机关用半角冒号",
                "第 %d 段：%s" % (zhu + 1, paras[zhu].text.strip()[:30]),
                "应为全角「：」", para=zhu)

    dates = [i for i in idxs
             if E.RE_DATE.match(paras[i].text.strip()) or E.RE_DATE_ISO.match(paras[i].text.strip())]
    # 有的文种按条例就不署成文日期（公报只有标题+正文），别拿通用规则去卡它
    _seq = (ctx.get("kind_spec") or {}).get("seq") or ()
    need_date = (not _seq) or ("date" in _seq)
    if not minutes and need_date:
        rep.add(OK if dates else ERR, "要素", "成文日期",
                "第 %d 段：%s" % (dates[-1] + 1, paras[dates[-1]].text.strip()) if dates
                else "没找到成文日期（xxxx年x月x日）",
                "" if dates else "正文末尾应署成文日期，阿拉伯数字、年月日齐全",
                para=dates[-1] if dates else None)

        signs = [i for i in ctx.get("sign_idx", {}) if ctx["sign_idx"][i] == "sign"]
    if not minutes and (not _seq or "sign" in _seq):
        rep.add(OK if signs else WARN, "要素", "发文机关署名",
                "第 %d 段：%s" % (signs[0] + 1, paras[signs[0]].text.strip()[:30]) if signs
                else "没识别到发文机关署名", "" if signs else "署名在日期上方、距右边界约 4 字")

    # 附注：可选要素，有就查位置与缩进（缩进在正文比对里查），这里只说认得出来
    notes = sorted(ctx.get("note_idx") or [])
    if notes:
        rep.add(OK, "要素", "附注", "第 %d 段：%s" % (notes[0] + 1,
                paras[notes[0]].text.strip()[:30]), para=notes[0])
        if not paras[notes[0]].text.strip().startswith("（"):
            rep.add(WARN, "要素", "附注没加圆括号",
                    "第 %d 段：%s" % (notes[0] + 1, paras[notes[0]].text.strip()[:30]),
                    "附注用圆括号括起来，写在成文日期下一行、左空二字", para=notes[0])
    elif dates:
        # 没认出附注：看看成文日期后面那一段是不是漏了括号的附注
        for j in range(dates[-1] + 1, min(dates[-1] + 3, len(paras))):
            t = paras[j].text.strip()
            if not t or t.startswith(("抄送", "抄送:")) or P.RE_NOTE.match(t):
                continue
            if _has_line(paras[j]) or "\t" in paras[j].text:
                continue
            if re.search(r"联系人|联系电话|电话|传真|邮编|邮箱", t):
                rep.add(WARN, "要素", "附注没加圆括号",
                        "第 %d 段：%s" % (j + 1, t[:30]),
                        "附注用圆括号括起来，写在成文日期下一行、左空二字", para=j)
            break

    # 附件正文：要另起一页，页首标识顶格
    apages = sorted(ctx.get("attach_page") or [])
    if apages:
        nopage = [i for i in apages if not paras[i].paragraph_format.page_break_before]
        if nopage:
            rep.add(ERR, "要素", "附件未另起一页",
                    "、".join("第 %d 段" % (i + 1) for i in nopage[:4]),
                    "附件正文应另起一页，页首标「附件」或「附件1」", para=nopage[0])
        else:
            rep.add(OK, "要素", "附件正文另起一页",
                    "、".join("第 %d 段" % (i + 1) for i in apages[:4]))

    # 机关标志字号：不能小于规则下限（缩成正文大小就不像红头了）
    hd = cfg.get("版头") or {}
    lo = float(hd.get("机关标志最小_磅") or 0)
    hy = next((i for i, p in enumerate(doc.paragraphs[:6])
               if re.search(r"(文件|人民政府|委员会|办公室)$", p.text.strip())
               and len(p.text.strip()) <= 20), None)
    if lo and hy is not None:
        got = [r.font.size.pt for r in doc.paragraphs[hy].runs if r.font.size]
        if got and max(got) < lo - 0.5:
            rep.add(ERR, "版头", "机关标志字号偏小",
                    "第 %d 段 %.1f 磅，规则下限 %.0f 磅（红头要醒目）"
                    % (hy + 1, max(got), lo),
                    "机关标志用红色小标宋，字号按机关名称字数在 %0.f–%.0f 磅之间取"
                    % (lo, float(hd.get("机关标志最大_磅") or 44)), para=hy)

    # 标题字号：二号（22 磅），小了整篇气势就塌了
    ti = ctx.get("title_idx")
    if ti is not None:
        want_pt = float(cfg.get("size_title") or 22)
        got = [r.font.size.pt for r in paras[ti].runs if r.font.size]
        if got and all(abs(g - want_pt) > 0.5 for g in got):
            rep.add(ERR, "要素", "标题字号",
                    "第 %d 段标题 %.1f 磅，规则为 %.1f 磅（二号）" % (ti + 1, got[0], want_pt),
                    "标题用二号方正小标宋简体", para=ti)

    # 要素顺序
    order = []
    for key, idx in (("标题", ctx.get("title_idx")), ("主送机关", zhu),
                     ("成文日期", dates[-1] if dates else None)):
        if idx is not None:
            order.append((idx, key))
    order.sort()
    names = [k for _, k in order]
    want_order = [k for k in ("标题", "主送机关", "成文日期") if k in names]
    if names and names != want_order:
        rep.add(ERR, "要素", "要素顺序", "实际顺序：%s（应 %s）"
                % (" → ".join(names), " → ".join(want_order)),
                "份号→密级→紧急程度→发文字号→签发人→标题→主送→正文→附件说明→署名→日期→附注→附件→抄送→印发")
    elif names:
        rep.add(OK, "要素", "要素顺序", " → ".join(names))

    # 页码
    if cfg.get("page_numbers"):
        secs = list(doc.sections)
        need_even = cfg.get("page_pos") == "odd_even"
        has = all(_footer_has_page(s, need_even) for s in secs)
        even_ok = True
        if cfg.get("page_pos") == "odd_even":
            try:
                even_ok = doc.settings.element.find(qn("w:evenAndOddHeaders")) is not None
            except Exception:
                even_ok = False
        if not has:
            rep.add(ERR, "页码", "没有页码", "页脚里没有 PAGE 域",
                    "勾选「加页码」重排一次")
        elif not even_ok:
            rep.add(WARN, "页码", "页码未开奇偶页不同",
                    "标准要求单页居右、双页居左", "文档设置里开启「奇偶页不同」")
        else:
            rep.add(OK, "页码", "页码：— 1 —，单页居右、双页居左", "页脚含 PAGE 域")


def _check_attach_names(rep, paras, idxs, ctx):
    """附件说明里写的名字，与后面真正的附件标题要对得上"""
    kind_of = getattr(rep, "_kind_of", {}) or {}
    said, real = [], []
    for i in idxs:
        t = paras[i].text.strip()
        k = kind_of.get(i)
        if k == "attach":
            body = re.sub(r"^附件\s*[0-9０-９]{0,2}\s*[：:]\s*", "", t)
            for one in re.split(r"[；;]", body):
                one = re.sub(r"^\s*\d{1,2}\s*[.．、]\s*", "", one).strip()
                if one:
                    said.append((i, one))
        elif k == "attach_title":
            real.append((i, t))
    # 只有「附件：」或「附件：无」——等于写了附件说明却没说是什么附件
    for i in idxs:
        t = paras[i].text.strip()
        if kind_of.get(i) != "attach":
            continue
        body = re.sub(r"^附件\s*[0-9０-９]{0,2}\s*[：:]\s*", "", t).strip(" 　。")
        if body in ("", "无", "暂无"):
            rep.add(WARN, "要素", "附件说明为空",
                    "第 %d 段只写了「%s」，没写附件名称" % (i + 1, t[:16]),
                    "有附件就写全称，没有附件就删掉这行", para=i, snippet=t[:40])
            return
    if not said:
        return
    real_txt = " ".join(x for _i, x in real)
    def _bad(n):
        if not real_txt:
            return False
        return n[:8] not in real_txt or all(len(n) < 0.6 * len(r) for _i, r in real)
    miss = [(i, n) for i, n in said if _bad(n)]
    if real and miss:
        i, n = miss[0]
        rep.add(WARN, "要素", "附件名称与附件标题不一致",
                "第 %d 段附件说明写「%s」，后面的附件标题是「%s」（说明应写附件全称）"
                % (i + 1, n[:20], real[0][1][:20]),
                "附件说明里的名字要和附件标题逐字一致（含书名号）", para=i,
                snippet=n[:40])
    elif said and not real:
        i, n = said[0]
        rep.add(WARN, "要素", "有附件说明但没找到附件正文",
                "第 %d 段写了「附件：%s」，全文没找到「附件」页首标识"
                % (i + 1, n[:20]),
                "确认附件是否漏附，或把附件正文一并放进这份文件", para=i,
                snippet=n[:40])


def _check_text(rep, doc):
    paras = getattr(rep, "_paras", [])
    idxs = getattr(rep, "_idxs", [])
    if not idxs:
        return
    ctx = getattr(rep, "_ctx", {})

    # 发文字号（含被当成版头跳过的段，整体扫一遍）
    raw = [p.text for p in doc.paragraphs]
    brackets = [i for i, t in enumerate(raw)
                if re.search(r"[\[［【〖]\s*[0-9０-９]{4}\s*[\]］】〗]\s*[0-9０-９]+\s*号", t)]
    # 文号通常在标题前后、可能整段被当版头跳过，所以在「标题附近」找
    ti = ctx.get("title_idx")
    area = range(0, min(len(paras), (ti if ti is not None else 3) + 3))
    wen = [i for i in area if E.RE_WENHAO.match(paras[i].text.strip())]
    if brackets:
        rep.add(ERR, "文字", "发文字号括号不对（用了方头括号）",
                "第 %d 段：%s（文号年份应用六角括号〔〕）"
                % (brackets[0] + 1, raw[brackets[0]].strip()[:40]),
                "年份用六角括号〔〕，不加「第」、不编虚位", para=brackets[0])
    elif wen:
        rep.add(OK, "文字", "发文字号格式", paras[wen[0]].text.strip()[:40])

    # 日期写法
    date_i = None
    for i in idxs[-8:]:
        t = paras[i].text.strip()
        if not (E.RE_DATE.match(t) or E.RE_DATE_ISO.match(t)):
            continue
        date_i = i
        if E.RE_DATE_ISO.match(t):
            rep.add(ERR, "文字", "日期用了短横线格式", "第 %d 段：%s" % (i + 1, t),
                    "应写成「2026年12月14日」", para=i)
        elif re.search(r"[〇零一二三四五六七八九十]", re.sub(r"年|月|日", "", t)):
            rep.add(WARN, "文字", "日期用了汉字数字", "第 %d 段：%s" % (i + 1, t),
                    "标准要求阿拉伯数字，月份「零」写作「0」", para=i)
        elif re.search(r"年\s*0\d\s*月|月\s*0\d\s*日", t):
            rep.add(WARN, "文字", "日期编了虚位", "第 %d 段：%s" % (i + 1, t),
                    "月、日不编虚位：1 月不写「01」，5 日不写「05」", para=i)
        elif not re.search(r"日\s*$", t):
            rep.add(WARN, "文字", "日期缺「日」", "第 %d 段：%s" % (i + 1, t),
                    "年月日要标全", para=i)
        break

    # 标题书名号
    ti = ctx.get("title_idx")
    if ti is not None:
        t = paras[ti].text.strip()
        names = re.findall(r"《([^》]{1,60})》", t)
        law_like = bool(names) and all(
            re.search(r"(法|条例|规定|办法|细则|规则|决定|意见|通知|方案|标准|规划)$", x)
            for x in names)
        if ("《" in t or "》" in t) and not law_like:
            rep.add(WARN, "文字", "标题里出现书名号", "第 %d 段：%s" % (ti + 1, t[:40]),
                    "仅法规、文件名称可保留书名号，其余应去掉", para=ti)
        if t.endswith(("。", "；", "，", "、", "：", ".")):
            rep.add(ERR, "文字", "标题末尾有标点", "第 %d 段：%s" % (ti + 1, t[-20:]),
                    "标题末尾不加标点", para=ti)

    # 用空格凑缩进 / 半角标点
    space_ind = [i for i in idxs if paras[i].text[:1] in ("\u3000", " ")]
    if space_ind:
        rep.add(WARN, "文字", "段落开头用空格凑缩进", "共 %d 段（如第 %d 段）"
                % (len(space_ind), space_ind[0] + 1),
                "首行缩进应设段落格式，不要打空格", para=space_ind[0])
    half = []
    for i in idxs:
        t = paras[i].text
        if re.search(r"[\u4e00-\u9fa5][,;:!?]|[\u4e00-\u9fa5]\.(?![0-9])", t):
            half.append(i)
    if half:
        rep.add(WARN, "文字", "中文里混用半角标点", "共 %d 段（如第 %d 段）"
                % (len(half), half[0] + 1), "正文标点应为全角", para=half[0])

    _check_text_more(rep, paras, idxs, ctx, date_i, wen)
    _check_attach_names(rep, paras, idxs, ctx)


def _cn_num(s):
    """把「一」「十二」「二十三」这类序号转成整数；认不出返回 None"""
    DIG = "〇一二三四五六七八九"
    if not s or any(c not in DIG + "十百" for c in s):
        return None
    if "百" in s:
        return None                      # 公文层次很少过百，不折腾
    if "十" in s:
        left, _, right = s.partition("十")
        tens = 1 if not left else DIG.find(left)
        ones = 0 if not right else DIG.find(right)
        if tens < 0 or ones < 0:
            return None
        return tens * 10 + ones
    return DIG.find(s) if len(s) == 1 else None


SEQ_PAT = (
    ("h1", re.compile(r"^([一二三四五六七八九十]+)、")),
    ("h2", re.compile(r"^（([一二三四五六七八九十]+)）")),
    ("h3", re.compile(r"^(\d+)[.．、]")),
    ("h4", re.compile(r"^（(\d+)）")),
)
SEQ_CN = {"h1": "一级标题（一、）", "h2": "二级标题（（一））",
          "h3": "三级标题（1.）", "h4": "四级标题（（1））"}


def _check_text_more(rep, paras, idxs, ctx, date_i, wen):
    """文字口径的第二组检查：文号年份、序号连续、标点习惯、主送冒号、段中空格"""
    kind_of = getattr(rep, "_kind_of", {}) or {}

    # 文号年份 vs 成文日期年份：换年时最容易漏改一处
    if wen and date_i is not None:
        m = re.search(r"〔\s*(\d{4})\s*〕", paras[wen[0]].text)
        d = re.search(r"(\d{4})\s*年", paras[date_i].text)
        if m and d and m.group(1) != d.group(1):
            rep.add(ERR, "文字", "文号年份与成文日期不一致",
                    "第 %d 段文号是 %s 年，第 %d 段落款是 %s 年"
                    % (wen[0] + 1, m.group(1), date_i + 1, d.group(1)),
                    "两处年份应一致，改完再重排一次", para=wen[0],
                    snippet=paras[wen[0]].text.strip()[:40])

    # 序号连续性：同层次里头一个应为 1，之后逐段 +1
    bad_seq = []
    for kind, pat in SEQ_PAT:
        want = 1
        for i in idxs:
            if kind_of.get(i) != kind:
                continue
            t = paras[i].text.strip()
            m = pat.match(t)
            if not m:
                continue
            raw = m.group(1)
            got = int(raw) if raw.isdigit() else _cn_num(raw)
            if got is None:
                continue
            if got != want:
                bad_seq.append((i, kind, raw, want))
            want = got + 1               # 从这里接着数，避免后面全报
    if bad_seq:
        def _show(kind, n):
            return _num_cn(n) if kind in ("h1", "h2") else n
        head = bad_seq[:4]
        rep.add(WARN, "文字", "序号不连续",
                "；".join("第 %d 段%s 写的是「%s」，按顺序应为「%s」"
                          % (i + 1, SEQ_CN[k], raw, _show(k, want))
                          for i, k, raw, want in head)
                + ("（另有 %d 处）" % (len(bad_seq) - 4) if len(bad_seq) > 4 else ""),
                "层次序号要连号，中间删段后记得顺延", para=head[0][0],
                snippet=paras[head[0][0]].text.strip()[:40])

    # 层级跳级：一级后面直接出四级（「一、」下一段就是「（1）」），中间两层空了
    order = {"h1": 1, "h2": 2, "h3": 3, "h4": 4}
    last_k, last_i = None, None
    jumps = []
    for i in idxs:
        k = kind_of.get(i)
        if k not in order:
            continue
        if last_k is not None and order[k] - order[last_k] >= 2:
            jumps.append((i, last_k, k))
        last_k, last_i = k, i
    if jumps:
        i, pk, k = jumps[0]
        rep.add(ERR, "文字", "层次序号跳级",
                "第 %d 段是%s，上一级是%s「%s」，中间缺一级"
                % (i + 1, SEQ_CN[k], SEQ_CN[pk], paras[last_i].text.strip()[:16]
                   if last_i is not None else ""),
                "按「一、→（一）→1.→（1）」逐级往下，不能跳层", para=i,
                snippet=paras[i].text.strip()[:40])

    # 文号不编虚位：〔2026〕008 号 → 应为 8 号
    # 文号段常带制表符（后面跟签发人）或被当版头跳过，这里直接全文扫，不依赖 wen
    for i in range(len(paras)):
        m = re.search(r"[〔\[［【]\s*(\d{4})\s*[〕\]］】]\s*(0+)(\d+)\s*号", paras[i].text)
        if m:
            rep.add(ERR, "文字", "发文字号编了虚位",
                    "第 %d 段：%s（序号应为 %s 号）"
                    % (i + 1, paras[i].text.strip()[:40], m.group(3)),
                    "发文字号不编虚位、不加「第」，年份写全四位", para=i,
                    snippet=paras[i].text.strip()[:40])
            break

    # 标点重复：句号、逗号、顿号叠用，或感叹问号连打
    dup = [i for i in idxs
           if re.search(r"[。，、；：,.;:]{2,}|[！？!?]{2,}", paras[i].text)]
    if dup:
        rep.add(WARN, "文字", "标点重复连用", "共 %d 段（如第 %d 段：%s）"
                % (len(dup), dup[0] + 1, paras[dup[0]].text.strip()[:30]),
                "一个位置只留一个标点", para=dup[0])

    # 半角括号、半角引号混进中文：与标点分开报，改法不同
    hb, hq = [], []
    for i in idxs:
        t = paras[i].text
        if re.search(r"[\u4e00-\u9fa5]\s?\(|\)\s?[\u4e00-\u9fa5]", t):
            hb.append(i)
        if re.search(r"[\u4e00-\u9fa5][\"']|[\"'][\u4e00-\u9fa5]", t):
            hq.append(i)
    if hb:
        rep.add(WARN, "文字", "中文里用了半角括号", "共 %d 段（如第 %d 段）"
                % (len(hb), hb[0] + 1), "中文语境应用全角（），英文缩写与文号除外", para=hb[0])
    if hq:
        rep.add(WARN, "文字", "中文里用了半角引号", "共 %d 段（如第 %d 段）"
                % (len(hq), hq[0] + 1), "引号应为“ ”‘ ’", para=hq[0])

    # 主送机关末尾冒号
    zs = [i for i in idxs if kind_of.get(i) == "zhusong"]
    if zs:
        t = paras[zs[0]].text.strip()
        if t and not t.endswith(("：", ":")):
            rep.add(WARN, "文字", "主送机关末尾没有冒号",
                    "第 %d 段：%s" % (zs[0] + 1, t[:40]),
                    "主送机关后用全角冒号收尾", para=zs[0])
        else:
            rep.add(OK, "文字", "主送机关收尾冒号", t[:40])

    # 段中全角空格：多半是拿空格对位，重排后位置会乱
    mid = [i for i in idxs if "\u3000" in paras[i].text.strip()[1:]]
    if mid:
        rep.add(WARN, "文字", "段中用全角空格对位", "共 %d 段（如第 %d 段）"
                % (len(mid), mid[0] + 1), "对齐请用缩进或制表位，不要打空格", para=mid[0])


def _num_cn(n):
    DIG = "〇一二三四五六七八九"
    if n < 10:
        return DIG[n]
    if n < 20:
        return "十" + ("" if n % 10 == 0 else DIG[n % 10])
    return DIG[n // 10] + "十" + ("" if n % 10 == 0 else DIG[n % 10])


def _check_tables(rep, doc, cfg):
    try:
        tables = list(doc.tables)
    except Exception:
        return
    if not tables:
        return
    want = float(cfg.get("size_table", 12))
    off = 0
    for tb in tables:
        for row in tb.rows:
            for cell in row.cells:
                for p in cell.paragraphs:
                    r = _first_run(p)
                    if r is None:
                        continue
                    _n, size, _b, _c = _run_font(r, p)
                    if size is not None and abs(size - want) > _tol()[1]:
                        off += 1
    if off:
        rep.add(WARN, "表格", "表格字号不统一", "%d 处与 %s 不符" % (off, size_cn(want)),
                "表格字号在版式页可调；同一张表内应统一")
    else:
        rep.add(OK, "表格", "表格字号 %s" % size_cn(want), "共 %d 张表" % len(tables))


def sibling_pdf(path):
    """同名 PDF：和 docx 放一起的那个；没有就 None"""
    if not path:
        return None
    pdf = os.path.splitext(path)[0] + ".pdf"
    return pdf if os.path.exists(pdf) else None


def write_report(rep, target, fmt="md"):
    """把一份报告按 fmt 落盘；返回路径，写失败返回 None。

    O02：`md` / `json` 都从这里出去，界面「导出报告」与 CLI 用同一套写盘逻辑，
    不会出现「界面导出的 JSON 少字段、CLI 导出的多字段」这种两套契约。
    """
    try:
        d = os.path.dirname(os.path.abspath(target))
        if d and not os.path.isdir(d):
            os.makedirs(d, exist_ok=True)
        if fmt == "json":
            body = json.dumps(rep.to_dict(), ensure_ascii=False, indent=1)
        else:
            body = rep.to_markdown()
        with open(target, "w", encoding="utf-8") as f:
            f.write(body)
        return target
    except Exception:
        return None


def report_for(path, out_md=None, cfg=None, preset_key="gb9704", pdf="auto", fmt="md"):
    """命令行用：校验并把报告写到 out_md（默认同名 _校验报告.md / .json）

    pdf 默认 auto —— 有同名 PDF 就顺带做几何核对。
    """
    if pdf == "auto":
        pdf = sibling_pdf(path)
    rep = check_docx(path, cfg=cfg, preset_key=preset_key, pdf=pdf)
    md = rep.to_markdown()
    ext = ".json" if fmt == "json" else ".md"
    if out_md is None:
        base = os.path.splitext(os.path.basename(path))[0]
        out_md = os.path.join(os.path.dirname(os.path.abspath(path)),
                              base + "_校验报告" + ext)
    out_md = write_report(rep, out_md, fmt)
    try:
        save_reg()
    except ValueError:
        pass                    # 重号时拒绝写回，但不该让「导出报告」因此失败
    return rep, md, out_md


def main(argv=None):
    """命令行：校验 / 列判据 / 开关判据 / 输出 JSON

    python gw_check.py 稿.docx                 → 生成同名校验报告
    python gw_check.py 稿.docx --json r.json   → 机读结果
    python gw_check.py --list-rules            → 列出全部判据（id/开关/组/标题）
    python gw_check.py --disable R012,R013     → 关掉两条（写回 判据表.json）
    python gw_check.py --enable R012           → 打开
    """
    import argparse
    ap = argparse.ArgumentParser(description="公文格式校验器 2.0")
    ap.add_argument("docx", nargs="?")
    ap.add_argument("--preset", default="gb9704")
    ap.add_argument("--json")
    ap.add_argument("--list-rules", action="store_true")
    ap.add_argument("--disable", default="")
    ap.add_argument("--enable", default="")
    a = ap.parse_args(argv)

    reg = _load_reg()
    dups = duplicate_rule_ids(reg)
    if dups and (a.disable or a.enable):
        # R06：重号时一条命令会同时改掉几条无关规则，这种改动是不可见的误操作，
        # 先把冲突说清楚并要求修好，别让用户以为只关了自己想关的那条。
        detail = "；".join("%s → %s" % (rid, "、".join(keys)) for rid, keys in sorted(dups.items()))
        print("判据表里有重号，无法确定要改哪一条：%s" % detail)
        print("请先在 %s 里把重复的 id 改成未占用的编号，再执行 --disable/--enable。" % REG_PATH)
        return 2
    if a.disable or a.enable:
        want = {x.strip().upper() for x in a.disable.split(",") if x.strip()}
        back = {x.strip().upper() for x in a.enable.split(",") if x.strip()}
        hit = 0
        for key, item in reg["判据"].items():
            if item["id"] in want:
                item["enabled"] = False
                hit += 1
            elif item["id"] in back:
                item["enabled"] = True
                hit += 1
        try:
            save_reg()
        except ValueError as exc:
            print(str(exc))
            return 2
        print("已修改 %d 条判据开关 → %s（旧表已备份为 .bak）" % (hit, REG_PATH))
        return 0
    if a.list_rules:
        for key, item in sorted(reg["判据"].items(), key=lambda kv: kv[1]["id"]):
            print("%s  %s  %-6s %s"
                  % (item["id"], "开" if item.get("enabled", True) else "关",
                     item["group"], item["title"]))
        print("共 %d 条（%s）" % (len(reg["判据"]), REG_PATH))
        print("判据表 v%s，指纹 %s"
              % (reg.get("版本"), judge_hash(reg)))
        if dups:
            print("警告：有以下重号，--disable 无法区分 —— %s" % "、".join(sorted(dups)))
        return 0
    if not a.docx:
        ap.print_help()
        return 2
    rep, md, out = report_for(a.docx, preset_key=a.preset)
    print(md.split("\n")[0])
    print(rep.verdict)
    if a.json:
        # O02：原来这里直接 dump items，没有 schema / rule_context / summary，
        # 与界面导出的报告不是同一份契约。现在统一走 to_dict()。
        write_report(rep, a.json, "json")
        print("JSON →", a.json)
    if out:
        print("报告 →", out)
    return 0 if rep.count(ERR) == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())

