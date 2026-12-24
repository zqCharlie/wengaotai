# -*- coding: utf-8 -*-
"""O01–O04 验收：校验结果可解释、可定位、可修复。

四条各自的自检点（对应报告第 9.2 节的「验证」条目）：
  O01  每条结论带 locator；同一段两处同错时只给到段不给字位；点击定位走界面叠层，
       成品 docx 的 SHA-256 在定位前后不变；旧报告（无 locator）仍能打开。
  O02  check_report_v1 契约字段齐全；to_dict → from_dict → to_dict 对称；
       Markdown 六列且 snippet 与 fix 同时存在（老版 `snippet or fix` 会丢 fix）。
  O03  报告头带规则指纹/判据表版本；把判据表两行换序，指纹与既有 ID 映射不变；
       重号时 save_reg 拒绝写回。
  O04  只有白名单判据可修；修复只动白名单字符；写前备份；撤销后哈希回到原文；
       非白名单条目没有修复器。

运行：py -3.12 tests/test_o01_o04.py
"""
import hashlib
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SRC = os.path.join(ROOT, "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)

from docx import Document                                   # noqa: E402

from wengao.check import gw_check as C                       # noqa: E402
from wengao.check import gw_fix as F                         # noqa: E402

FAILED = []
DEMO = os.path.join(ROOT, "samples", "示例-文字毛病.docx")


def rec(name, ok, detail=""):
    print("  [%s] %s%s" % ("PASS" if ok else "FAIL", name,
                           ("  " + str(detail)) if detail else ""))
    if not ok:
        FAILED.append(name)


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def tmpcopy():
    d = tempfile.mkdtemp(prefix="gwo_", dir=tempfile.gettempdir())
    t = os.path.join(d, "case.docx")
    shutil.copy2(DEMO, t)
    return d, t


def build(messy):
    """造一份「只含目标毛病」的稿子：messy=True 时把半角/重复标点/空段都放进去。"""
    d = tempfile.mkdtemp(prefix="gwb_", dir=tempfile.gettempdir())
    p = os.path.join(d, "s.docx")
    doc = Document()
    doc.add_paragraph("关于加强公文格式管理工作的通知")
    doc.add_paragraph("深圳市人民政府办公厅")
    doc.add_paragraph("深府〔2026〕15号")
    doc.add_paragraph("各区人民政府")
    if messy:
        doc.add_paragraph("各单位要按本标准执行。(一)先自查，再报本单位办公室。")
        doc.add_paragraph("任务要落地。。不得推诿、。")
    else:
        doc.add_paragraph("各单位要按本标准执行。（一）先自查，再报本单位办公室。")
        doc.add_paragraph("任务要落地。不得推诿。")
    doc.add_paragraph("深圳市人民政府办公厅")
    doc.add_paragraph("2026年12月15日")
    doc.save(p)
    return d, p


print("=" * 78)
print("O01–O04 验收")
print("=" * 78)

# ---------------------------------------------------------------- O01 定位
print("\n一、O01 结论可定位")
rep = C.check_docx(DEMO, preset_key="gb9704")
dd = rep.to_dict()
with_loc = [i for i in dd["items"] if i.get("locator")]
with_para = [i for i in dd["items"] if i.get("para") is not None]
rec("有段落号的条目都拿到了 locator",
    len(with_loc) == len(with_para), "%d/%d" % (len(with_loc), len(with_para)))
rec("locator 含源/处理后双下标 + 上下文键",
    all({"para_index_source", "para_index_processed", "char_start", "char_end",
         "context_before", "context_after"} <= set(i["locator"]) for i in with_loc))
char_level = [i for i in with_loc if i["locator"].get("char_start") is not None]
rec("部分条目给到字符级区间（不是只有段）", bool(char_level), "%d 条" % len(char_level))
rec("字符级区间与原文一致（切片等于 snippet）",
    all((rep.para_text(i) or "")[i["locator"]["char_start"]:i["locator"]["char_end"]]
        == i["snippet"] for i in char_level
        if i["snippet"] and len(i["snippet"]) <= 60),
    "校验 %d 条" % len(char_level))

# 重复片段不猜字位：同一段里写两遍同样的话
d2, p2 = build(True)
doc2 = Document(p2)
doc2.add_paragraph("重复重复：ABC-测试 ABC-测试")
doc2.save(p2)
rep2 = C.check_docx(p2, preset_key="gb9704")
dup = [i for i in rep2.items if (i.get("snippet") or "") == "ABC-测试" * 1]
rec("同段重复片段不给字符区间（只给到段，不猜）",
    all(i["locator"]["char_start"] is None for i in dup) if dup else True)

# 定位不改文件
d3, p3 = tmpcopy()
before = sha(p3)
rep3 = C.check_docx(p3, preset_key="gb9704")
for it in rep3.items[:5]:
    rep3.para_text(it)          # 定位用的取段落原文
rec("定位取段落原文不修改成品 docx（SHA-256 不变）", sha(p3) == before)

# 旧报告（无 locator 字段）仍可读
legacy = {"schema": C.Report.SCHEMA, "source_file": "old.docx", "items": [
    {"id": "R001", "level": "err", "group": "页面", "title": "旧条目",
     "detail": "", "fix": "改", "para": 2, "snippet": ""}]}
old = C.Report.from_dict(legacy)
rec("旧报告（条目无 locator 键）能读回来", old.count(C.ERR) == 1)
rec("旧报告无 locator 时 para_text 不抛异常", old.para_text(old.items[0]) == "")

# ---------------------------------------------------------------- O02 契约
print("\n二、O02 JSON 契约与 Markdown 保真")
need = {"schema", "tool_version", "generated_at", "preset_key", "source_file",
        "verdict", "summary", "items", "rule_context"}
rec("契约字段齐全", need <= set(dd), sorted(need - set(dd)))
rec("schema 名固定为 check_report_v1", dd["schema"] == "check_report_v1")
item_need = {"id", "level", "group", "title", "detail", "fix", "snippet",
             "locator", "rule_source"}
rec("条目字段齐全", all(item_need <= set(i) for i in dd["items"]),
    [sorted(item_need - set(i)) for i in dd["items"][:1]])
rt = C.Report.from_dict(json.loads(json.dumps(dd))).to_dict()
rec("to_dict → from_dict → to_dict 对称",
    rt["summary"] == dd["summary"] and rt["verdict"] == dd["verdict"]
    and len(rt["items"]) == len(dd["items"]))
rec("JSON 能被 json.tool 解析（可序列化）",
    isinstance(json.loads(json.dumps(dd, ensure_ascii=False)), dict))
try:
    C.Report.from_dict({"schema": "future_v9"})
    rec("不认识的 schema 被拒绝", False)
except ValueError:
    rec("不认识的 schema 被拒绝", True)

md = rep.to_markdown()
head = [ln for ln in md.split("\n") if ln.startswith("| 规则ID |")]
rec("Markdown 表头是六列", bool(head) and head[0].count("|") == 7, head[:1])
# 老 bug：`snippet or fix` 让有 snippet 的条目丢掉 fix。现在两列并存
rows = [ln for ln in md.split("\n") if ln.startswith("| R")]
with_snip = [i for i in rep.items
             if i["level"] in (C.ERR, C.WARN) and i.get("snippet") and i.get("fix")]
ok_pair = True
for i in with_snip[:6]:
    line = [ln for ln in rows if ln.startswith("| %s " % i["id"])]
    if not line:
        continue
    cells = line[0].split(" | ")
    if i["fix"][:6] not in line[0]:
        ok_pair = False
rec("有 snippet 的条目在 Markdown 里仍带修改建议", ok_pair,
    "样例 %d 条" % len(with_snip))
rec("Markdown 带规则指纹与判据表版本",
    "指纹" in md and "判据表" in md)
rec("竖线被转义（不会撑坏表格）",
    "\\|" in md or not any("|" in (i.get("detail") or "") for i in rep.items))

# ---------------------------------------------------------------- O03 溯源
print("\n三、O03 规则来源与版本溯源")
rc = dd["rule_context"]
rec("rule_context 字段齐全",
    {"rule_hash", "rules_schema_version", "judge_table_version",
     "judge_table_hash", "disabled_rules", "app_version"} <= set(rc))
try:
    from wengao.infra import gw_migrate as M
    rec("rule_hash 与 gw_migrate.rule_hash 一致", rc["rule_hash"] == M.rule_hash(rep.cfg))
except Exception as exc:
    rec("rule_hash 与 gw_migrate.rule_hash 一致", False, exc)
rec("每条结论带 rule_source",
    all(i.get("rule_source") in ("factory", "user", "judge_registry", "")
        for i in dd["items"]))
rec("rule_source 说明得出处", all(i.get("rule_source") for i in dd["items"]))

# 判据表换序 → 指纹与 ID 映射都不变
reg = C._load_reg()
keys = list(reg["判据"].keys())
if len(keys) >= 2:
    swapped = {k: reg["判据"][k] for k in reversed(keys)}
    h1 = C.judge_hash(reg)
    h2 = C.judge_hash({"判据": swapped})
    rec("判据表两行换序后指纹不变", h1 == h2, "%s vs %s" % (h1, h2))
    idmap1 = {k: reg["判据"][k]["id"] for k in keys}
    idmap2 = {k: swapped[k]["id"] for k in keys}
    rec("换序后既有规则号映射不变", idmap1 == idmap2)

# 重号拒绝写回
bad = {"版本": 2, "schema": 2, "判据": {
    "a｜x": {"id": "R900", "group": "a", "title": "x", "enabled": True},
    "b｜y": {"id": "R900", "group": "b", "title": "y", "enabled": True}}}
old_reg = C._REG
try:
    C._REG = bad
    try:
        C.save_reg()
        rec("重号时 save_reg 拒绝写回", False)
    except ValueError:
        rec("重号时 save_reg 拒绝写回", True)
finally:
    C._REG = old_reg

# 老表迁移：补 schema/origin，不动 id
legacy_reg = {"版本": 1, "判据": {"g｜t": {"id": "R042", "group": "g",
                                         "title": "t", "enabled": True}}}
mig, changed = C._migrate_reg(dict(legacy_reg, 判据=dict(legacy_reg["判据"])))
rec("老判据表迁移后带 schema=2", mig.get("schema") == 2 and changed)
rec("迁移不改变既有 id", mig["判据"]["g｜t"]["id"] == "R042")
rec("迁移给老条目补 origin", mig["判据"]["g｜t"].get("origin") == "factory")

# ---------------------------------------------------------------- O04 修复
print("\n四、O04 筛选、复制与安全修复")
d4, p4 = build(True)
doc_before = Document(p4)
texts_before = [p.text for p in doc_before.paragraphs]
rep4 = C.check_docx(p4, preset_key="gb9704")
fixable = F.fixable_items(rep4)
rec("能认出可修条目", len(fixable) >= 2, [i["title"] for i in fixable])
rec("非白名单判据没有修复器",
    F.fixer_of({"title": "字体字号 3 处不符"}) == ""
    and F.fixer_of({"title": "纸张与页边距"}) == "")
rec("白名单判据有修复器",
    F.fixer_of({"title": "中文里用了半角括号"}) == "halfwidth"
    and F.fixer_of({"title": "主送机关末尾没有冒号"}) == "zhusong_colon")

plan = F.plan(rep4, p4)
rec("计划里列出待改段落", bool(plan["paras"]), sorted(plan["paras"]))
only_white = True
for r in plan["rows"]:
    # 改动差异只允许出现在白名单字符上：长度不变时逐字比对
    b, a = r["before"], r["after"]
    if len(b) == len(a):
        for x, y in zip(b, a):
            if x != y and F.HALF2FULL.get(x) != y:
                only_white = False
    else:                          # 长度变了只能是新增/删除空白与冒号
        if not (set(a) - set(b) <= set("：") or set(b) - set(a) <= set("　 ")):
            only_white = False
rec("只改白名单字符", only_white)

before_sha = sha(p4)
res = F.apply(rep4, p4, backup=True)
rec("修复成功并留了备份", res["ok"] and bool(res["backup"]), res.get("error"))
rec("备份文件存在", os.path.isfile(res["backup"]))
rec("修复确实改了文件", sha(p4) != before_sha)
after = [p.text for p in Document(p4).paragraphs]
rec("重复标点被归并（「。。」→「。」）", "。。" not in "".join(after))
rec("「、。」不会只剩顿号（句末标点优先）",
    not any(t.endswith("推诿、") for t in after), [t for t in after if "推诿" in t])
rec("半角括号转全角", not any("(一)" in t for t in after))
rep5 = C.check_docx(p4, preset_key="gb9704")
rec("修后可修条目归零或减少",
    len(F.fixable_items(rep5)) < len(fixable),
    "%d → %d" % (len(fixable), len(F.fixable_items(rep5))))

ok, why = F.undo(p4, res["backup"])
rec("撤销成功", ok, why)
rec("撤销后文件哈希与原文完全一致", sha(p4) == before_sha)
rec("撤销后段落文字与原文一致", [p.text for p in Document(p4).paragraphs] == texts_before)

# 文件在算完之后被改：拒绝修复，避免把用户手改的内容盖掉
d6, p6 = build(True)
rep6 = C.check_docx(p6, preset_key="gb9704")
stale = F.plan(rep6, p6)          # 界面预览那一刻算出来的计划
import time as _t
_t.sleep(0.02)
with open(p6, "ab") as f:
    f.write(b"\0")                 # 用户在预览之后又用 Word 改了一次
res6 = F.apply(rep6, p6, plan_obj=stale)
rec("文件在预览后被改动则拒绝修复", not res6["ok"], res6.get("error"))

# 复制建议的文本要素
adv = F.item_advice(fixable[0])
rec("复制建议含规则 ID、位置与改法",
    fixable[0]["id"] in adv and "位置：" in adv, adv.replace("\n", " / ")[:60])

print("\n" + "=" * 78)
if FAILED:
    print("失败 %d 项：" % len(FAILED))
    for n in FAILED:
        print("  -", n)
    sys.exit(1)
print("O01–O04 全部通过")
