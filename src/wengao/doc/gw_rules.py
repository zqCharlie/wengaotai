# -*- coding: utf-8 -*-
"""排版规则的读写与校验。

默认值来自 gw_engine.PRESETS；用户可以在 %APPDATA%\\GongwenStudio\\rules.json 里
覆盖任意一项，不必改代码。载入时做深合并与合法性检查，坏值不生效并给出原因。
"""

import copy
import json
import os

from wengao.infra import gw_config as CFG
from wengao.doc import gw_engine as E
from wengao.infra import gw_paths as P

# 用户规则落在数据根目录的 config/ 下（gw_paths 统一解析，可迁移）。
# 保留 RULES_DIR / RULES_FILE 旧名：调用点全是 R.RULES_FILE 这种属性访问，
# 用模块级 __getattr__ 做惰性解析，改目录后不用重启就跟着走。


def __getattr__(name):
    if name == "RULES_DIR":
        return P.config_dir()
    if name == "RULES_FILE":
        return P.rules_file()
    raise AttributeError(name)

# 校验器用的判据。出厂值在 规则\出厂规则.json 的「校验」里，这里只取一份副本
CHECK_DEFAULT = copy.deepcopy(CFG.CHECK)

CHECK_FIELDS = {
    "纸张宽_mm": (float, 100, 500),
    "纸张高_mm": (float, 100, 800),
    "纸张容差_mm": (float, 0, 20),
    "页边距容差_mm": (float, 0, 20),
    "字号容差_磅": (float, 0, 5),
    "行距容差_mm": (float, 0, 5),
    "越界容差_mm": (float, 0, 20),
    "采样页数": (int, 1, 50),
    "每页行数": (int, 5, 80),
    "每行字数": (int, 10, 80),
}

# 识别阈值：判断「这段是什么」的字数上限。改它会改变排版结果，类型与范围单独把关
IDENT_FIELDS = {
    "标题最长字数": (int, 10, 500),
    "标题续行最长字数": (int, 5, 200),
    "短行字数": (int, 5, 200),
    "标题短句字数": (int, 5, 200),
    "主送机关最长字数": (int, 5, 200),
    "主送短行字数": (int, 5, 200),
    "署名行字数": (int, 5, 200),
    "标题可带句末标点": bool,
}

IDENT_DOC = {
    "标题最长字数": "超过这么多字的段不当标题（默认 120）",
    "标题续行最长字数": "标题被拆成多段时，后续段算续行的字数上限（默认 40）",
    "短行字数": "附件说明、附件条目的短行上限（默认 40）",
    "标题短句字数": "「一、……」「（一）……」这么长以内才算标题，更长视为正文引用（默认 42）",
    "主送机关最长字数": "「……：」这行最多多少字才算主送机关（默认 50）",
    "主送短行字数": "「各……：」这类短行判主送的字数上限（默认 30）",
    "署名行字数": "结尾署名、日期行的字数上限（默认 30）",
    "标题可带句末标点": "true 时「1.明确责任。」这种带句号的短行仍按标题排（默认 false，与旧基线一致）",
}

# 每个标准必须有的字段与类型（其余字段原样保留，便于自定义扩展）
REQUIRED = {
    "margins_mm": dict, "line_mode": str, "line_value": (int, float),
    "size_body": (int, float), "size_title": (int, float),
    "indent_chars": (int, float), "font_body": list, "font_title": list,
}

FIELD_DOC = {
    "name": "这套标准叫什么，界面上不显示，只作说明",
    "margins_mm": "页边距，单位毫米：top 上、bottom 下、left 左、right 右",
    "footer_mm": "页码距页脚边的距离，毫米",
    "line_mode": "行距方式：fixed=固定值，multiple=倍数",
    "line_value": "行距数值：fixed 时是磅，multiple 时是倍数",
    "size_body": "正文字号，磅（16=三号、12=小四、10.5=五号）",
    "size_title": "标题字号，磅（22=二号）",
    "size_table": "表格字号，磅",
    "size_pagenum": "页码字号，磅",
    "indent_chars": "正文首行缩进字数，公文一般 2",
    "page_numbers": "是否加页码，true/false",
    "page_pos": "页码位置：odd_even=奇偶页外侧，center=居中，right=靠右",
    "remove_blank": "是否删除正文中的空行，true/false",
    "font_body": "正文字体候选链，按顺序取本机装了的第一个",
    "font_title": "标题字体候选链",
    "font_h1": "一级标题字体候选链",
    "font_h2": "二级标题字体候选链",
    "font_pagenum": "页码字体候选链",
    "font_latin": "西文字体",
    "font_header": "版头（红头）机关标志字体候选链",
    "h3_bold": "三级标题是否加粗",
    "title_bold_fallback": "标题字体缺失时是否用加粗替代",
    "body_bold": "正文是否加粗（默认 false）",
    "body_italic": "正文是否倾斜（默认 false）",
    "title_bold": "标题是否加粗（默认 false；为 true 时强制加粗）",
    "title_italic": "标题是否倾斜（默认 false）",
    "font_h3": "三级标题字体候选链（缺省回落正文字体）",
    "size_h1": "一级标题字号，磅（缺省=正文字号）",
    "size_h2": "二级标题字号，磅（缺省=正文字号）",
    "size_h3": "三级标题字号，磅（缺省=正文字号）",
    "size_h4": "四级标题字号，磅（缺省=正文字号）",
    "h1_bold": "一级标题是否加粗（默认 false）",
    "h1_italic": "一级标题是否倾斜（默认 false）",
    "h2_bold": "二级标题是否加粗（默认 false）",
    "h2_italic": "二级标题是否倾斜（默认 false）",
    "h3_italic": "三级标题是否倾斜（默认 false）",
    "h4_bold": "四级标题是否加粗（默认 false）",
    "h4_italic": "四级标题是否倾斜（默认 false）",
    "sign_right_chars": "署名右空字数",
    "date_right_chars": "成文日期右空字数",
    "grid_lines": "每页行数：写入文档网格用（0 = 不写网格，保持原样）",
    "版记": "版记（文末抄送与印发信息）：启用、抄送、印发机关、印发日期，"
            "字号_磅/行距_磅/线粗_八分之一磅/段前_行/左空_字/右空_字",
}

CHECK = copy.deepcopy(CHECK_DEFAULT)
# 出厂快照：直接引用 gw_config 在导入时抓的那一份，任何调用方都只能拿深拷贝
FACTORY = CFG.FACTORY
_state = {"loaded": False, "custom": False, "error": "", "warnings": []}


# ------------------------------------------------------------------ 读写
def defaults():
    """出厂规则：引擎里的标准 + 校验判据"""
    return copy.deepcopy(FACTORY)


def effective():
    return {"标准": copy.deepcopy(E.PRESETS), "校验": copy.deepcopy(CHECK),
            "识别": copy.deepcopy(CFG.IDENT)}


def _deep_merge(base, patch, path, warnings):
    """把 patch 叠到 base 上；类型不对的跳过并记下原因"""
    if not isinstance(patch, dict):
        warnings.append("%s 应该是一个对象，已忽略" % path)
        return base
    for k, v in patch.items():
        if str(k).startswith("_"):
            continue
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            _deep_merge(base[k], v, "%s.%s" % (path, k), warnings)
        else:
            base[k] = v
    return base


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def validate(data):
    """检查一份规则；返回 (规范后的数据, 警告列表, 错误列表)"""
    warns, errs = [], []
    if not isinstance(data, dict):
        return None, warns, ["文件最外层应该是一个 JSON 对象"]

    out = defaults()
    std = data.get("标准", data.get("presets"))
    if std is not None:
        if not isinstance(std, dict):
            errs.append("「标准」应该是一个对象，像 {\"gb9704\": {...}}")
        else:
            known = set(E.PRESETS.keys())
            for key, patch in std.items():
                if str(key).startswith("_"):
                    continue
                if key not in known:
                    warns.append("「标准」里的 %s 不是已知标准，已忽略（可用：%s）"
                                 % (key, "、".join(sorted(known))))
                    continue
                if not isinstance(patch, dict):
                    errs.append("标准 %s 应该是一个对象" % key)
                    continue
                _deep_merge(out["标准"][key], patch, "标准.%s" % key, warns)

            for key, conf in out["标准"].items():
                for field, typ in REQUIRED.items():
                    val = conf.get(field)
                    if val is None:
                        errs.append("标准 %s 缺少 %s" % (key, field))
                    elif isinstance(val, bool) and typ is not bool:
                        errs.append("标准 %s 的 %s 类型不对" % (key, field))
                    elif not isinstance(val, typ):
                        errs.append("标准 %s 的 %s 类型不对" % (key, field))
                if isinstance(conf.get("font_body"), list) and not conf["font_body"]:
                    errs.append("标准 %s 的 font_body 不能是空列表" % key)
                if isinstance(conf.get("font_title"), list) and not conf["font_title"]:
                    errs.append("标准 %s 的 font_title 不能是空列表" % key)
                m = conf.get("margins_mm") or {}
                for side in ("top", "bottom", "left", "right"):
                    v = m.get(side)
                    if not _num(v) or not (0 <= float(v) <= 60):
                        errs.append("标准 %s 的 margins_mm.%s 应在 0–60 毫米之间" % (key, side))
                if _num(conf.get("line_value")) and float(conf["line_value"]) <= 0:
                    errs.append("标准 %s 的 line_value 必须大于 0" % key)
                if conf.get("line_mode") not in ("fixed", "multiple"):
                    errs.append("标准 %s 的 line_mode 只能是 fixed 或 multiple" % key)
                for field in ("size_body", "size_title"):
                    if _num(conf.get(field)) and not (6 <= float(conf[field]) <= 72):
                        errs.append("标准 %s 的 %s 应在 6–72 磅之间" % (key, field))

    chk = data.get("校验", data.get("check"))
    if chk is not None:
        if not isinstance(chk, dict):
            errs.append("「校验」应该是一个对象")
        else:
            for k, v in chk.items():
                if str(k).startswith("_"):
                    continue
                if k not in CHECK_FIELDS:
                    warns.append("「校验」里的 %s 不认识，已忽略（可用：%s）"
                                 % (k, "、".join(CHECK_FIELDS)))
                    continue
                typ, lo, hi = CHECK_FIELDS[k]
                if not _num(v):
                    errs.append("校验.%s 应该是数字" % k)
                    continue
                if not (lo <= float(v) <= hi):
                    errs.append("校验.%s 应在 %s–%s 之间" % (k, lo, hi))
                    continue
                out["校验"][k] = typ(v)

    idt = data.get("识别")
    if idt is not None:
        if not isinstance(idt, dict):
            errs.append("「识别」应该是一个对象")
        else:
            for k, v in idt.items():
                if str(k).startswith("_"):
                    continue
                if k not in IDENT_FIELDS:
                    warns.append("「识别」里的 %s 不认识，已忽略（可用：%s）"
                                 % (k, "、".join(IDENT_FIELDS)))
                    continue
                spec = IDENT_FIELDS[k]
                if spec is bool:
                    if not isinstance(v, bool):
                        errs.append("识别.%s 应该是 true 或 false" % k)
                        continue
                    out["识别"][k] = v
                    continue
                typ, lo, hi = spec
                if not _num(v):
                    errs.append("识别.%s 应该是数字" % k)
                    continue
                if not (lo <= float(v) <= hi):
                    errs.append("识别.%s 应在 %s–%s 之间" % (k, lo, hi))
                    continue
                out["识别"][k] = typ(v)
    return out, warns, errs


def apply(data):
    """把校验通过的数据写进引擎与校验器"""
    global CHECK
    E.PRESETS.clear()
    E.PRESETS.update(copy.deepcopy(data["标准"]))
    CHECK = dict(CHECK_DEFAULT)
    CHECK.update(data["校验"])
    CFG.IDENT.clear()
    CFG.IDENT.update(copy.deepcopy(data.get("识别") or {}))


def load(path=None, silent=True):
    """载入规则文件；没有文件就用出厂值。返回 (是否成功, 提示语)"""
    path = path or P.rules_file()
    _state.update({"loaded": True, "custom": False, "error": "", "warnings": []})
    if not os.path.exists(path):
        apply(defaults())
        return True, "使用出厂规则（尚未自定义）"
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = json.load(f)
        try:                                   # 旧模板先迁移（备份 + 补字段 + changelog）
            from wengao.infra import gw_migrate
            raw, _notes = gw_migrate.migrate(raw)
            _state["migrated"] = _notes
        except Exception:
            pass
    except Exception as ex:
        apply(defaults())
        _state["error"] = "规则文件读不了：%s" % ex
        return False, _state["error"]
    base = defaults()          # 出厂快照，不受已生效规则影响
    data, warns, errs = validate(raw)
    _state["warnings"] = warns
    if errs:
        apply(defaults())
        _state["error"] = "；".join(errs[:4])
        return False, _state["error"]
    apply(data)
    # 文件只是照抄了出厂值（第一次运行生成的模板）就不算自定义
    same = (data["标准"] == base["标准"] and data["校验"] == base["校验"]
            and data.get("识别") == base.get("识别"))
    _state["custom"] = not same
    if same:
        return True, "使用出厂规则（规则文件与出厂值一致）"
    msg = "已按自定义规则运行"
    if warns:
        msg += "（%d 条提醒）" % len(warns)
    return True, msg


def state():
    info = dict(_state)
    info["path"] = P.rules_file()
    info["exists"] = os.path.exists(P.rules_file())
    try:
        info["mtime"] = os.path.getmtime(P.rules_file()) if info["exists"] else 0
    except Exception:
        info["mtime"] = 0
    return info


def export(path, with_notes=True):
    """把当前生效规则写成可读的 JSON（默认带字段说明）"""
    data = effective()
    if with_notes:
        data = {"_说明": ["改完保存，在界面「规则文件…」里点「重新载入」即可生效，不必重启。",
                          "数值单位：页边距与纸张为毫米，字号与固定行距为磅。",
                          "「标准」下每个对象是一套排版标准；候选字体按顺序取本机装了的第一个。",
                          "不认识或写错的项会被跳过，并在「规则文件…」里列出原因。"],
                "_字段": FIELD_DOC}
        data["标准"] = effective()["标准"]
        data["校验"] = effective()["校验"]
        data["识别"] = effective()["识别"]
        data["_识别字段"] = IDENT_DOC
    d = os.path.dirname(os.path.abspath(path))
    if d and not os.path.isdir(d):
        os.makedirs(d, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    return path


def save_custom():
    """把当前规则写回用户配置文件（界面改参数后想固化时用）"""
    return export(P.rules_file(), with_notes=True)


def reset():
    """删掉自定义文件，回到出厂规则"""
    try:
        if os.path.exists(P.rules_file()):
            os.remove(P.rules_file())
    except Exception as ex:
        return False, "删不掉规则文件：%s" % ex
    apply(defaults())
    _state.update({"custom": False, "error": "", "warnings": []})
    return True, "已恢复出厂规则"


def ensure_file():
    """第一次运行时生成一份带注释的规则文件，方便用户照着改"""
    if not os.path.exists(P.rules_file()):
        try:
            export(P.rules_file(), with_notes=True)
            return True
        except Exception:
            return False
    return False
