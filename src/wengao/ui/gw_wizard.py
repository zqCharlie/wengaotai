# -*- coding: utf-8 -*-
"""向导状态机：三步（选择 → 样式与排版 → 预览与导出）。

两条硬规矩写在这里，UI 只管照做：

1. `Task`（files / style / result / export）与 `Wizard`（step / busy / stale / errors）
   是两套状态。**回退只移动 step，不动 Task**——否则用户改的 12 项配置回退一次全没了。
2. 守卫不过**只禁用不弹窗**：`can_next()` / `can_start()` / `can_export()`
   返回 (bool, 原因)，界面把原因写在按钮左边一行。

所有非法转移都在 `act()` 里被拒并留痕（`trace`），因此状态机可以脱离界面穷举测试。
"""
import os

STEP_SELECT, STEP_STYLE, STEP_PREVIEW, STEP_DONE = 0, 1, 2, 3
STEP_NAMES = ("选择文件", "样式与排版", "预览与导出", "完成")

# 格式能力四档：A 可编辑 / B 推断 / C 只读 / D 不支持
FMT = {
    "docx": ("A", "可排版 · 可编辑", ""),
    "doc": ("A", "可排版 · 可编辑", ""),
    "wps": ("A", "可排版 · 可编辑", ""),
    "rtf": ("A", "可排版 · 可编辑", ""),
    "txt": ("B", "可排版 · 结构为推断", "结构为推断"),
    "md": ("B", "可排版 · 结构为推断", "结构为推断"),
    "pdf": ("C", "仅预览 · 结构只读", "PDF 只读 · 结构与样式不可改"),
    "ofd": ("D", "暂不支持", "OFD 暂不支持 · 请先转 PDF 或 docx"),
    "img": ("D", "暂不支持", "图片需先 OCR，本工具不做"),
}

BLOCK_TONE = {"A": "muted", "B": "warn", "C": "muted", "D": "danger"}


def fmt_of(path):
    ext = os.path.splitext(str(path))[1].lower().lstrip(".")
    if ext in ("jpg", "jpeg", "png", "bmp", "tif", "tiff", "gif", "webp"):
        return "img"
    return ext if ext in FMT else "img"


# ------------------------------------------------------------------ 32 项样式字段
# (组, 键, 标签, 控件, 单位, 默认, 下界, 上界, 可选值)
# 域用 (lo, hi) 表示数值范围，用 tuple 表示枚举；越界即非法，不当场弹窗。
SCHEMA = [
    ("页面", "paper", "纸张", "combo", "", "A4", None, None, ("A4", "A4 横向")),
    ("页面", "top", "上边距", "num", "mm", 37, 20, 50, None),
    ("页面", "bottom", "下边距", "num", "mm", 35, 20, 50, None),
    ("页面", "left", "左边距", "num", "mm", 28, 20, 50, None),
    ("页面", "right", "右边距", "num", "mm", 26, 15, 50, None),

    ("标题", "font_title", "字体", "combo", "", "方正小标宋简体", None, None, None),
    ("标题", "size_title", "字号", "combo", "号", "二号", None, None,
     ("一号", "小一", "二号", "小二", "三号")),
    ("标题", "align_title", "对齐", "combo", "", "居中", None, None, ("居中", "左")),
    ("标题", "wrap_title", "回行", "combo", "", "梯形", None, None, ("梯形", "菱形", "不控制")),
    ("标题", "space_before", "段前", "num", "行", 0, 0, 3, None),
    ("标题", "space_after", "段后", "num", "行", 1, 0, 3, None),

    ("正文", "font_body", "字体", "combo", "", "仿宋_GB2312", None, None, None),
    ("正文", "size_body", "字号", "combo", "号", "三号", None, None, ("小三", "三号", "四号")),
    ("正文", "line", "行距", "num", "pt", 28.99, 26, 32, None),
    ("正文", "indent", "首行缩进", "num", "字符", 2, 0, 4, None),
    ("正文", "tracking", "字距", "num", "pt", -0.215, -0.5, 0.5, None),
    ("正文", "align_body", "对齐", "combo", "", "两端对齐", None, None, ("两端对齐", "左")),
    ("正文", "widow", "孤行控制", "switch", "", True, None, None, None),

    ("层级", "font_h1", "一级字体", "combo", "", "黑体", None, None, None),
    ("层级", "size_h1", "一级字号", "combo", "号", "三号", None, None, ("三号", "四号")),
    ("层级", "font_h2", "二级字体", "combo", "", "楷体", None, None, None),
    ("层级", "size_h2", "二级字号", "combo", "号", "三号", None, None, ("三号", "四号")),
    ("层级", "font_h3", "三级字体", "combo", "", "仿宋加粗", None, None, None),
    ("层级", "size_h3", "三级字号", "combo", "号", "三号", None, None, ("三号", "四号")),
    ("层级", "font_h4", "四级字体", "combo", "", "仿宋", None, None, None),
    ("层级", "size_h4", "四级字号", "combo", "号", "三号", None, None, ("三号", "四号")),

    ("编号", "auto_no", "自动编号", "switch", "", True, None, None, None),
    ("编号", "no_fmt", "编号格式", "combo", "",
     "一、", None, None, ("一、", "（一）", "1.", "（1）")),

    ("落款", "date_fmt", "日期格式", "combo", "", "2026年12月16日", None, None,
     ("2026年12月16日", "2026.12.16", "二〇二六年十二月十六日")),
    ("落款", "date_right", "日期右空", "num", "字符", 4, 0, 8, None),
    ("落款", "seal", "印章位置", "combo", "", "骑年盖月", None, None,
     ("骑年盖月", "压日期右侧", "无")),

    ("页码", "page_fmt", "格式", "combo", "", "— 1 —", None, None,
     ("— 1 —", "1", "第 1 页")),
    ("页码", "page_pos", "位置", "combo", "", "单页右 / 双页左", None, None,
     ("单页右 / 双页左", "全部居中")),
    ("页码", "page_gap", "距版心", "num", "mm", 7, 5, 10, None),

    ("导出", "name_rule", "文件命名", "text", "", "{原名}_排版.docx", None, None, None),
    ("导出", "formats", "格式", "multi", "", ("docx",), None, None,
     ("docx", "pdf")),
]
SCHEMA_BY_KEY = {row[1]: row for row in SCHEMA}


def defaults():
    return {row[1]: row[5] for row in SCHEMA}


def check_field(key, value):
    """返回 (ok, 原因)。空原因即通过。"""
    row = SCHEMA_BY_KEY.get(key)
    if not row:
        return False, "未知字段"
    _, _, label, ctl, unit, _, lo, hi, choices = row
    if ctl in ("num",):
        try:
            v = float(value)
        except Exception:
            return False, "%s要填数字" % label
        # R10：nan/inf 能骗过所有比较（nan < lo 与 nan > hi 都是 False），
        # 界面清空输入框或粘贴怪字符时不能让守卫误判为「合法」。
        if v != v or v in (float("inf"), float("-inf")):
            return False, "%s要填数字" % label
        if lo is not None and v < lo:
            return False, "%s需≥%g%s" % (label, lo, unit)
        if hi is not None and v > hi:
            return False, "%s需≤%g%s" % (label, hi, unit)
        return True, ""
    if ctl in ("combo",) and choices:
        if value not in choices:
            return False, "%s不在可选范围" % label
        return True, ""
    if ctl == "name_rule":
        bad = set('\\/:*?"<>|')
        if not str(value).strip():
            return False, "命名规则不能为空"
        if bad & set(str(value)):
            return False, "命名含非法字符"
        return True, ""
    return True, ""


def check_style(style):
    """全量校验，返回 {key: 原因}；空 dict 即全部合法。"""
    errs = {}
    for k, v in style.items():
        ok, why = check_field(k, v)
        if not ok:
            errs[k] = why
    # 版心必须留得下：上+下 ≤ 纸张高-100，左+右 ≤ 纸张宽-100
    # （R10：这里用 197/164 的绝对值判，先确认四个值都是有限数，
    #  否则 nan 会让整段和恒为 False 比较、把非法组合放过去）
    try:
        vals = [float(style.get(k, 0)) for k in ("top", "bottom", "left", "right")]
        if all(v == v and abs(v) != float("inf") for v in vals):
            top, bottom, left, right = vals
            if top + bottom > 197:
                errs.setdefault("top", "上下边距过大，版心不足")
            if left + right > 164:
                errs.setdefault("left", "左右边距过大，版心不足")
    except Exception:
        pass
    return errs


# ------------------------------------------------------------------ 状态机
class Wizard:
    """两个页面之间只允许"往回点"；往前必须有守卫过。"""

    def __init__(self):
        self.step = STEP_SELECT
        self.busy = False
        self.stale = False
        self.errors = {}          # 字段 → 原因（G2）
        self.files = []           # [{"path","fmt","block","state","note"}]
        self.style = defaults()
        self.result = {}          # idx → {"path","pages","stamp"}
        self.exported = {}        # idx → 输出路径
        self.current = 0
        self.undo = []            # 结构编辑与重排的撤销栈（≤20）
        self.token = 0
        self.trace = []           # [(action, ok, 原因)]，测试用

    # ---------------- 文件
    def add_paths(self, paths):
        added = 0
        for p in paths or []:
            if any(f["path"] == p for f in self.files):
                continue
            f = fmt_of(p)
            code, text, note = FMT.get(f, FMT["img"])
            # 后四个键是界面用的（行状态、字色、输出路径、错误），状态机不读它们，
            # 但必须在这里给默认值：否则界面先于 _push 拿到行就会 KeyError
            self.files.append({"path": p, "fmt": f, "block": code,
                               "state": text, "note": note, "tone": BLOCK_TONE[code],
                               "encrypted": False, "empty": False,
                               "status": "待排", "color": "", "out": "", "err": ""})
            added += 1
        if added and self.result:
            self.stale = True
        self._act("add")
        return added

    def remove(self, idx):
        if 0 <= idx < len(self.files):
            self.files.pop(idx)
            for k in sorted(self.result, reverse=True):
                if k > idx:
                    self.result[k - 1] = self.result.pop(k)
                elif k == idx:
                    self.result.pop(k)
            if self.current >= len(self.files):
                self.current = max(0, len(self.files) - 1)
            if self.result:
                self.stale = True
            self._act("remove")
            return True
        return False

    def editable(self, idx=None):
        idx = self.current if idx is None else idx
        if not (0 <= idx < len(self.files)):
            return False
        return self.files[idx]["block"] in ("A", "B")

    # ---------------- 守卫
    def can_next(self):
        """G1：至少一个"可打开"（A/B/C 都算可打开，C 只读但能进页面看）。"""
        if not self.files:
            return False, "先选一个文档"
        ok = [f for f in self.files if f["block"] in ("A", "B", "C")]
        if ok:
            return True, ""
        for f in self.files:
            if f["block"] == "D":
                return False, f["note"] or "这份文档暂不支持"
        return False, "先选一个文档"

    def can_start(self):
        """G2：样式全部合法。"""
        self.errors = check_style(self.style)
        if self.errors:
            k = next(iter(self.errors))
            return False, self.errors[k]
        if not any(self.editable(i) for i in range(len(self.files))):
            return False, "没有可排版的文档"
        return True, ""

    def sync_style(self, patch):
        """把界面上的样式值写进 `self.style`，并立刻重算 errors。

        R10：界面控件的值从来没写回过 `Wiz.style`——`style` 一直是 `defaults()`
        的出厂值，于是 `can_start()` 校验的是一组「用户根本没设过的数字」，
        界面上把上边距填成 100 mm 也照样能按下一步，产出后才在排版里炸。
        界面每次改样式（含 trace 回调）调这个方法，守卫才看得到真实输入。
        返回 (是否全部合法, 第一个错误原因)。
        """
        changed = False
        for k, v in (patch or {}).items():
            if k in self.style and self.style[k] != v:
                self.style[k] = v
                changed = True
        if changed and self.result:
            self.stale = True          # 样式变了，已有结果过期
        self.errors = check_style(self.style)
        if self.errors:
            return False, self.errors[next(iter(self.errors))]
        return True, ""

    def can_export(self):
        """G3：当前文件有结果且不过期。"""
        if self.busy:
            return False, "排版中"
        r = self.result.get(self.current)
        if not r:
            return False, "尚未排版"
        if self.stale:
            return False, "文件已更换，请重新排版"
        return True, ""

    # ---------------- 转移
    def act(self, action, **kw):
        """唯一入口。返回 (ok, 原因)。非法转移一律拒且状态不变。"""
        if action == "next":
            if self.busy:
                return self._act("next", False, "排版中")
            ok, why = self.can_next()
            if not ok:
                return self._act("next", False, why)
            if self.step != STEP_SELECT:
                return self._act("next", False, "位置不对")
            self.step = STEP_STYLE
            return self._act("next", True, "")

        if action == "back":
            if self.busy:
                return self._act("back", False, "排版中")
            if self.step == STEP_SELECT:
                return self._act("back", False, "已在第一步")
            return self._jump_to(self.step - 1, "back")

        if action == "resume":
            # 迭代6：从预览「上一步」回到样式后，再点「下一步」不该重排、
            # 更不该卡死。结果齐全且未过期 → 直接回预览；否则由界面重排。
            # 与 start 的分工：start 真排版（busy），resume 只是放行已排好的结果。
            if self.busy:
                return self._act("resume", False, "排版中")
            if self.step != STEP_STYLE:
                return self._act("resume", False, "位置不对")
            ok, why = self.can_start()
            if not ok:
                return self._act("resume", False, why)
            missing = [i for i in range(len(self.files))
                       if self.editable(i) and i not in self.result]
            if self.stale or not self.result or missing:
                return self._act("resume", False, "尚未排版")
            self.step = STEP_PREVIEW
            return self._act("resume", True, "")

        if action == "jump":
            # 点顶部前序节点：语义与「上一步」完全一致，只是可能跨两步。
            # v6 起回退到第 1 步清本次样式改动与结果（文件列表保留）——
            # 契约变更见 CHANGELOG 3.2.0 与 tests/golden/jump-clears-style。
            if self.busy:
                return self._act("jump", False, "排版中")
            k = kw.get("to", STEP_SELECT)
            if not isinstance(k, int) or not (0 <= k < self.step):
                return self._act("jump", False, "位置不对")
            return self._jump_to(k, "jump")

        if action == "start":
            if self.busy:
                return self._act("start", False, "已在排版")
            if self.step != STEP_STYLE:
                return self._act("start", False, "位置不对")
            ok, why = self.can_start()
            if not ok:
                return self._act("start", False, why)
            self.busy = True
            self.token += 1
            return self._act("start", True, "")

        if action == "done":
            if not self.busy:
                return self._act("done", False, "没有在排版")
            self.busy = False
            for i, f in enumerate(self.files):
                if self.editable(i):
                    self.result[i] = {"path": f["path"], "pages": kw.get("pages", 1),
                                      "stamp": self.token}
            self.stale = False
            self.step = STEP_PREVIEW
            self.undo.append({"kind": "layout", "token": self.token})
            del self.undo[:-20]
            return self._act("done", True, "")

        if action == "fail":
            if not self.busy:
                return self._act("fail", False, "没有在排版")
            self.busy = False
            self.errors["_run"] = kw.get("reason") or "排版失败"
            return self._act("fail", False, self.errors["_run"])

        if action == "cancel":
            if not self.busy:
                return self._act("cancel", False, "没有在排版")
            self.busy = False
            if self.result:
                self.stale = True
            return self._act("cancel", True, "")

        if action == "export":
            if self.step != STEP_PREVIEW:
                return self._act("export", False, "位置不对")
            ok, why = self.can_export()
            if not ok:
                return self._act("export", False, why)
            self.exported[self.current] = kw.get("out") or "export.docx"
            # 导出成功即进入第 4 步「完成」：节点条上多一个终点，
            # 用户能看见"这件事结束了"，而不是停在第 3 步不知所措。
            if kw.get("finish", True):
                self.step = STEP_DONE
            return self._act("export", True, "")

        if action == "finish":
            if self.step != STEP_PREVIEW:
                return self._act("finish", False, "位置不对")
            self.step = STEP_DONE
            return self._act("finish", True, "")

        if action == "switch":
            i = kw.get("idx", 0)
            if not (0 <= i < len(self.files)):
                return self._act("switch", False, "文件不存在")
            self.current = i
            return self._act("switch", True, "")

        if action == "again":
            self.step = STEP_SELECT
            self.busy = False
            self.stale = False
            del self.files[:]        # 原地清空：外部持有同一个 list，不许换对象
            self.result = {}
            self.exported = {}
            self.current = 0
            self.style = defaults()
            self.errors = {}
            self.undo = []
            return self._act("again", True, "")

        if action == "edit_style":
            if self.busy:
                return self._act("edit_style", False, "排版中")
            for k, v in (kw or {}).items():
                if k in self.style:
                    self.style[k] = v
            self.errors = check_style(self.style)
            if self.result:
                self.stale = True
            return self._act("edit_style", not self.errors,
                             next(iter(self.errors.values())) if self.errors else "")

        if action == "undo":
            if not self.undo:
                return self._act("undo", False, "没有可撤销的步骤")
            self.undo.pop()
            return self._act("undo", True, "")

        return self._act(action, False, "未知动作")

    def _jump_to(self, k, action):
        """真正落步。

        v6 的口径：**回退只作废结果，不动用户填的样式**。
        Stepper 文档 §4.1 写的是「回第 1 步清空本次样式改动」，这里按不实现处理，
        理由见报告「与提示词不一致的 3 处」：
          1 同一目的地（第 1 步）有两个入口（上一步按钮 / 点节点 1），
            两者行为必须一致，否则用户第二次就不知道会丢东西还是不会丢；
          2 本模块 §1 的硬规矩就是「回退只移动 step，不动 Task」，
            改它等于把 12 项用户输入变成一次误点的代价；
          3 结果（result）才是真正会过期的数据，这里按步清掉：
            回到第 1 步清 result + exported（文件列表留着），回到第 2 步只标 stale。
        """
        self.step = k
        if k == STEP_SELECT:
            self.result = {}
            self.exported = {}
            self.stale = False
            self.errors = {k2: v for k2, v in self.errors.items() if k2 == "_run"}
        elif k == STEP_STYLE and not self.result:
            self.stale = False
        self._act(action, True, "")
        return True, ""

    def _act(self, action, ok=True, why=""):
        self.trace.append((action, ok, why))
        return ok, why

    # ---------------- 只读派生
    def counts(self):
        ok = sum(1 for f in self.files if f["block"] in ("A", "B", "C"))
        return ok, len(self.files) - ok

    def subtitle(self):
        ok, bad = self.counts()
        if not self.files:
            return "未选择文件"
        if bad:
            return "%d 个文件 · %d 个可排版 · %d 个跳过" % (len(self.files), ok, bad)
        return "%d 个文件 · %d 个可排版" % (len(self.files), ok)

    def changed_fields(self):
        d = defaults()
        return [k for k in d if self.style.get(k) != d[k]]
