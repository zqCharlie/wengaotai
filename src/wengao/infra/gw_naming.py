# -*- coding: utf-8 -*-
"""输出命名模板：`{原名}_排版.docx` 换成可配置的模板。

**为什么单独一个模块**：命名规则在三处要用——引擎写盘（`process_file`）、
作业模型预测落点（`gw_job.Job._dst_for`）、界面预览「排出来会叫什么」。
三处各写一遍正则，迟早对不上：用户在设置里写 `{文号}-{日期}.docx`，
引擎按模板排了、作业清单却按 `_排版` 记了一个不存在的 dst，
续跑核验就永远判「成品不在」，每跑一次都重排。

**模板语法**（只认六个占位符，不引第三方模板引擎）：
    {原名}   源文件名去扩展名
    {文号}   从源文件名里抠出来的「〔2026〕1号」这类串，抠不到就空
    {日期}   当天日期，默认 `20260101`（可配 `YYYY-MM-DD` 风格）
    {时间}   当前时分秒 `HHMMSS`
    {标准}   标准键，如 `gb9704`
    {序号}   同批里的第几份（从 1 起），用于强制不重名

**安全三条**（报告 O10 验证项③明确要求）：
1. **非法字符替换**：`\\ / : * ? " < > |` 与控制字符 → `_`。
   Windows 还有一批保留名（CON/PRN/AUX/NUL/COM1-LPT9），整名命中也要换个名。
2. **路径穿越拒绝**：模板里出现 `..`、以 `\\` 开头、含盘符（`C:`），
   一律**整条拒绝**并给出原因——悄悄改成 `_` 会让用户以为设置生效了。
   注意渲染后的文件名里也可能藏着穿过来的 `..`（来自源文件名），同样拦。
3. **长度收敛**：文件名（不含目录）超过 180 字节就截断主名、保留扩展名。
   NTFS 单段 255 字符，留余量给 `(2)` 后缀与 `.gwpart-xxxx-xxxx` 临时后缀。

**依赖**：只 import 标准库。infra 层，不许反向依赖业务模块。
"""

import datetime
import os
import re

# 默认模板。与 v4.1.9 之前的行为逐字一致：`原名_排版.docx`
DEFAULT = "{原名}_排版.docx"

# 报告 O10 验证项③：非法字符表。加 `\t\r\n` 是防「从记事本粘贴」带进控制字符
_BAD_CHARS = '\\/:*?"<>|'
_CTRL = re.compile(r"[\x00-\x1f\x7f]")

# Windows 设备名：即便带扩展名（`CON.docx`）系统也照样拒绝创建
_RESERVED = set(
    ["CON", "PRN", "AUX", "NUL"]
    + ["COM%d" % i for i in range(1, 10)]
    + ["LPT%d" % i for i in range(1, 10)])

MAX_NAME_BYTES = 180

# 文件名里的「文号」：中括号年份 + 序号 + 号，兼容〔〕[]［］三种括号
_DOC_NO = re.compile(r"[〔\[［]\s*(\d{4})\s*[〕\]］]\s*第?\s*(\d+)\s*号")


class NamingError(Exception):
    """模板不合法。`reason` 是给用户看的一句话，直接贴到输入框下面。"""

    def __init__(self, reason):
        Exception.__init__(self, reason)
        self.reason = reason


def fields(src, when=None, preset_key="", index=1):
    """算出模板可用的全部占位符。取不到的给空串，绝不抛。"""
    stem = os.path.splitext(os.path.basename(src or ""))[0]
    when = when or datetime.datetime.now()
    m = _DOC_NO.search(stem)
    return {
        "原名": stem,
        "文号": ("〔%s〕%s号" % (m.group(1), m.group(2))) if m else "",
        "日期": when.strftime("%Y%m%d"),
        "时间": when.strftime("%H%M%S"),
        "标准": preset_key or "",
        "序号": str(index),
    }


def check(template):
    """模板能不能用。返回 (ok, 原因)；ok=False 时原因可直接展示。"""
    t = (template or "").strip()
    if not t:
        return False, "命名模板不能为空"
    # 路径穿越只在**模板层面**拦：渲染后的值来自源文件名，另有一条检查
    if ".." in t:
        return False, "命名模板不能含 ..（会跑到别的目录）"
    if t.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", t):
        return False, "命名模板只能是文件名，不能写路径或盘符"
    # 只允许出现在「文件名」这一层：模板里带分隔符就是想要建子目录
    if "/" in t or "\\" in t:
        return False, "命名模板不能含路径分隔符"
    bad = sorted(set(c for c in t if c in _BAD_CHARS))
    if bad:
        return False, "命名模板含非法字符：%s" % " ".join(bad)
    if _CTRL.search(t):
        return False, "命名模板含不可见控制字符"
    # 模板至少得留一个扩展名 `.docx`，否则成品没后缀，Word 不认
    if not t.lower().endswith(".docx"):
        return False, "命名模板要以 .docx 结尾"
    return True, ""


def _clean(name):
    """把渲染结果收拾成合法文件名：非法字符换 `_`，去首尾点与空格。"""
    s = _CTRL.sub("", name or "")
    for ch in _BAD_CHARS:
        s = s.replace(ch, "_")
    # Windows 不允许文件名以点或空格结尾（`报告.` 存不住，会自动变 `报告`）
    s = s.strip().rstrip(".")
    return s.strip() or "未命名"


def guard(name):
    """渲染结果的最后一道：确认它**只是一个文件名**。

    模板本身已经过 `check()`，所以正常路径走不到这里报错。这条守的是另一件事：
    `{原名}` 的值来自用户给的源文件名。在 Windows 上 `os.path.basename` 已经把
    分隔符去掉了，但本模块是纯函数，别的系统（或将来改成接受完整相对路径的调用方）
    有可能把一个带 `..` 的名字递进来。到那时这里必须拦住，而不是拼出一条
    指向上级目录的输出路径。
    """
    n = str(name or "")
    if not n:
        raise NamingError("命名结果为空")
    if os.path.basename(n) != n:
        raise NamingError("命名结果会跑到别的目录：%s" % n)
    stem = os.path.splitext(n)[0]
    if stem in ("", ".", "..") or set(stem) == {"."}:
        raise NamingError("命名结果不是一个合法文件名：%s" % n)
    return n


def render(template, src, when=None, preset_key="", index=1):
    """按模板算出文件名（不含目录）。模板非法时抛 `NamingError`。

    返回**只可能是文件名**：调用方自己 `os.path.join(out_dir, name)`。
    """
    ok, why = check(template)
    if not ok:
        raise NamingError(why)
    out = template
    for k, v in fields(src, when, preset_key, index).items():
        out = out.replace("{%s}" % k, v)
    # 剩下没替换的 `{xxx}` 不是错误（可能是用户想留字面量），但也不该留在文件名里
    out = re.sub(r"\{[^{}]{0,20}\}", "", out)
    out = _clean(out)
    if not out.lower().endswith(".docx"):
        out += ".docx"
    stem, ext = os.path.splitext(guard(out))
    if stem.upper() in _RESERVED:
        stem += "_"
    # 字节长度（不是字符数）：中文一个字 3 字节，按 len() 算会误判
    raw = (stem + ext).encode("utf-8")
    if len(raw) > MAX_NAME_BYTES:
        keep = MAX_NAME_BYTES - len(ext.encode("utf-8"))
        stem = stem.encode("utf-8")[:keep].decode("utf-8", "ignore")
        stem = stem.rstrip(" .") or "未命名"
    return stem + ext


def preview(template, preset_key="gb9704"):
    """给设置页的实时预览：用一份虚构源稿渲染一次。

    故意带文号，好让用户一眼看出 `{文号}` 抠的是什么样子。
    """
    sample = "关于开展2026年度检查工作的通知〔2026〕12号.docx"
    try:
        return render(template, sample, preset_key=preset_key)
    except NamingError as exc:
        return "（%s）" % exc.reason


def template_of(cfg):
    """从排版配置里取模板串。没配过就是默认值（v4.1.9 的老行为）。"""
    return ((cfg or {}).get("naming") or {}).get("template") or DEFAULT


def out_name(src, cfg=None, when=None, index=1):
    """按配置里的模板算成品文件名（不含目录）。

    模板非法时**不抛**：退回默认的 `原名_排版.docx`。
    排版途中因为一个设置字符串不合法就整批停下，代价远大于收益；
    设置页与启动自检已经用 `check()` 把不合法的挡在门外了。
    """
    preset = str((cfg or {}).get("_preset_key") or "")
    try:
        return render(template_of(cfg), src, when=when, preset_key=preset, index=index)
    except NamingError:
        return render(DEFAULT, src, index=index)
