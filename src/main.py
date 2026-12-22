# -*- coding: utf-8 -*-
"""文稿台 · 公文排版  ——  桌面界面

设计取向：一张干净的文稿台。纸白底、墨色字、宋体标题。
红色只出现在三处：页眉那道细线、主操作按钮、红头预览里的红。
其余全部让位给内容。像素尺寸按系统 DPI 缩放，字体用磅值由 Tk 自动跟随。
"""

import datetime
import json
import os
import queue
import re
import sys
import shutil
import threading
import tempfile
import time
import tkinter as tk
from tkinter import filedialog, font as tkfont

import gw_config
import gw_engine as E
import gw_check as C
import gw_motion as MO
import gw_paths as P
import gw_preview as PV
import gw_rules as R
import gw_journal as J
import gw_diag as DG
import gw_ui as UI
import gw_wizard as WZ
import gw_stepper as STEP
import gw_manual as MAN
import gw_update as UPD
import gw_update_config as UCFG

# 被测试/截图/回归脚本以模块方式 import（__name__ != "__main__"）时默认关掉
# 「启动弹手册」与「后台自动检查更新」两个副作用；直接运行或打包后的 EXE 均为
# __main__，功能照常。需要测这两条启动路径的测试可显式改回 False。
DISABLE_MANUAL_AUTO = __name__ != "__main__"
DISABLE_UPDATE = __name__ != "__main__"

# DPI 感知要在任何窗口创建之前设置，否则高分屏下尺寸和字号都会算错
try:
    import ctypes as _ct
    _ct.windll.shcore.SetProcessDpiAwareness(1)
except Exception:
    pass

APP_TITLE = "文稿台 · 公文排版"
VERSION = "4.1.9"

import gw_tokens as T

# 文档里的红（红头、分隔线）属于公文内容，不随界面主题变
RED_DOC = T.DOC_RED

# 四套外观的色值全部来自 gw_tokens，界面代码里不再出现色值。
# 旧名（PAPER / PANEL / INK …）保留并映射到语义令牌，老代码不用改。
THEME_ORDER = T.ORDER
_MAP = {
    "PAPER": "bg", "PANEL": "surface", "INK": "text", "MUTED": "text_muted",
    "FAINT": "text_faint", "LINE": "border", "HAIR": "hair",
    "SEAL": "accent", "SEAL_HOVER": "accent_hover", "DOCK": "surface2",
    "OK_GREEN": "success", "WARN": "warning",
    "CHIP_BG": "text", "CHIP_FG": "surface", "ON_ACCENT": "on_accent",
    "SOFT_OK": "success_soft", "SOFT_WARN": "warning_soft", "SOFT_ERR": "danger_soft",
    "DANGER": "danger",
    "TOOL_BG": "tooltip_bg", "TOOL_FG": "tooltip_fg", "SEL_BG": "selection",
    "STRONG": "border_strong", "SHADOW1": "shadow1", "SHADOW2": "shadow2",
    "SEG_ON": "seg_on", "FIELD": "field",
    "FOCUS": "focus", "PRESS": "accent_press", "SCRIM": "scrim",
    "SHADOW3": "shadow3", "SEL_BAR": "sel_bar",
}
THEME_KEYS = tuple(_MAP.keys())

# 界面尺度（与主题无关，来自令牌；设计像素，用时经 px() 换算）
H_SM, H_MD, H_LG = T.CONTROL["sm"], T.CONTROL["md"], T.CONTROL["lg"]

# 按钮：三尺寸（s/m/l）对到令牌里的高度档（30/40/46），两个方向都能查
BTN_SIZE_BUCKET = {"xs": "xs", "s": "sm", "m": "md", "l": "lg"}
BUCKET_SIZE = {"xs": "s", "md": "m", "lg": "l"}
BTN_LEVELS = ("primary", "secondary", "text", "danger")

# 文档区固定色：纸恒白、墨恒黑
DOC_PAPER = T.PAPER_FIXED
DOC_INK = T.DOC_INK
DOC_META = T.DOC_META
DOC_BAR_TITLE = T.DOC_BAR_TITLE
DOC_BAR_BODY = T.DOC_BAR_BODY
DOC_DASH = T.DOC_DASH


def system_prefers_dark():
    """读系统「应用模式」深浅，读不到就当浅色"""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
            return int(winreg.QueryValueEx(k, "AppsUseLightTheme")[0]) == 0
    except Exception:
        return False


def resolve_theme(key):
    if key == "auto":
        return "auto" if system_prefers_dark() else "gbold"
    return key if key in T.THEMES else "gbold"


HC_ON = False            # 高对比适配开关（系统开着就自动开）
CURRENT_THEME = "gbold"  # 最近一次应用的主题键，高对比来回切时要知道底色是谁


def apply_theme(key):
    """把某套主题的颜色写回模块级变量；调用后重建界面即生效"""
    global CURRENT_THEME
    CURRENT_THEME = key
    pal = T.theme(key, system_prefers_dark())
    if HC_ON:
        pal = T.contrast(pal)
    g = globals()
    for name, tok in _MAP.items():
        g[name] = pal[tok]


def apply_contrast(on):
    """高对比开关：只换色表，不改尺寸（降级不得改变布局）"""
    global HC_ON
    HC_ON = bool(on)
    apply_theme(CURRENT_THEME)
    return HC_ON


def theme_name(key):
    for k, label in THEME_ORDER:
        if k == key:
            return label
    return THEME_ORDER[0][1]
apply_theme("gbold")

SIZE_CHOICES = [("初号", 42), ("小初", 36), ("一号", 26), ("小一", 24),
                ("二号", 22), ("小二", 18), ("三号", 16), ("小三", 15),
                ("四号", 14), ("小四", 12), ("五号", 10.5), ("小五", 9),
                ("六号", 7.5), ("小六", 6.5)]
POS_CHOICES = [("奇偶页外侧", "odd_even"), ("居中", "center"), ("靠右", "right")]
ORG_SIZE_CHOICES = [("自动适配宽度", 0), ("初号 42", 42), ("小初 36", 36), ("一号 26", 26), ("二号 22", 22)]
# 文字样式对象：正文 + 公文标题 + 各级标题合并成一个下拉选「设置哪个」，
# 下面的字体/字号/加粗/斜体都跟着当前选中对象走（版式页 v4.0.4）。
STYLE_ROLES = (
    ("body", "正文"),
    ("title", "公文标题"),
    ("h1", "一级标题"),
    ("h2", "二级标题"),
    ("h3", "三级标题"),
    ("h4", "四级标题"),
)
# 角色 → 规则字段名。font_* 是候选链，界面只取/写第一项。
ROLE_CFG = {
    "body":  ("font_body",  "size_body",  "body_bold",  "body_italic"),
    "title": ("font_title", "size_title", "title_bold", "title_italic"),
    "h1":    ("font_h1",    "size_h1",    "h1_bold",    "h1_italic"),
    "h2":    ("font_h2",    "size_h2",    "h2_bold",    "h2_italic"),
    "h3":    ("font_h3",    "size_h3",    "h3_bold",    "h3_italic"),
    "h4":    ("font_body",  "size_h4",    "h4_bold",    "h4_italic"),
}
ROLE_LABEL = dict(STYLE_ROLES)
PRESET_LABELS = (("gb9704", "党政公文"), ("enterprise", "企业公文"), ("general", "通用文件"))

# 设置/配置落在数据根 config/（gw_paths 统一解析，可在设置页改目录并迁移）。
def _settings_dir():
    return P.config_dir()


def _settings_file():
    return P.settings_file()
RECENT_MAX = 10         # 空列表页「最近」最多记这么多条（文件与目录混排）


def elide(text, font, width):
    if font.measure(text) <= width:
        return text
    out = text
    while out and font.measure(out + "…") > width:
        out = out[:-1]
    return out + "…"


def elide_mid(text, font, width, tail_keep=9):
    """两头都留：中间省略号。文件名最能认人的是开头（日期）和结尾（.docx）"""
    if font.measure(text) <= width:
        return text
    tail = text[-tail_keep:] if len(text) > tail_keep + 2 else ""
    head = text[:len(text) - len(tail)] if tail else text
    while head and font.measure(head + "…" + tail) > width:
        head = head[:-1]
    if head:
        return head + "…" + tail
    return elide(text, font, width)


def _wrap(text, font, width):
    """贪心折行，不管行数"""
    lines, cur = [], ""
    for ch in text:
        if font.measure(cur + ch) <= width:
            cur += ch
        else:
            lines.append(cur)
            cur = ch
    if cur:
        lines.append(cur)
    return lines


def elide_lines(text, font, width, max_lines=2):
    """按像素宽度折行；超过行数就在末行从左省略（保住 .docx 和文件名的尾巴）

    行数够用时还会往回收一点宽度，免得末行只剩「docx」这种孤字。
    """
    if not text:
        return ""
    if font.measure(text) <= width:
        return text
    lines = _wrap(text, font, width)
    if len(lines) <= max_lines:
        if len(lines) > 1 and font.measure(lines[-1]) < width * 0.45:
            for k in (0.88, 0.78, 0.68, 0.58):
                alt = _wrap(text, font, width * k)
                if len(alt) <= max_lines:
                    lines = alt
                    break
        return "\n".join(lines)
    # 放不下：前面的行照贪心排，最后一行改成从左省略
    head, start = _wrap(text, font, width)[:max_lines - 1], 0
    for ln in head:
        start += len(ln)
    tail = ""
    for c in reversed(text[start:]):
        if font.measure("…" + c + tail) <= width:
            tail = c + tail
        else:
            break
    return "\n".join(head + ["…" + tail])


LOG_WORDS = (
    ("attach_cont", "附件续行"), ("title_cont", "标题续行"), ("attach", "附件说明"),
    ("zhusong", "主送机关"), ("title", "标题"), ("body", "正文"), ("date", "成文日期"),
    ("sign", "署名"), ("figure", "图片"), ("table", "表格"), ("blank", "空行"),
    ("h1", "一级标题"), ("h2", "二级标题"), ("h3", "三级标题"), ("h4", "四级标题"),
)


def nice_log(text):
    """把引擎里的内部类别名换成用户看得懂的中文"""
    out = text
    for key, cn in sorted(LOG_WORDS, key=lambda kv: -len(kv[0])):
        out = re.sub(r"\b%s\b" % re.escape(key), cn, out)
    return out


def unique_path(path):
    if not os.path.exists(path):
        return path
    base, ext = os.path.splitext(path)
    i = 2
    while os.path.exists("%s(%d)%s" % (base, i, ext)):
        i += 1
    return "%s(%d)%s" % (base, i, ext)


def new_header(name="新红头"):
    return {
        "id": "h%d" % (int(datetime.datetime.now().timestamp() * 1000) % 100000000),
        "name": name,
        "org": "",
        "font": "",
        "org_size": 0,
        "zh": "",
        "year": str(datetime.date.today().year),
        "num": "1",
        "qfr": "",
        "fenhao": "",
        "miji": "",
        "jinji": "",
        "star": False,
        "pad_top_mm": 35,
    }


def seed_headers():
    a = new_header("示例 · 市政府文件")
    a.update({"id": "h1", "org": "示例市人民政府文件", "zh": "示府", "num": "1", "pad_top_mm": 35})
    b = new_header("示例 · 集团公司文件")
    b.update({"id": "h2", "org": "示例集团有限公司文件", "zh": "示例集团", "num": "8",
              "star": False, "pad_top_mm": 35})
    return [a, b]


def header_wenhao(hd):
    zh = (hd.get("zh") or "").strip()
    year = (hd.get("year") or "").strip()
    num = (hd.get("num") or "").strip()
    if num:
        return ("%s〔%s〕%s号" % (zh, year, num)) if zh else "〔%s〕%s号" % (year, num)
    return zh


# ---------------------------------------------------------------- 红头模板库
# 常见机关版头：选中后复制成「我的红头」，再改成一个字都不用重打
HEADER_LIB = [
    ("市委文件", "中共示例市委员会文件", "示委", 35),
    ("市政府文件", "示例市人民政府文件", "示府", 35),
    ("市政府办公厅", "示例市人民政府办公厅文件", "示府办", 35),
    ("区政府文件", "示例市示例区人民政府文件", "示区府", 35),
    ("县政府文件", "示例县人民政府文件", "示县府", 35),
    ("局机关文件", "示例市示例局文件", "示局", 35),
    ("管委会文件", "示例新区管理委员会文件", "示新管", 35),
    ("集团公司文件", "示例集团有限公司文件", "示例集团", 35),
    ("股份公司文件", "示例股份有限公司文件", "示例股份", 35),
    ("高校文件", "示例大学文件", "示大", 35),
    ("医院文件", "示例市示例医院文件", "示医", 35),
    ("上行文（带星）", "示例市示例局文件", "示局", 80),
]


def header_from_template(tpl, seq):
    name, org, zh, pad = tpl
    h = new_header(name)
    h.update({"org": org, "zh": zh, "pad_top_mm": pad, "num": str(seq)})
    if pad >= 60:
        h.update({"star": True, "qfr": "张三", "miji": "秘密★1年", "jinji": "特急"})
    return h


# ---------------------------------------------------------------- 字体检查与安装
def font_report(preset_key):
    """逐项报告：这个标准要什么字体、本机会用哪个、是不是正牌

    判据在写入层（gw_docx.font_plan），界面只负责显示，避免两处各算一遍。
    state: ok=装了；near=用的近似字（字号字宽略差）；miss=落到最后的兜底字体
    """
    return E.font_plan(E.PRESETS[preset_key])


FONT_EXTS = (".ttf", ".ttc", ".otf")


def _ttf_family(path):
    """从字体文件里读出家族名（name 表 nameID=1/16），读不到就用文件名"""
    try:
        with open(path, "rb") as f:
            data = f.read()
        import struct
        if data[:4] == b"ttcf":
            off = struct.unpack(">I", data[12:16])[0]
        else:
            off = 0
        num_tables = struct.unpack(">H", data[off + 4:off + 6])[0]
        name_off = None
        for i in range(num_tables):
            base = off + 12 + i * 16
            tag = data[base:base + 4]
            if tag == b"name":
                name_off = struct.unpack(">I", data[base + 8:base + 12])[0]
                break
        if name_off is None:
            raise ValueError("no name table")
        count = struct.unpack(">H", data[name_off + 2:name_off + 4])[0]
        strings = name_off + struct.unpack(">H", data[name_off + 4:name_off + 6])[0]
        # 优先级：简体中文家族名 > 中文 > 英文（Windows 字体列表显示的是这个名字）
        cands = []
        for i in range(count):
            rec = name_off + 6 + i * 12
            pid, eid, lid, nid, length, offset = struct.unpack(">HHHHHH", data[rec:rec + 12])
            if nid != 1:
                continue
            raw = data[strings + offset:strings + offset + length]
            try:
                text = raw.decode("utf-16-be") if pid == 3 else raw.decode("latin-1")
            except Exception:
                continue
            text = text.strip()
            if not text:
                continue
            if pid == 3 and lid == 0x0804:
                cands.insert(0, text)
            elif pid == 3 and re.search(r"[\u4e00-\u9fff]", text):
                cands.append(text)
            else:
                cands.append(text)
        return (cands[0] if cands else os.path.splitext(os.path.basename(path))[0])
    except Exception:
        return os.path.splitext(os.path.basename(path))[0]


def user_font_dir():
    d = os.path.join(P.cache_dir(),
                     "Microsoft", "Windows", "Fonts")
    os.makedirs(d, exist_ok=True)
    return d


def install_font_files(paths):
    """把字体装到当前用户（不需要管理员）：拷到用户字体目录 + 写 HKCU + 通知系统"""
    import winreg
    import ctypes
    from ctypes import windll
    ok, fail = [], []
    dest_dir = user_font_dir()
    key = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts"
    for src in paths:
        try:
            ext = os.path.splitext(src)[1].lower()
            if ext not in FONT_EXTS:
                fail.append((os.path.basename(src), "不是字体文件"))
                continue
            family = _ttf_family(src)
            dest = os.path.join(dest_dir, os.path.basename(src))
            if os.path.abspath(src) != os.path.abspath(dest):
                if os.path.exists(dest):
                    base, e = os.path.splitext(dest)
                    i = 2
                    while os.path.exists("%s_%d%s" % (base, i, e)):
                        i += 1
                    dest = "%s_%d%s" % (base, i, e)
                import shutil
                shutil.copyfile(src, dest)
            windll.gdi32.AddFontResourceW(dest)
            label = "%s (TrueType)" % family if ext != ".otf" else "%s (OpenType)" % family
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key, 0, winreg.KEY_SET_VALUE) as k:
                winreg.SetValueEx(k, label, 0, winreg.REG_SZ, dest)
            ok.append((family, dest))
        except Exception as exc:
            fail.append((os.path.basename(src), str(exc)))
    try:
        # 广播字体变更：用带超时的版本，避免某个程序不响应把界面卡死
        res = ctypes.c_ulong(0)
        windll.user32.SendMessageTimeoutW(0xFFFF, 0x001D, 0, 0, 0x0002, 1200,
                                          ctypes.byref(res))
    except Exception:
        pass
    return ok, fail


# ---------------------------------------------------------------- 在线装字体（v2.29）
FONT_SOURCE_NAME = "字体源.json"

# ---------------------------------------------------------------- 用户手册（迭代8/9）
# 手册是一份单文件网页（截图内嵌），随 EXE 打包；迭代9 起在软件内部直接阅读
# （gw_manual 把 HTML 渲染成 Tk 图文窗），不再依赖浏览器或任何在线链接。
MANUAL_NAME = "index.html"


def manual_file():
    """找手册网页：解包目录 / 源码根 / EXE 旁 / 工作目录，先找到先用。"""
    here = os.path.dirname(os.path.abspath(__file__))
    root = os.path.dirname(here)
    cands = []
    meipass = getattr(sys, "_MEIPASS", "")
    if meipass:
        cands.append(os.path.join(meipass, "手册", MANUAL_NAME))
    cands.append(os.path.join(root, "手册", MANUAL_NAME))
    if getattr(sys, "frozen", False):
        cands.append(os.path.join(os.path.dirname(sys.executable), "手册", MANUAL_NAME))
    cands.append(os.path.join(os.getcwd(), "手册", MANUAL_NAME))
    for p in cands:
        if os.path.isfile(p):
            return p
    return ""


def font_source_file():
    """找 `字体源.json`：与出厂规则同目录即为准（解包目录 / 项目 规则 / 程序旁都走这条路）。"""
    try:
        folder = os.path.dirname(gw_config.find_file()[0])
    except Exception:
        folder = ""
    if folder:
        p = os.path.join(folder, FONT_SOURCE_NAME)
        if os.path.isfile(p):
            return p
    return ""


def font_sources():
    """读字体源清单 → {家族名: {"file": 存盘名, "sources": [(站点名, url), …]}}

    清单外置成 json 而不是写死在代码里，是因为下载地址会失效：哪个镜像快、
    哪个镜像被墙，各家网络都不一样，用户或管理员改一行 json 就能换，
    不必等一个改代码的版本。
    """
    path = font_source_file()
    if not path:
        return {}, ""
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = json.load(f)
    except Exception:
        return {}, path
    out = {}
    for item in (raw.get("字体") or []):
        fam = (item.get("family") or "").strip()
        srcs = [(s.get("name") or "下载", (s.get("url") or "").strip())
                for s in (item.get("sources") or []) if (s.get("url") or "").strip()]
        if fam and srcs:
            out[fam] = {"file": item.get("file") or (fam + ".ttf"), "sources": srcs}
    return out, path


def _looks_like_font(path):
    """看头 4 字节认字体：TrueType / OpenType / 字体集合三种都认"""
    try:
        with open(path, "rb") as f:
            head = f.read(4)
        return head in (b"\x00\x01\x00\x00", b"true", b"ttcf", b"OTTO")
    except Exception:
        return False


def _fetch_winhttp(url, dest, timeout=45):
    """WinHTTP 下载（系统网络栈，走系统代理；实测比 urllib 稳得多）。

    urllib 在有的机器上跟 jsDelivr 的 TLS 握手会直接卡死，而同一时刻同一台机器的
    WinHTTP 8 秒能下完 6.7MB。WinHTTP 还能设四段超时，不会无限期挂着。
    """
    try:
        import win32com.client
    except Exception:
        return False, "没有 pywin32，换下一条路"
    try:
        http = win32com.client.Dispatch("WinHTTP.WinHTTPRequest.5.1")
        http.Open("GET", url, False)
        http.SetTimeouts(8000, 8000, timeout * 1000, timeout * 1000)
        http.Send()
        if http.Status != 200:
            return False, "HTTP %s" % http.Status
        body = http.ResponseBody
        try:
            data = bytes(bytearray(body))
        except Exception:
            data = bytes(body)
        with open(dest, "wb") as f:
            f.write(data)
        return True, ""
    except Exception as exc:
        return False, str(exc)


def _fetch_urllib(url, dest, timeout=15):
    """备选：标准库直连（不依赖 pywin32，某些代理环境下反而通）"""
    import urllib.request
    try:
        req = urllib.request.Request(url, headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
        with urllib.request.urlopen(req, timeout=timeout) as r, open(dest, "wb") as f:
            while True:
                chunk = r.read(64 * 1024)
                if not chunk:
                    break
                f.write(chunk)
        return True, ""
    except Exception as exc:
        return False, str(exc)


def _accept_font(path, family):
    """下载到的文件能不能当这款字体用：头 4 字节是字体、家族名对得上。

    单独拿出来是为了能单测：镜像挂掉时常回一个 HTML 错误页，或者「看着像字体、
    其实是另一款」，两种都得挡住，不能装进系统再让排版悄悄变字形。
    返回 (能不能用, 原因)。
    """
    try:
        size = os.path.getsize(path)
    except Exception:
        return False, "文件没了"
    if size < 100 * 1024:
        return False, "只有 %d 字节，不像字体" % size
    if not _looks_like_font(path):
        return False, "下到的不是字体文件"
    got = _ttf_family(path)
    if got.replace(" ", "") != family.replace(" ", ""):
        return False, "下到的是「%s」" % got
    return True, ""


def download_font(family, entry, temp_dir=None, log=None, timeout=45):
    """按清单里的地址逐个试，直到拿到一个「确实是这款字体」的文件。

    每个地址按 WinHTTP → urllib 的顺序试，拿到文件后一律过 `_accept_font`。
    每次尝试写到独立文件名，避免上一次超时的连接把文件占住（Windows 上会锁）。
    返回 (本地路径, 站点名, 失败原因列表)。
    """
    temp_dir = temp_dir or os.path.join(P.temp_dir(), "gwfont_dl")
    os.makedirs(temp_dir, exist_ok=True)
    errors = []
    for name, url in entry["sources"]:
        for how, fetch in (("WinHTTP", _fetch_winhttp), ("urllib", _fetch_urllib)):
            dest = os.path.join(temp_dir, "%s-%s-%d.ttf" % (
                os.path.splitext(entry["file"])[0], how, len(errors)))
            try:
                okhttp, why = fetch(url, dest)
                if not okhttp:
                    errors.append("%s/%s：%s" % (name, how, why))
                    continue
                good, why = _accept_font(dest, family)
                if not good:
                    errors.append("%s/%s：%s" % (name, how, why))
                    continue
                if log:
                    log("已下载 %s（%s，%.1f MB）" % (
                        family, name, os.path.getsize(dest) / 1048576.0))
                return dest, name, errors
            except Exception as exc:
                errors.append("%s/%s：%s" % (name, how, exc))
                continue
    return "", "", errors


def scan_font_folder(folder):
    out = []
    for name in sorted(os.listdir(folder)):
        if name.lower().endswith(FONT_EXTS):
            out.append(os.path.join(folder, name))
    return out


def open_system_fonts():
    try:
        os.startfile("ms-settings:fonts")
    except Exception:
        try:
            os.startfile(os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"))
        except Exception:
            pass


# ---------------------------------------------------------------- Word / WPS
def _exe_from_registry(names):
    # 非 Windows（或注册表被策略挡住）不该把整个设置窗拖崩，查不到就是查不到
    try:
        import winreg
    except ImportError:
        return ""
    for name in names:
        for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            for sub in (r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\%s" % name,):
                try:
                    with winreg.OpenKey(root, sub) as k:
                        val = winreg.QueryValue(k, None)
                        if val and os.path.exists(val):
                            return val
                except OSError:
                    continue
    return ""


def find_editors():
    """返回 {'word': 路径或'', 'wps': 路径或''}"""
    try:
        word = _exe_from_registry(["WINWORD.EXE", "winword.exe"])
        wps = _exe_from_registry(["wps.exe", "WPS.exe", "et.exe"])
    except Exception:
        return {"word": "", "wps": ""}
    if not wps:
        for cand in (os.path.join(os.environ.get("LOCALAPPDATA", ""), r"Kingsoft\WPS Office"),
                     r"C:\Program Files\WPS Office", r"C:\Program Files (x86)\WPS Office"):
            if not cand or not os.path.isdir(cand):
                continue
            for root, dirs, files in os.walk(cand):
                for f in files:
                    if f.lower() == "wps.exe":
                        wps = os.path.join(root, f)
                        break
                if wps:
                    break
            if wps:
                break
    return {"word": word or "", "wps": wps or ""}


def open_with(path, editor, editors):
    try:
        exe = editors.get(editor) or ""
        if editor in ("word", "wps") and exe and os.path.exists(exe):
            import subprocess
            subprocess.Popen([exe, path])
        else:
            os.startfile(path)
    except Exception:
        try:
            os.startfile(path)
        except Exception:
            pass



def draw_header(cv, w, h, hd, s=1.0, body_hint=True):
    """把版头画在 Canvas 上（面板缩略预览与编辑窗大预览复用同一套画法）"""
    cv.delete("all")
    cv.configure(bg=DOC_PAPER)
    pad = int(15 * s)
    inner = w - 2 * pad
    meta = [str(hd.get(k) or "").strip() for k in ("fenhao", "miji", "jinji")]
    meta = [m for m in meta if m]
    y = pad
    f_meta = tkfont.Font(family="黑体", size=-max(7, int(7.5 * s)))
    for m in meta:
        cv.create_text(pad, y, text=m, font=f_meta, fill=DOC_META, anchor="nw")
        y += max(9, int(11 * s))

    org = str(hd.get("org") or "").strip() or "（未填写发文机关标志）"
    fam = (hd.get("font") or "").strip() or "宋体"
    fams = set(tkfont.families())
    if fam not in fams:
        fam = "宋体" if "宋体" in fams else "Microsoft YaHei"
    size_px = max(9, int(21 * s))
    while size_px > 8:
        f = tkfont.Font(family=fam, size=-size_px, weight="bold")
        if f.measure(org) <= inner:
            break
        size_px -= 1
    f_org = tkfont.Font(family=fam, size=-size_px, weight="bold")
    y += max(4, int(5 * s))
    cv.create_text(w // 2, y, text=org, font=f_org, fill=RED_DOC, anchor="n")
    y += size_px + max(8, int(12 * s))

    wen = header_wenhao(hd)
    qfr = str(hd.get("qfr") or "").strip()
    f_small = tkfont.Font(family="仿宋" if "仿宋" in fams else fam, size=-max(8, int(8.5 * s)))
    if wen:
        if qfr:
            cv.create_text(pad + max(6, int(9 * s)), y, text=wen, font=f_small,
                           fill=DOC_INK, anchor="nw")
            cv.create_text(w - pad - max(6, int(9 * s)), y, text="签发人：" + qfr,
                           font=f_small, fill=DOC_INK, anchor="ne")
        else:
            cv.create_text(w // 2, y, text=wen, font=f_small, fill=DOC_INK, anchor="n")
        y += max(11, int(14 * s))

    y += max(4, int(5 * s))
    lw = max(1, int(round(1.4 * s)))
    if hd.get("star"):
        gap = max(7, int(9 * s))
        cv.create_line(pad, y, w // 2 - gap, y, fill=RED_DOC, width=lw)
        cv.create_line(w // 2 + gap, y, w - pad, y, fill=RED_DOC, width=lw)
        f_star = tkfont.Font(family="宋体" if "宋体" in fams else fam, size=-max(8, int(9 * s)))
        cv.create_text(w // 2, y, text="★", font=f_star, fill=RED_DOC, anchor="center")
    else:
        cv.create_line(pad, y, w - pad, y, fill=RED_DOC, width=lw)

    if body_hint:
        # 分隔线下面留一点想象空间：一条标题条 + 三条正文条，只是占位，不代表实际内容
        y += max(7, int(9 * s))
        bw = inner * 0.60
        bh = max(3, int(6 * s))
        cv.create_rectangle((w - bw) / 2, y, (w + bw) / 2, y + bh, fill=DOC_BAR_TITLE, outline="")
        y += bh + max(6, int(9 * s))
        for frac in (0.97, 0.86, 0.52):
            cv.create_rectangle(pad, y, pad + inner * frac, y + max(2, int(3 * s)),
                                fill=DOC_BAR_BODY, outline="")
            y += max(5, int(9 * s))
    return y


class PreviewPane(tk.Frame):
    """中间栏：A4 预览。渲染丢到后台线程，界面只在主线程画结果。

    三态：idle（没选文件）/ busy（正在导 PDF 或渲染）/ error（说清为什么画不出来）。
    """

    def __init__(self, master, app):
        tk.Frame.__init__(self, master, bg=PAPER)
        self.app = app
        px = app.px
        sp = app.sp
        self.col_path = ""
        self.page = 1
        self.total = 0
        self.state = "idle"
        self.kind = "原稿"
        self.token = 0
        self.results = queue.Queue()
        self._img = None
        self._shot = None
        self._resize_job = None
        self._poll_job = None
        self._solo = None
        self.zoom = 1.0            # 1.0 = 整页装进可视区；>1 放大（超出部分裁掉）
        self.zoom_steps = (0.6, 0.75, 0.9, 1.0, 1.15, 1.35, 1.6, 2.0)
        self._check_open = None
        self._solo_pct = None
        self._pan = [0, 0]        # 放大后拖动的偏移；整页时恒为 0
        self._drag = None

        self.head = head = tk.Frame(self, bg=PAPER)
        head.pack(fill="x", pady=(0, px(7)))
        # 第一行：标题 + 类型徽标 + 全屏 + 页码。页码先 pack（side=right），
        # 长文件名再怎么长也挤不掉它——原来名字先吃满宽度，页码会被挤出可视区
        pager = tk.Frame(head, bg=PAPER)
        self.pager = pager
        self.next_btn = tk.Label(pager, text="›", font=app.f_ui, fg=MUTED, bg=PAPER,
                                 cursor="hand2", padx=px(6))
        self.next_btn.pack(side="right")
        self.page_lbl = tk.Label(pager, text="", font=app.f_ui_xs, fg=MUTED, bg=PAPER)
        self.page_lbl.pack(side="right", padx=px(2))
        self.prev_btn = tk.Label(pager, text="‹", font=app.f_ui, fg=MUTED, bg=PAPER,
                                 cursor="hand2", padx=px(6))
        self.prev_btn.pack(side="right")
        self.prev_btn.bind("<Button-1>", lambda e: self.flip(-1))
        self.next_btn.bind("<Button-1>", lambda e: self.flip(1))
        for b in (self.prev_btn, self.next_btn):
            b.bind("<Enter>", lambda e, w=b: w.configure(fg=INK))
            b.bind("<Leave>", lambda e, w=b: w.configure(fg=MUTED))

        # 全屏按钮先占最右，页码再往左排，两者位置固定不随内容跳动。
        # 迭代6：文案从「整页看」改「全屏」——按下去就是真全屏（F11），名实一致。
        self.fs_btn = tk.Label(head, text="全屏", font=app.f_ui_xs, fg=FAINT, bg=PAPER,
                               cursor="hand2", padx=px(4), width=4, anchor="e")
        self.fs_btn.pack(side="right")
        self.fs_btn.bind("<Button-1>", lambda e: app.toggle_fullscreen())
        self.fs_btn.bind("<Enter>", lambda e: self.fs_btn.configure(fg=INK))
        self.fs_btn.bind("<Leave>", lambda e: self.fs_btn.configure(fg=FAINT))
        Tooltip(self.fs_btn, "全屏预览：纸面铺满整屏，可放大（F11 进出）", app)

        # 缩放：− 100% + —— 只改纸面大小，不动窗口，也不改排版结果
        zbox = tk.Frame(head, bg=PAPER)
        zbox.pack(side="right", padx=(0, px(10)))
        self.z_minus = tk.Label(zbox, text="−", font=app.f_ui, fg=MUTED, bg=PAPER,
                                cursor="hand2", padx=px(4))
        self.z_minus.pack(side="left")
        self.z_pct = tk.Label(zbox, text="100%", font=app.f_ui_xs, fg=MUTED, bg=PAPER,
                              width=5, anchor="center", cursor="hand2")
        self.z_pct.pack(side="left")
        self.z_plus = tk.Label(zbox, text="+", font=app.f_ui, fg=MUTED, bg=PAPER,
                               cursor="hand2", padx=px(4))
        self.z_plus.pack(side="left")
        self.z_minus.bind("<Button-1>", lambda e: self.zoom_step(-1))
        self.z_plus.bind("<Button-1>", lambda e: self.zoom_step(1))
        self.z_pct.bind("<Button-1>", lambda e: self.set_zoom(1.0))
        Tooltip(self.z_pct, "点一下回到整页（也可 Ctrl+滚轮）", app)
        self.z_minus.bind("<Enter>", lambda e: self.z_minus.configure(fg=INK))
        self.z_minus.bind("<Leave>", lambda e: self.z_minus.configure(fg=MUTED))
        self.z_plus.bind("<Enter>", lambda e: self.z_plus.configure(fg=INK))
        self.z_plus.bind("<Leave>", lambda e: self.z_plus.configure(fg=MUTED))

        tk.Label(head, text="预览", font=app.f_ui_b, fg=INK, bg=PAPER).pack(side="left")

        # 第二行：左边「原稿/排版结果 · 文件名」，右边一枚「校验 N 项 →」入口。
        # 校验结论不再常驻成一块面板，点这枚入口走二级窗（格式校验清单）。
        row2 = tk.Frame(self, bg=PAPER)
        row2.pack(fill="x", pady=(px(2), 0))
        self.check_link = tk.Label(row2, text="", font=app.f_ui_xs, fg=MUTED, bg=PAPER,
                                   cursor="hand2", anchor="e")
        self.check_link.pack(side="right")
        self.check_link.bind("<Button-1>", lambda e: self._open_check())
        self.check_link.bind("<Enter>", lambda e: self.check_link.configure(fg=INK))
        self.check_link.bind("<Leave>", lambda e: self.check_link.configure(fg=MUTED))
        Tooltip(self.check_link, "打开格式校验清单", app)

        # 第二行左段：整行给「原稿/排版结果 · 文件名」，超长按实际宽度省略，悬停看全名
        self.row2 = row2
        self.name_lbl = tk.Label(row2, text="", font=app.f_ui_xs, fg=MUTED, bg=PAPER,
                                 anchor="w", justify="left")
        self.name_lbl.pack(side="left", fill="x", expand=True)
        self._name_full = ""
        self._name_shown = ""
        self.name_tip = Tooltip(self.name_lbl, "", app)
        self.name_lbl.bind("<Configure>", self._on_name_resize)

        shell = tk.Frame(self, bg=LINE)
        shell.pack(fill="both", expand=True)
        self.shell = shell
        self.canvas = tk.Canvas(shell, bg=DOCK, highlightthickness=0, bd=0)
        self.canvas.pack(fill="both", expand=True, padx=1, pady=1)
        self.canvas.bind("<Configure>", self._on_resize)
        self.canvas.bind("<Double-Button-1>", lambda e: app.open_current())
        # 放大后纸面超出可视区：按住拖动平视（Tk 没有滚动容器，直接挪图）
        self.canvas.bind("<ButtonPress-1>", self._pan_start)
        self.canvas.bind("<B1-Motion>", self._pan_move)
        self.canvas.bind("<ButtonRelease-1>", self._pan_end)
        for seq in ("<MouseWheel>",):
            self.canvas.bind(seq, self._on_wheel)
        self.bind("<Destroy>", self._on_destroy)

        foot = tk.Frame(self, bg=PAPER)
        foot.pack(fill="x", pady=(px(7), 0))
        self.foot = foot
        self.note = tk.Label(foot, text="", font=app.f_ui_xs, fg=FAINT, bg=PAPER,
                             anchor="w", justify="left")
        self.note.pack(side="left", fill="x", expand=True)
        # 页脚不再挂红色「打开」：同一动作在左栏「打开输出文件夹」，这里留着像标签不像按钮
        self.open_lbl = tk.Label(foot, text="", font=app.f_ui_xs, fg=SEAL, bg=PAPER)

        self.idle("尚未排版", "拖入 Word 或按 F5")

    # ---------------------------------------------------------------- 对外
    def _set_name(self, label, kind=None):
        kind = self.kind if kind is None else kind
        self._name_full = ("%s · %s" % (kind, label)) if label else ""
        self.name_tip.text = label or ""
        self._on_name_resize()

    def _on_name_resize(self, _e=None):
        """文件名按标签实际宽度省略；宽度变了重算一次（不动控件尺寸，只换文字）"""
        try:
            w = self.name_lbl.winfo_width() - self.app.px(2)
        except Exception:
            return
        if w < 40:
            return
        txt = elide_mid(self._name_full, self.app.tk_ui_xs, w) if self._name_full else ""
        if txt != self._name_shown:
            self._name_shown = txt
            self.name_lbl.configure(text=txt)

    def _build_solo(self):
        """全屏时底部的一条操作带：翻页 + 页码 + 退出，不压住纸面"""
        app, p = self.app, self.app.px
        bar = tk.Frame(self, bg=DOCK)
        wrap = tk.Frame(bar, bg=DOCK)
        wrap.pack(expand=True)
        self._solo_prev = app._ghost_button(wrap, "上一页", lambda: self.flip(-1), surface=DOCK)
        self._solo_prev.pack(side="left")
        self._solo_page = tk.Label(wrap, text="1 / 1", font=app.f_ui_s, fg=INK, bg=DOCK,
                                   width=8, anchor="center")
        self._solo_page.pack(side="left", padx=p(10))
        self._solo_next = app._ghost_button(wrap, "下一页", lambda: self.flip(1), surface=DOCK)
        self._solo_next.pack(side="left")
        # 全屏里也能缩放：纸面装不下时看细节，装得下时看整版
        zv = tk.Frame(wrap, bg=DOCK)
        zv.pack(side="left", padx=(p(22), 0))
        m = tk.Label(zv, text="−", font=app.f_ui, fg=MUTED, bg=DOCK,
                     cursor="hand2", padx=p(5))
        m.pack(side="left")
        self._solo_pct = tk.Label(zv, text="100%", font=app.f_ui_s, fg=INK, bg=DOCK,
                                  width=5, anchor="center", cursor="hand2")
        self._solo_pct.pack(side="left")
        pl = tk.Label(zv, text="+", font=app.f_ui, fg=MUTED, bg=DOCK,
                      cursor="hand2", padx=p(5))
        pl.pack(side="left")
        m.bind("<Button-1>", lambda e: self.zoom_step(-1))
        pl.bind("<Button-1>", lambda e: self.zoom_step(1))
        self._solo_pct.bind("<Button-1>", lambda e: self.set_zoom(1.0))
        self._solo_exit = app._ghost_button(wrap, "退出", app.toggle_fullscreen,
                                            primary=True, surface=DOCK)
        self._solo_exit.pack(side="left", padx=(p(26), 0))
        self._solo = bar

    def _sync_solo(self):
        try:
            if self._solo is not None:
                self._solo_page.configure(
                    text=("%d / %d" % (self.page, self.total)) if self.total else "— / —")
                # 到头的那个方向直接变淡、光标也换掉，别让人以为还能翻
                at_first = self.page <= 1
                at_last = self.page >= max(1, self.total)
                for b, dead in ((self._solo_prev, at_first), (self._solo_next, at_last)):
                    b.configure(fg=FAINT if dead else MUTED,
                                cursor="arrow" if dead else "hand2")
        except Exception:
            pass

    def set_solo(self, on):
        """全屏预览：藏掉标题行、文件名行与页脚，纸面吃满整屏，底部留一条翻页/退出带"""
        p = self.app.px
        try:
            if on:
                # 进全屏就是把整页摆进来：先复位缩放与平视位置，
                # 否则会沿用上次放大到 160% 的样子，只看到纸的一角（v3.7 用户报的「看不全」）
                self._reset_pan()
                if abs(getattr(self, "zoom", 1.0) - 1.0) > 1e-6:
                    self.set_zoom(1.0)
                self.head.pack_forget()
                self.row2.pack_forget()
                self.foot.pack_forget()
                self.configure(bg=DOCK)
                self.shell.pack_configure(pady=(p(8), 0))
                if self._solo is None:
                    self._build_solo()
                self._solo.pack(side="bottom", fill="x", pady=(p(6), p(10)))
                self._sync_solo()
                # 全屏尺寸要等窗口真放大后才生效，先排一次让纸立刻按新画布算
                try:
                    self.app.root.after(120, self._render)
                except Exception:
                    pass
            else:
                if self._solo is not None:
                    self._solo.pack_forget()
                self.configure(bg=PAPER)
                self.shell.pack_configure(pady=(0, 0))
                self.head.pack(fill="x", pady=(0, p(7)), before=self.shell)
                self.row2.pack(fill="x", pady=(p(2), 0), before=self.shell)
                if not getattr(self.app, "_short", False):
                    self.foot.pack(fill="x", pady=(p(7), 0))
        except Exception:
            pass

    def _show_pager(self, on):
        try:
            if on:
                self.pager.pack(side="right")
            else:
                self.pager.pack_forget()
        except Exception:
            pass

    def idle(self, text, hint=""):
        self.token += 1
        self.state = "idle"
        self.col_path = ""
        self.page = 1
        self.total = 0
        self._set_name("")
        self._show_pager(False)
        # 同一句话原来在纸面与页脚各写一遍。留纸面那一处，页脚只在有翻页信息时说话
        self._idle_text, self._idle_hint = text, hint or ""
        self.note.configure(text="")
        self._paint_text(text, hint or "")

    def show(self, path, label, kind="原稿"):
        if not path or not os.path.exists(path):
            self.idle("文件不在了。", "可能被移动或改名，重新拖进来即可。")
            return
        if path == self.col_path:
            return
        self.col_path = path
        self.page = 1
        self.kind = kind
        self._set_name(label, kind)
        self._render()

    def flip(self, step):
        if self.state != "ready" or self.total < 2:
            return
        page = self.page + step
        if 1 <= page <= self.total:
            self.page = page
            self._reset_pan()
            self._render()

    # ---------------------------------------------------------------- 缩放
    def set_zoom(self, z, rerender=True):
        self._reset_pan()
        z = max(self.zoom_steps[0], min(self.zoom_steps[-1], float(z)))
        self.zoom = z
        try:
            self.z_pct.configure(text="%d%%" % int(round(z * 100)))
            self.z_minus.configure(fg=FAINT if z <= self.zoom_steps[0] + 1e-6 else MUTED)
            self.z_plus.configure(fg=FAINT if z >= self.zoom_steps[-1] - 1e-6 else MUTED)
            if self._solo_pct is not None:
                self._solo_pct.configure(text="%d%%" % int(round(z * 100)))
        except Exception:
            pass
        if rerender and self.col_path:
            self._render()

    def zoom_step(self, d):
        steps = list(self.zoom_steps)
        cur = self.zoom
        if d > 0:
            nxt = min([s for s in steps if s > cur + 1e-6] or [steps[-1]])
        else:
            nxt = max([s for s in steps if s < cur - 1e-6] or [steps[0]])
        self.set_zoom(nxt)

    # ---------------------------------------------------------------- 校验入口
    def set_check(self, text, target=None):
        """右上角那枚「校验 N 项 →」。没有校验结果时整枚隐去，不留空链接。"""
        self._check_target = target
        try:
            if text:
                self.check_link.configure(text=text)
                self.check_link.pack(side="right")
            else:
                self.check_link.pack_forget()
        except Exception:
            pass

    def _open_check(self):
        target = getattr(self, "_check_target", None)
        if target:
            try:
                self.app._open_check_sheet(target[0], target[1])
                return
            except Exception:
                pass
        self.app._toggle_log()

    # ---------------------------------------------------------------- 渲染
    def _box(self):
        """纸面盒子：按 A4 比例整页装进可视区，再乘缩放。
        先按 A4 反算，而不是把画布框直接丢给渲染器——否则不同页宽高比
        会让纸面忽大忽小，放大后还会跑到左上角去（v3.6 的「位置错乱」）。"""
        self.canvas.update_idletasks()
        # 留一圈明显的气口：只减一圈 s5 时 100% 的纸会顶到画布边缘，
        # 看着像被裁掉了半行（v3.7「整页看不全」的另一半原因）
        margin = self.app.sp("s5") + self.app.px(10)
        w = max(120, self.canvas.winfo_width() - margin)
        h = max(120, self.canvas.winfo_height() - margin)
        ph = min(h, w * 297.0 / 210.0)
        pw = ph * 210.0 / 297.0
        z = getattr(self, "zoom", 1.0)
        return max(80, int(pw * z)), max(80, int(ph * z))

    def _render(self):
        self.token += 1
        token = self.token
        path, page = self.col_path, self.page
        if not path:
            return
        bw, bh = self._box()
        if bw < 140 or bh < 140:
            return
        self.state = "busy"
        if PV.mode()[0] == "paint":
            self._paint_text("正在按版式结果自绘…", "离线预览不借 Word / WPS，长稿要一两秒。")
        else:
            self._paint_text("正在生成预览…", "第一次要借 Word 或 WPS 把稿子导成 PDF，稍等两三秒。")
        threading.Thread(target=self._work, args=(token, path, page, bw, bh),
                         daemon=True).start()
        if self._poll_job is None:
            self._poll_job = self.app.root.after(80, self._drain)

    def _work(self, token, path, page, bw, bh):
        try:
            try:
                import pythoncom
                pythoncom.CoInitialize()
            except Exception:
                pass
            img, total = PV.render_page(path, page, bw, bh)
            self.results.put((token, "ok", img, total, page, ""))
        except PV.PreviewError as exc:
            self.results.put((token, "err", None, 0, page, (exc.code, exc.msg)))
        except Exception as exc:
            self.results.put((token, "err", None, 0, page, ("FAIL", str(exc))))

    def _drain(self):
        self._poll_job = None
        got = False
        if not self.winfo_exists():
            return
        try:
            while True:
                token, kind, img, total, page, info = self.results.get_nowait()
                if token != self.token:
                    continue
                got = True
                if kind == "ok":
                    self.state = "ready"
                    self.total = total
                    self.page = page
                    self._paint_image(img)
                    self.page_lbl.configure(text="%d / %d" % (page, total))
                    self._show_pager(total > 1)
                    self._sync_solo()
                    # 页脚只报页码：视图名在上面的名字行，实现细节（谁画的）不出界面
                    self.note.configure(text=("第 %d/%d 页" % (page, total)) if total > 1 else "第 1/1 页")
                else:
                    code, msg = info
                    # 组件缺失 / 转换失败时先自己换条路，别把「请重装」摔给用户：
                    # PDF 那条走不通就退回内置自绘，只降一次，日志留个印。
                    if (code in ("NO_ENGINE", "NO_WORD", "NO_OFFICE", "EXPORT_FAIL")
                            and PV.mode()[0] != "paint"
                            and not getattr(self, "_fell_back", False)):
                        self._fell_back = True
                        self.app._log("预览：%s，改用内置渲染" % msg, "dim")
                        PV.set_engine("paint")
                        self.state = "busy"
                        self._render()
                        return
                    self.state = "error"
                    hint = ""
                    if code in ("NO_WORD", "NO_OFFICE"):
                        hint = "到「设置 · 输出」把预览方式换成「内置渲染」，不装 Office 也能看。"
                    elif code == "LOCKED":
                        hint = "在 Word / WPS 里关掉这份文档，再点一下这里重试。"
                    elif code in ("EXPORT_FAIL", "FAIL"):
                        hint = "到「设置 · 输出」换一种预览方式（内置渲染 / Word / WPS）再试。"
                    elif code in ("PAINT_FAIL", "DAMAGED"):
                        hint = "这份稿子自绘不了，把「预览用」换成 Word / WPS 试试。"
                    self._paint_text(msg, hint)
                    self._show_pager(False)
                    self.note.configure(text=hint)
        except queue.Empty:
            pass
        if not got and self.state == "busy":
            self._poll_job = self.app.root.after(120, self._drain)

    # ---------------------------------------------------------------- 画
    def _paint_text(self, title, sub):
        cv = self.canvas
        cv.delete("all")
        self._img = None
        self._last_img = None
        self._reset_pan()
        w = cv.winfo_width() or 300
        h = cv.winfo_height() or 300
        if self.state == "idle" and w > 160 and h > 160:
            ph = min(h * 0.84, w * 1.12)
            pw = ph * 210.0 / 297.0
            x, y = (w - pw) / 2.0, (h - ph) / 2.0
            cv.create_rectangle(x + 2, y + 3, x + pw + 2, y + ph + 3,
                                fill=SHADOW1, outline="")
            # 纸就是纸：白纸在四套外观下都不变，只换它背后的台面
            cv.create_rectangle(x, y, x + pw, y + ph, fill=DOC_PAPER, outline=LINE)
        cv.create_text(w / 2, h / 2 - (self.app.sp("s3") if sub else 0),
                       text=title, font=self.app.f_ui, fill=MUTED,
                       width=w - self.app.px(44), justify="center")
        if sub:
            cv.create_text(w / 2, h / 2 + self.app.sp("s4"), text=sub,
                           font=self.app.f_ui_xs, fill=FAINT,
                           width=w - self.app.px(44), justify="center")

    def _paint_image(self, img):
        from PIL import ImageTk
        cv = self.canvas
        cv.delete("all")
        self._last_img = img
        self._shot = ImageTk.PhotoImage(img)
        w = cv.winfo_width() or img.width
        h = cv.winfo_height() or img.height
        dx, dy = self._pan_clamp(img.width, img.height, w, h)
        x, y = (w - img.width) / 2.0 + dx, (h - img.height) / 2.0 + dy
        # 纸张投影：一条偏移线，不用真阴影（Tk 没有 box-shadow）
        cv.create_rectangle(x + 2, y + 2, x + img.width + 2, y + img.height + 2,
                            fill=SHADOW2, outline="")
        cv.create_image(x, y, image=self._shot, anchor="nw")
        cv.create_rectangle(x, y, x + img.width, y + img.height, outline=STRONG)

    def _pan_clamp(self, iw, ih, w, h):
        """把拖动偏移夹在纸面范围内：纸面比可视区小就一律居中；
        比可视区大就不许拖出白边。返回实际生效的偏移。"""
        dx, dy = self._pan
        mx, my = max(0.0, (iw - w) / 2.0), max(0.0, (ih - h) / 2.0)
        dx = max(-mx, min(mx, dx))
        dy = max(-my, min(my, dy))
        self._pan = [dx, dy]
        return dx, dy

    def _pan_start(self, e):
        if getattr(self, "zoom", 1.0) <= 1.0:
            self._drag = None
            return
        self._drag = (e.x, e.y, self._pan[0], self._pan[1])
        try:
            self.canvas.configure(cursor="fleur")
        except Exception:
            pass

    def _pan_move(self, e):
        if not self._drag:
            return
        x0, y0, dx0, dy0 = self._drag
        self._pan = [dx0 + (e.x - x0), dy0 + (e.y - y0)]
        img = getattr(self, "_last_img", None)
        if img is not None:
            self._paint_image(img)

    def _pan_end(self, _e=None):
        self._drag = None
        try:
            self.canvas.configure(cursor="")
        except Exception:
            pass

    def _reset_pan(self):
        self._pan = [0, 0]
        self._drag = None

    def _on_resize(self, _e=None):
        if self._resize_job:
            try:
                self.app.root.after_cancel(self._resize_job)
            except Exception:
                pass
            self._resize_job = None
        if not self.winfo_exists():
            return
        if self.state in ("ready", "error"):
            self._resize_job = self.app.root.after(260, self._render)
        elif self.state == "idle":
            self._paint_text(getattr(self, "_idle_text", "尚未排版"),
                             getattr(self, "_idle_hint", ""))

    def _on_destroy(self, _e=None):
        """换肤会整套重建，旧的定时器不清掉会在销毁后回调报 invalid command name"""
        for job in (self._resize_job, self._poll_job):
            if job:
                try:
                    self.app.root.after_cancel(job)
                except Exception:
                    pass
        self._resize_job = self._poll_job = None

    def _on_wheel(self, e):
        # Ctrl+滚轮缩放；不带 Ctrl 仍是翻页
        if getattr(e, "state", 0) & 0x0004:
            self.zoom_step(1 if e.delta > 0 else -1)
            return "break"
        self.flip(-1 if e.delta > 0 else 1)


class Scroll(tk.Frame):
    """可滚动的内容区：窗口够高就整段显示，不够高就滚，绝不把底部的按钮顶出窗口。
    右侧挂一根自绘滚动条（gw_ui.ThinBar）：ttk 的滚动条在深色主题下仍是系统灰白，
    一条灰条就把整屏的色破掉了。条子只在内容超出时出现，出现与否由 Tk 的
    yscrollcommand 自己判（first=0 / last=1 时整条隐去）。"""

    def __init__(self, parent, bg=None, app=None):
        bg = bg or PANEL
        tk.Frame.__init__(self, parent, bg=bg)
        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0, bd=0, height=1)
        self.bar = None
        if app is not None:
            self.bar = UI.ThinBar(self, command=self.canvas.yview, orient="vertical",
                                  pal=app._pal(), px=app.px, grow=False)
            self.bar.pack(side="right", fill="y", padx=(self.px_gap(app), self.px_gap(app)))
            self.canvas.configure(yscrollcommand=self.bar.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.inner = tk.Frame(self.canvas, bg=bg)
        self.win = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.inner.bind("<Configure>", lambda e: self.canvas.configure(
            scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", self._on_canvas)
        # 滚轮统一由 App._wheel_router 派发：鼠标停在输入框、下拉框上也要能滚，
        # 所以这里只挂一个「我是可滚区」的标记，不再逐个控件绑 <MouseWheel>
        self.canvas._gw_handler = self._wheel

    @staticmethod
    def px_gap(app):
        """滚动条与内容之间留 2px，免得字贴着条子"""
        try:
            return app.px(2)
        except Exception:
            return 2

    def _on_canvas(self, event):
        self.canvas.itemconfigure(self.win, width=event.width)
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _wheel(self, event):
        bbox = self.canvas.bbox("all")
        if not bbox or bbox[3] - bbox[1] <= self.canvas.winfo_height():
            return
        if event.delta:
            delta = -1 * (event.delta // 120)
        else:
            delta = 1 if event.num == 5 else -1
        self.canvas.yview_scroll(delta, "units")


class Tooltip:
    # 迭代8：全局只允许一个提示浮层。旧版每个控件各弹一个 Toplevel，
    # 结构目录一行挂了 3 个，鼠标在行内一走就叠出几个黑框，挡住下面的条目。
    _current = None

    def __init__(self, widget, text, app):
        self.widget, self.text, self.app = widget, text, app
        self.tip = None
        widget.bind("<Enter>", self.show, add="+")
        widget.bind("<Leave>", self.hide, add="+")

    @classmethod
    def hide_current(cls):
        """点开菜单 / 切换页面前主动收掉浮层，避免提示压在菜单上"""
        cur = cls._current
        if cur is not None:
            cur.hide()

    def show(self, _e=None):
        if not self.text or self.tip:
            return
        Tooltip.hide_current()          # 新提示出现前先收掉旧的，绝不叠加
        x = self.widget.winfo_rootx() + self.app.sp("s3")
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + self.app.sp("s1")
        self.tip = tk.Toplevel(self.widget)
        self.tip.wm_overrideredirect(True)
        self.tip.wm_geometry("+%d+%d" % (x, y))
        # 长文本要换行：不封顶会拉成一条横线，读不了
        tk.Label(self.tip, text=self.text, font=self.app.f_ui_s, bg=TOOL_BG, fg=TOOL_FG,
                 padx=self.app.sp("s2"), pady=self.app.sp("s1"), justify="left",
                 wraplength=self.app.px(300)).pack()
        Tooltip._current = self

    def hide(self, _e=None):
        if self.tip:
            self.tip.destroy()
            self.tip = None
        if Tooltip._current is self:
            Tooltip._current = None


# Tk 在部分环境（DPR 125% 且进程自启动就声明了 DPI 感知）里会把 wm geometry 的
# 数字当成「缩放单位」而不是物理像素，结果窗口比要的小一整档、右边面板被切掉。
# 启动时实测一次比例，之后所有窗口尺寸都乘上这个系数。
UI_K = 1.0


def fit_size(win, w, h, x=None, y=None):
    """按物理像素设窗口大小（自动补偿 Tk 的缩放单位差异）"""
    w, h = int(round(w * UI_K)), int(round(h * UI_K))
    if x is None:
        win.geometry("%dx%d" % (w, h))
    else:
        win.geometry("%dx%d+%d+%d" % (w, h, int(x), int(y)))


class App:
    def __init__(self, root):
        self.root = root
        # 向导状态机持有文件列表本体：App.files 与 wiz.files 是同一个 list，
        # 不复制、不镜像。两套各存一份，迟早出现「行里有、守卫看不见」。
        self.wiz = WZ.Wizard()
        self.files = self.wiz.files
        self.running = False
        self.stop_flag = False
        self.failures = []
        self.q = queue.Queue()
        self.preset_key = "gb9704"
        # 结构页的人工改判：{源文件绝对路径: {预处理后段落序号: kind}}
        self.overrides = {}
        # 结构页搜索：只在「结构」视图生效，按段落文字筛，不改判定
        self.search_var = tk.StringVar(value="")
        self._search_job = None
        self.left_tab = "files"
        self.struct_rows = []
        self.out_dir = ""
        self.headers = []
        self.active_id = ""
        self.tab = "format"

        self.to_pdf = tk.BooleanVar(value=False)
        self.open_after = tk.BooleanVar(value=False)
        self.auto_check = tk.BooleanVar(value=True)
        self.use_custom_dir = tk.BooleanVar(value=False)
        self.add_pagenum = tk.BooleanVar(value=True)
        self.del_blank = tk.BooleanVar(value=True)
        self.header_on = tk.BooleanVar(value=False)
        # 版记：抄送 / 印发机关 / 印发日期（启用与否跟每套标准的默认值走，见 apply_preset）
        self.tail_on = tk.BooleanVar(value=False)
        self.tail_cc = tk.StringVar(value="")
        self.tail_org = tk.StringVar(value="")
        self.tail_date = tk.StringVar(value="")
        self.tail_pin = tk.BooleanVar(value=True)      # 版记贴版心下边缘
        self.recent = []
        # 部件：装订线（每页左侧竖线）与「文号年份用六角括号」
        self.gutter_on = tk.BooleanVar(value=False)
        self.gutter_dist = tk.StringVar(value="10")
        self.gutter_w = tk.StringVar(value="6")
        self.bracket_on = tk.BooleanVar(value=True)
        self.line_value = tk.StringVar(value="29")
        self.line_unit = tk.StringVar(value="磅")
        self.indent_var = tk.StringVar(value="2")
        # 样式开关：正文 / 标题各自的加粗、加斜（默认全关，与旧版排版输出一致）
        self.body_bold = tk.BooleanVar(value=False)
        self.body_italic = tk.BooleanVar(value=False)
        # 兼容旧名：title_bold/italic 现在与 body_bold/italic 共用同一组控件变量，
        # 真正的值按 style_role 分槽存 self.style_store。
        self.title_bold = self.body_bold
        self.title_italic = self.body_italic
        self.style_role = "body"
        self.style_store = {}
        self.header_pick = tk.StringVar(value="")
        self.margin_vars = {k: tk.StringVar(value=str(v)) for k, v in
                            E.PRESETS["gb9704"]["margins_mm"].items()}

        self.headers = seed_headers()
        self.active_id = self.headers[0]["id"]

        self.theme_key = self._peek_theme()
        self.motion_pref = self._peek_motion()      # auto / on / off
        self.engine_pref = self._peek_engine()      # 预览画法：paint / auto / word / wps
        PV.set_engine(self.engine_pref)
        self.inline_h2 = tk.BooleanVar(value=True)  # 首句（一）…。按二级标题
        self.fs = False
        self.hc = apply_contrast(MO.system_high_contrast())
        apply_theme(self.theme_key)
        try:
            R.load()
        except Exception:
            pass

        self.manual_show = tk.BooleanVar(value=False)  # 启动时显示用户手册（默认不勾选）
        self.manual_win = None
        # 迭代11：更新源 / 间隔 / 是否自动检查全部由 gw_update_config.py 与管理员
        # 环境变量决定，客户端不提供更新设置项（设置窗不再有「更新」页）。
        self.update_mgr = None
        self._init_window()
        self._init_fonts()
        self.toast = UI.Toast(self.root, self._pal, self.px, self.f_ui_s)
        self._build()
        self._load_settings()
        self._fit_window()
        self._refresh_rows()
        self._refresh_header_ui()
        self._poll()
        self._maybe_show_manual()
        self._init_updates()
        # 质检 Q8：空的过期崩溃转储不值得占盘，启动时静默清掉（非空的留着）
        try:
            P.cleanup_crash(min_age_days=7)
        except Exception:
            pass

    # ---------------------------------------------------------------- 基建
    def _peek_theme(self):
        """界面还没建就要知道用哪套色，所以先单独读一次设置文件"""
        try:
            with open(_settings_file(), "r", encoding="utf-8") as f:
                k = (json.load(f) or {}).get("theme")
            return k if k in dict(THEME_ORDER) else "gbold"
        except Exception:
            return "gbold"

    def _peek_motion(self):
        """动效偏好：auto=跟系统、on=减少动效、off=不减少"""
        try:
            with open(_settings_file(), "r", encoding="utf-8") as f:
                v = (json.load(f) or {}).get("motion")
            return v if v in ("auto", "on", "off") else "auto"
        except Exception:
            return "auto"

    def _peek_engine(self):
        """预览画法偏好：auto=自动（WPS 优先）、paint=内置渲染、word、wps。

        默认走 auto（v2.28 起）。老设置里若只是当年那个默认值 paint、用户从没在
        「预览用」下拉里手动选过（没有 preview_engine_user 标记），就当没设过，
        按新默认来；手动选过 paint 的照旧保留。
        """
        try:
            with open(_settings_file(), "r", encoding="utf-8") as f:
                s = json.load(f) or {}
            v = s.get("preview_engine")
            if v not in ("paint", "auto", "word", "wps"):
                return "auto"
            if v == "paint" and not s.get("preview_engine_user"):
                return "auto"
            return v
        except Exception:
            return "auto"          # 头一次跑（没有设置文件）：按新默认来

    def reduce_motion(self):
        """当前是否该把动效降为瞬时（系统设置 + 手动覆盖，任一要求减少就减少）"""
        if getattr(self, "motion_pref", "auto") == "on":
            return True
        if self.motion_pref == "off":
            return False
        return not MO.system_animations_on()

    def dur(self, name):
        """取一档时长；减少动效时为 0（调用方的 step(1.0) 会直接落到终点）"""
        return 0 if self.reduce_motion() else T.DURATION.get(name, 160)

    def system_dpi(self):
        """可靠地拿到当前显示缩放：优先窗口 DPI，再退到系统 DPI 与注册表"""
        vals = []
        try:
            from ctypes import windll
            try:
                vals.append(int(windll.user32.GetDpiForWindow(self.root.winfo_id())))
            except Exception:
                pass
            try:
                vals.append(int(windll.user32.GetDpiForSystem()))
            except Exception:
                hdc = windll.user32.GetDC(0)
                vals.append(int(windll.gdi32.GetDeviceCaps(hdc, 88)))
                windll.user32.ReleaseDC(0, hdc)
        except Exception:
            pass
        for v in vals:
            if 96 <= v <= 384:
                return v
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Control Panel\Desktop") as k:
                dpi = int(winreg.QueryValueEx(k, "LogPixels")[0])
                if 96 <= dpi <= 384:
                    return dpi
        except Exception:
            pass
        return 96

    def _init_window(self):
        self.root.title(APP_TITLE + "  v" + VERSION)
        self.root.configure(bg=PAPER)
        dpi = self.system_dpi()
        self.S = max(1.0, dpi / 96.0)
        if os.environ.get("GWDEBUG"):
            try:
                with open(os.path.join(P.temp_dir(), "gongwen_diag.txt"),
                          "a", encoding="utf-8") as f:
                    f.write("gui dpi=%d S=%.2f\n" % (dpi, self.S))
            except Exception:
                pass
        try:
            self.root.tk.call("tk", "scaling", dpi / 72.0)
        except Exception:
            pass
        w, h = self.px(1108), self.px(766)
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        # 迭代9：初始窗口别顶到屏幕底。工作区 82% 封顶，第一步空态上方那片
        # 空白本来就不需要那么高；恢复旧几何、校准、自适应三条路也走同一上限。
        h = min(h, int(self._max_win_h() / max(UI_K, 0.5)))
        if sh < self.px(840):
            h = max(self.px(660), sh - self.px(90))
        if sw < self.px(1108) + self.px(40):
            w = max(self.px(980), sw - self.px(40))
        self._want = (w, h)
        fit_size(self.root, w, h, max(0, (sw - w) // 2), max(0, (sh - h) // 2 - self.px(28)))
        # 最小尺寸不能按 1.25 倍往上抬：px(900) 在 125% 缩放下是 1125，
        # 副屏 960 宽就再也拖不进去了。给一个物理像素上限，窄屏才有活路。
        mw = min(self.px(T.MINWIN["w"]), 940)
        mh = min(self.px(T.MINWIN["h"]), 620)
        self.root.minsize(mw, mh)
        base = os.path.dirname(os.path.abspath(__file__))
        try:
            ico = os.path.join(base, "app.ico")
            if os.path.exists(ico):
                self.root.iconbitmap(ico)
            # 再挂一张 32px PNG 当默认小图标：标题栏、任务栏都用它，
            # 比让 Windows 自己从 ico 里挑帧清楚得多（弹窗会继承这一张）
            png = os.path.join(base, "app-32.png")
            if os.path.exists(png):
                self._icon_img = tk.PhotoImage(file=png)
                self.root.iconphoto(True, self._icon_img)
        except Exception:
            pass
        self.root.after(120, self._calibrate)
        # 标题栏染色要在窗口真正露面之后再刷一次：Windows 只在收到重绘时才换色，
        # 一次调用常常被随后的显示流程盖回去。
        self.root.after(300, self._tint_titlebar)
        self.root.after(1500, self._tint_titlebar)

    def _real_size(self):
        """窗口真实的客户区像素（Win32 实测，绕开 Tk 自己的单位换算）"""
        try:
            import ctypes
            from ctypes import wintypes
            u = ctypes.windll.user32
            r = wintypes.RECT()
            hwnd = self._top_hwnd()
            target = hwnd or self.root.winfo_id()
            if u.GetClientRect(target, ctypes.byref(r)):
                w, h = r.right - r.left, r.bottom - r.top
                if w > 50 and h > 50:
                    return w, h
        except Exception:
            pass
        return 0, 0

    def _top_hwnd(self):
        """本进程里标题与主窗口一致的那个顶层窗口句柄（Tk 的 winfo_id 有时指向另一层）"""
        try:
            import ctypes
            from ctypes import wintypes
            u = ctypes.windll.user32
            want = self.root.title()
            pid = os.getpid()
            found = []

            def cb(h, l):
                p = wintypes.DWORD()
                u.GetWindowThreadProcessId(h, ctypes.byref(p))
                if p.value == pid and u.IsWindowVisible(h):
                    n = u.GetWindowTextLengthW(h)
                    if n:
                        buf = ctypes.create_unicode_buffer(n + 1)
                        u.GetWindowTextW(h, buf, n + 1)
                        if buf.value.strip() == want.strip():
                            found.append(h)
                return True

            CB = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
            u.EnumWindows(CB(cb), 0)
            return found[0] if found else 0
        except Exception:
            return 0

    def _calibrate(self):
        """实测「要的像素」和「实际像素」的比例，修正后再摆一遍窗口"""
        global UI_K
        try:
            self.root.update_idletasks()
            w0, h0 = getattr(self, "_want", (0, 0))
            real_w, real_h = self._real_size()
            if not (w0 and real_w) or abs(real_w - w0) <= 2:
                return
            k = float(w0) / real_w
            if not (0.5 < k < 2.5):
                return
            UI_K = k
            sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
            w, h = int(w0 * k), min(int(h0 * k), self._max_win_h())
            self.root.geometry("%dx%d+%d+%d" % (w, h, max(0, (sw - w) // 2),
                                                max(0, (sh - h) // 3)))
            try:
                # 迭代9：最小高度也别越过上限，否则 Tk 会把刚夹好的窗口又撑回去
                self.root.minsize(int(self.px(1000) * k),
                                  min(int(self.px(620) * k), self._max_win_h()))
            except Exception:
                pass
            self.root.after(120, self._calibrate_done)
        except Exception:
            pass

    def _calibrate_done(self):
        """比例修好后，弹窗也随之重摆一遍（此刻一般还没有弹窗，留着防意外）"""
        try:
            self.root.update_idletasks()
        except Exception:
            pass

    def _tint_titlebar(self):
        """把标题栏染成当前外观：深色主题下发「用深色标题栏」，
        再尽量把底色/字色对齐（Win11 支持 35/36，Win10 只认深色开关）。
        任何一步失败都静默跳过，界面照常。"""
        try:
            from ctypes import windll, byref, c_int

            def bgr(h):
                h = h.lstrip("#")
                return int("00" + h[4:6] + h[2:4] + h[0:2], 16)

            hwnd = self._top_hwnd() or windll.user32.GetParent(self.root.winfo_id())
            dark = (CURRENT_THEME == "dark" or
                    (CURRENT_THEME == "auto" and system_prefers_dark()))
            flag = c_int(1 if dark else 0)
            rc = []
            for attr in (20, 19):          # 20 是现行编号，19 给早期的 1809~1903
                rc.append((attr, windll.dwmapi.DwmSetWindowAttribute(hwnd, attr, byref(flag), 4)))
            for attr, color in ((35, bgr(PAPER)), (36, bgr(INK))):
                rc.append((attr, windll.dwmapi.DwmSetWindowAttribute(hwnd, attr, byref(c_int(color)), 4)))
            if os.environ.get("GWDEBUG"):
                with open(os.path.join(P.temp_dir(), "gongwen_diag.txt"),
                          "a", encoding="utf-8") as f:
                    f.write("tint hwnd=%s theme=%s dark=%s -> %s\n" % (hwnd, CURRENT_THEME, dark, rc))
        except Exception:
            pass

    def px(self, v):
        return int(round(v * getattr(self, "S", 1.0)))

    def sp(self, role):
        """间距令牌（s1..s8 = 4/8/12/16/24/32/48/64）。与 px 同值，只为让间距有名字"""
        return T.space(role, getattr(self, "S", 1.0))

    # ---------------------------------------------------------------- 弹窗外壳
    # 六个二级窗原来各有各的写法：定位五套（不定位 / 屏幕居中 / 屏幕 1/3 /
    # 三份复制粘贴的 _center / 父窗 +80 硬偏移），页脚 6/5/5/2/2/0 颗，
    # 设置窗还在标题栏写「设置」、窗内又写一遍。外壳只实现一次，窗只管内容。
    def _sheet(self, title, w=None, h=None, resizable=False, remember=None):
        """开一张纸：只写窗口名（窗内不再重复同一句话），其余交给 _sheet_done。"""
        win = tk.Toplevel(self.root, bg=PAPER)
        self._sheet_init(win, title, w, h, resizable, remember)
        return win

    def _sheet_init(self, win, title, w=None, h=None, resizable=False, remember=None):
        """类式弹窗用：self 已经是 Toplevel，只在它身上补齐外壳参数。"""
        win.title(title)
        win.transient(self.root)
        win.configure(bg=PAPER)
        if not resizable:
            win.resizable(False, False)
        win._sheet = {"w": w, "h": h, "resizable": bool(resizable), "remember": remember}
        win.bind("<Escape>", lambda e: win.destroy())

    def _sheet_foot(self, win, body=None, ok_text=None, on_ok=None, cancel_text="关闭",
                    extra_text=None, extra_cmd=None, danger_text=None, danger_cmd=None,
                    actions=None):
        """页脚：左边只放「恢复默认」这类文字动作，右边永远只有一颗主按钮。

        `body` 传内容区最外层容器：页脚必须先占底部，否则被 expand 的内容区挤没。
        """
        p = self.px
        foot = tk.Frame(win, bg=PAPER)
        if body is not None:
            foot.pack(side="bottom", fill="x", before=body)
        else:
            foot.pack(side="bottom", fill="x")
        tk.Frame(foot, bg=LINE, height=1).pack(fill="x")
        inner = tk.Frame(foot, bg=PAPER, height=p(56))
        inner.pack(fill="x", padx=p(22), pady=(p(10), p(12)))
        inner.pack_propagate(False)
        if danger_text:
            b = self._button(inner, danger_text, danger_cmd, level="text", size="s",
                             surface=PAPER)
            self.btn_color(b, SEAL)
            b.pack(side="left", pady=p(4))
        if extra_text:
            b = self._button(inner, extra_text, extra_cmd, level="text", size="s",
                             surface=PAPER)
            self.btn_color(b, MUTED)
            b.pack(side="left", pady=p(4), padx=(p(14) if danger_text else 0, 0))
            win._extra_btn = b
        if cancel_text:
            c = self._button(inner, cancel_text, win.destroy, level="text", size="s",
                             surface=PAPER)
            self.btn_color(c, MUTED)
            c.pack(side="right", pady=p(4))
            win._cancel_btn = c
        if ok_text:
            o = self._button(inner, ok_text, on_ok, level="primary", size="m")
            o.pack(side="right", padx=(0, p(10)), pady=p(2))
            win._ok_btn = o
            try:
                win.bind("<Return>", lambda e: self._btn_activate(o))
            except Exception:
                pass
        # 次操作最多一颗（v3.1：一屏一颗主按钮 + 至多一颗描边，其余进「更多」）
        acts = []
        for txt, cmd in reversed(list(actions or [])[:1]):
            b = self._button(inner, txt, cmd, level="secondary", size="s", surface=PAPER)
            b.pack(side="right", padx=(0, p(8)), pady=p(4))
            acts.append(b)
        win._action_btns = acts
        return inner

    def _frame_xy(self, win):
        """从 wm geometry 串里取出外框左上角（Tk 设的就是外框坐标）"""
        g = win.wm_geometry()                     # 形如 640x480+120+80
        m = re.search(r"([+-]\d+)([+-]\d+)$", g or "")
        if not m:
            return win.winfo_rootx(), win.winfo_rooty()
        return int(m.group(1)), int(m.group(2))

    def _sheet_done(self, win, grab=True, focus=None):
        """量内容 → 定尺寸（三档）→ 居父窗 → 锁最小/最大 → 抢焦点。"""
        cfg = win._sheet
        p = self.px
        win.update_idletasks()
        # 宽度阶梯：640 单列表 / 700 四列小表 / 760 主设置 / 880 宽表。
        tier = (640, 700, 760, 880)

        def snap(v):
            # 三级小窗（<600）用给定定值，不进三档：它就是一张小条，不该被撑成 640
            if v < 600:
                return v
            return min(tier, key=lambda c: abs(c - v))

        w = snap(cfg["w"]) if cfg["w"] else snap(win.winfo_reqwidth())
        h = cfg["h"] or win.winfo_reqheight()
        sh = win.winfo_screenheight()
        h = min(h, sh - p(80))
        if cfg["remember"]:
            sizes = getattr(self, "_win_sizes", None)
            if sizes is None:
                sizes = self._win_sizes = {}
            saved = sizes.get(cfg["remember"])
            if saved:
                w, h = max(p(640), saved[0]), max(p(440), min(saved[1], sh - p(80)))
            win.minsize(p(640), p(440))

            def _remember(e=None):
                if e is None or e.widget is win:
                    try:
                        sizes[cfg["remember"]] = (win.winfo_width(), win.winfo_height())
                    except Exception:
                        pass
            win.bind("<Configure>", _remember, add="+")
        r = self.root
        x = r.winfo_rootx() + max(0, (r.winfo_width() - w) // 2)
        y = r.winfo_rooty() + max(0, (r.winfo_height() - h) // 3)
        fit_size(win, w, h, x, y)
        # geometry 摆的是**外框**左上角，winfo_rootx/y 量的是**客户区**左上角，
        # 两者差一个标题栏+描边（125% 下实测 38px），二级窗因此整体下沉一截。
        # 同一个口径量一遍、按差值补一次，任何 DPI、任何标题栏样式都对得上。
        win.update_idletasks()
        try:
            gx, gy = self._frame_xy(win)
            dx, dy = win.winfo_rootx() - gx, win.winfo_rooty() - gy
            if dx or dy:
                x, y = x - dx, y - dy
                fit_size(win, w, h, x, y)
                win.update_idletasks()
        except Exception:
            pass
        if not cfg["resizable"]:
            win.update_idletasks()
            ww, hh = max(win.winfo_width(), w), max(win.winfo_height(), h)
            win.minsize(ww, hh)
            win.maxsize(ww, hh)
        if focus is not None:
            try:
                focus.focus_set()
            except Exception:
                pass
        elif getattr(win, "_ok_btn", None) is not None:
            try:
                win._ok_btn.focus_set()
            except Exception:
                pass
        if grab:
            try:
                win.grab_set()
            except Exception:
                pass

    def _btn_tone(self, b, level):
        """换一颗按钮的层级色（主按钮要变成危险色时用，不改尺寸）"""
        g = getattr(b, "_gw", None)
        if not g:
            return b
        g["face"] = self._btn_face(level, None, None, False)
        g["level"] = level
        self._btn_paint(b)
        return b

    def _confirm(self, title, body, ok_text="确定", danger=False, on_ok=None, note=""):
        """自绘确认框：替掉系统 messagebox（Windows 上那是 2005 年的蓝框）。

        危险操作默认焦点落在「取消」——不许 Enter 一路撞过去。
        """
        p = self.px
        win = self._sheet(title, w=420)
        box = tk.Frame(win, bg=PAPER)
        box.pack(fill="both", expand=True, padx=p(22), pady=(p(24), 0))
        # 标题栏已经写了这件事，窗内不再复述一遍；正文直接用主字号，读起来才是"一句话问清"
        tk.Label(box, text=body, font=self.f_ui_s, fg=INK, bg=PAPER, anchor="w",
                 justify="left", wraplength=p(360)).pack(fill="x")
        if note:
            tk.Label(box, text=note, font=self.f_ui_xs, fg=FAINT, bg=PAPER, anchor="w",
                     justify="left", wraplength=p(360)).pack(fill="x", pady=(p(4), 0))

        def go():
            win.destroy()
            if on_ok:
                on_ok()

        self._sheet_foot(win, None, ok_text=ok_text, on_ok=go, cancel_text="取消")
        if danger:
            self._btn_tone(win._ok_btn, "danger")
        self._sheet_done(win, grab=True,
                         focus=win._cancel_btn if danger else win._ok_btn)
        return win

    def _menu(self, parent):
        """下拉菜单统一外观（Windows 菜单栏那条由系统画，改不了，见已知限制）"""
        return tk.Menu(parent, tearoff=0, font=self.f_ui_s, bg=PANEL, fg=INK,
                       activebackground=SEL_BG, activeforeground=INK,
                       bd=0, relief="flat", activeborderwidth=0)

    def _init_fonts(self):
        fams = set(tkfont.families())
        ui = "微软雅黑"
        for cand in ("思源黑体 Medium", "思源黑体", "微软雅黑", "Microsoft YaHei", "黑体", "SimHei"):
            if cand in fams:
                ui = cand
                break
        song = "宋体" if "宋体" in fams else ("SimSun" if "SimSun" in fams else ui)
        kai = "楷体" if "楷体" in fams else song
        self.ui_family = ui
        # 界面字号只跑这五档（11/12/13/14/16），与文档字号（三号 16 磅等）互不影响
        self.f_ui = (ui, T.TYPE["t12"])
        self.f_ui_s = (ui, T.TYPE["t12"])
        self.f_ui_xs = (ui, T.TYPE["t11"])
        self.f_ui_b = (ui, T.TYPE["t14"], "bold")
        self.f_ui_bs = (ui, T.TYPE["t12"], "bold")   # 按钮/分段控件选中态
        self.f_song_xl = (song, 25, "bold")
        self.f_song = (song, T.TYPE["t14"])
        self.f_song_s = (song, T.TYPE["t12"])
        self.f_kai_s = (kai, T.TYPE["t11"])
        self.tk_ui_s = tkfont.Font(family=ui, size=T.TYPE["t12"])
        self.tk_ui_xs = tkfont.Font(family=ui, size=T.TYPE["t11"])
        self.tk_ui_sb = tkfont.Font(family=ui, size=T.TYPE["t12"], weight="bold")
        self.tk_song = tkfont.Font(family=song, size=T.TYPE["t14"])

    # ---------------------------------------------------------------- 布局
    def _build_menu(self):
        """菜单栏：文件 / 排版 / 编辑 / 设置 / 帮助，每项保留快捷键。
        菜单文字不设 underline，避免名称下方出现系统助记下划线。"""
        # 菜单里只放「能点得动的事」，不做装饰性的分组标题。
        # 菜单是系统画的，字号默认跟界面差一档，看着像别的软件贴上来的一条。
        # 这里同时定「条」和「项」两处字号：只设 *Menu.font 时，级联出来的子菜单
        # 仍会用系统默认值——上一版就是这个毛病，主菜单对了、下拉里又小回去。
        try:
            f = tkfont.Font(font=self.f_ui_s)
            fam, sz = f.actual("family"), abs(int(f.actual("size")))
            self.root.option_add("*Menu.font", "{%s} %d" % (fam, sz))
            self.root.option_add("*Tearoff.font", "{%s} %d" % (fam, sz))
            self._menu_font = (fam, sz)
        except Exception:
            self._menu_font = ("Microsoft YaHei UI", 10)

        def _menu(parent):
            m = tk.Menu(parent, tearoff=0)
            try:
                m.configure(font="{%s} %d" % self._menu_font)
            except Exception:
                pass
            return m

        bar = tk.Menu(self.root)
        try:
            bar.configure(font="{%s} %d" % self._menu_font)
        except Exception:
            pass
        self.root.configure(menu=bar)

        # 菜单项一律不带省略号：省略号在 Windows 里表示「后面还有一步」，
        # 这里每一项都是当场执行，写成「打开文件…」等于骗用户再点一次。
        m_file = _menu(bar)
        m_file.add_command(label="打开文件", accelerator="Ctrl+O",
                           command=self.add_files)
        m_file.add_command(label="添加文件夹", accelerator="Ctrl+Shift+O",
                           command=self.add_folder)
        m_file.add_separator()
        m_file.add_command(label="打开输出文件夹", command=self._open_out)
        m_file.add_command(label="清空列表", command=self.clear_files)
        m_file.add_separator()
        m_file.add_command(label="退出", accelerator="Alt+F4",
                           command=self.root.destroy)
        bar.add_cascade(label="文件", menu=m_file)

        m_do = _menu(bar)
        m_do.add_command(label="开始排版", accelerator="F5",
                         command=self.start)
        m_do.add_command(label="格式校验", accelerator="F6",
                         command=self._check_best)
        m_do.add_separator()
        m_do.add_command(label="字体检查", accelerator="F7",
                         command=self.open_font_panel)
        m_do.add_command(label="排版规则", accelerator="Ctrl+R",
                         command=self.open_rules)
        bar.add_cascade(label="排版", menu=m_do)
        self.menu_do = m_do

        def _sync_do_menu():
            # 空列表时「开始排版」是灰的：菜单里能点的每一项都得真能点，
            # 点了只弹一句「先加文件」的菜单项，比直接灰掉更让人恼火。
            try:
                m_do.entryconfigure(0, state="normal" if self.files else "disabled")
            except Exception:
                pass
        try:
            m_do.configure(postcommand=_sync_do_menu)
        except Exception:
            pass

        # 编辑组只有一件能点的事：撤销参数（v8 新增 20 步）。不设「重做」——
        # 参数来回改是常态，重做栈会把"我刚改了哪个"搞乱。
        m_edit = _menu(bar)
        m_edit.add_command(label="撤销参数改动", accelerator="Ctrl+Z",
                           command=lambda: self.undo_style())
        bar.add_cascade(label="编辑", menu=m_edit)

        # 「视图」改名「设置」：这一组里能干的只有设置窗，叫「视图」名不副实。
        # 「显示日志」原来是这里的第二项，现在并进设置窗（同一个开关，只留一个入口）。
        m_set = _menu(bar)
        m_set.add_command(label="偏好设置", accelerator="Ctrl+,",
                          command=self.open_settings)
        bar.add_cascade(label="设置", menu=m_set)

        m_help = _menu(bar)
        m_help.add_command(label="用户手册", accelerator="F1",
                           command=self.open_manual)
        # 迭代11：「检查更新」紧跟「用户手册」下面；迭代12 去掉菜单名末尾省略号
        m_help.add_command(label="检查更新", command=self.check_updates)
        m_help.add_separator()
        m_help.add_command(label="关于文稿台", command=self.open_about)
        m_help.add_command(label="导出诊断包", command=self.export_diag)
        bar.add_cascade(label="帮助", menu=m_help)

        # 快捷键只在主窗生效：弹窗自己会在 <Escape> 上退，别让 Ctrl+O 在弹窗里也弹文件框
        for seq, fn in (("<Control-o>", self.add_files),
                        ("<Control-O>", self.add_folder),
                        ("<F5>", self.start),
                        ("<F6>", self._check_best),
                        ("<F7>", self.open_font_panel),
                        ("<Control-r>", self.open_rules),
                        ("<Control-comma>", self.open_settings),
                        ("<F1>", self.open_manual),
                        ("<Control-l>", self._toggle_log)):
            self.root.bind(seq, lambda e, f=fn: (f(), "break")[1])

    def _check_best(self):
        """F6：选中了就校验那一份，没选就校验列表里第一份已排的"""
        sel = getattr(self, "sel_idx", -1)
        if sel is None or sel < 0:
            sel = None
            for i, f in enumerate(self.files):
                if f.get("out"):
                    sel = i
                    break
        if sel is None:
            why = "还没有可校验的稿子：先按 F5 排一份" if self.files else "列表还是空的：先拖一份稿子进来"
            # 只写日志等于没反馈：抽屉默认是收起的，用户按 F6 会觉得键坏了
            self._notify(why, "dim")
            self._log(why, "dim")
            return
        self._check_one(sel)

    def open_manual(self):
        """帮助 → 用户手册 / F1：在软件内部开一张二级界面直接读手册。

        迭代9 之前这里是「系统浏览器打开本地网页」，还得靠在线链接看；
        现在手册 HTML 由 gw_manual 解析成 Tk 图文窗（14 章 + 10 张真实截图
        全部内嵌），断网、不装浏览器也能在工具里看，不需要任何在线链接。
        """
        win = getattr(self, "manual_win", None)
        if win is not None and win.winfo_exists():
            try:
                win.deiconify()
                win.lift()
                win.focus_set()
            except Exception:
                pass
            return win
        p = manual_file()
        if not p:
            self._notify("没找到用户手册文件", "err")
            self._log("用户手册缺失：手册/%s" % MANUAL_NAME, "err")
            return None
        win = self._sheet("用户手册", 1120, 760, resizable=True)
        # 迭代10：手册是独立阅读窗，不该是从属小窗——从属窗在 Windows 上
        # 会丢掉系统标题栏的最小化/最大化按钮；清掉 transient 后标题栏三颗按钮齐全。
        try:
            win.transient("")
        except Exception:
            pass
        self.manual_win = win
        try:
            MAN.build(self, win, p, self.manual_show)
        except Exception as ex:
            self._log("内置手册渲染失败：%s" % ex, "err")
            self._notify("手册打不开：%s" % ex, "err")
            self.close_manual()
            return None
        win.protocol("WM_DELETE_WINDOW", self.close_manual)
        win.bind("<Escape>", lambda e: self.close_manual())
        win.bind("<F11>", lambda e: (getattr(win, "_manual_zoom", lambda: None)(), "break")[1])
        self._sheet_done(win, grab=False)
        # 阅读窗比设置窗宽一档：左侧目录固定 188px，右侧正文与截图随宽度自适应
        try:
            sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
            w, h = min(1120, sw - 60), min(760, sh - 100)
            x = max(0, (sw - w) // 2)
            y = max(0, (sh - h) // 3)
            fit_size(win, w, h, x, y)
            win.minsize(self.px(760), self.px(560))
        except Exception:
            pass
        # 标题栏恢复三颗按钮后，最大化走系统默认；头部按钮与 F11 也能切换
        self._log("用户手册已在软件内打开")
        return win

    def close_manual(self):
        win = getattr(self, "manual_win", None)
        self.manual_win = None
        if win is not None and win.winfo_exists():
            try:
                win.destroy()
            except Exception:
                pass

    def _usage_seen(self):
        """有没有使用记录：关窗必写设置文件，所以配置存在 = 用过一次；
        再退一步看排版历史/最近文件，防止只删了配置但确实用过。"""
        try:
            if os.path.isfile(_settings_file()):
                return True
        except Exception:
            pass
        try:
            with open(_settings_file(), "r", encoding="utf-8") as f:
                if (json.load(f) or {}).get("recent"):
                    return True
        except Exception:
            pass
        try:
            d = P.jobs_dir()
            if d and os.path.isdir(d) and os.listdir(d):
                return True
        except Exception:
            pass
        return False

    def _maybe_show_manual(self):
        """启动时自动展示用户手册：

        - 首次打开（没有任何使用记录：没有设置文件、排版历史等）：自动展示一次
          手册方便新用户上手，但「启动时显示用户手册」保持不勾选（不替用户打开
          偏好），并立刻落盘设置标记已用过，下次启动不再自动弹出。
        - 之后启动：仅在「设置 → 主题」或手册页脚勾选了「启动时显示用户手册」
          时才自动打开。随时可按 F1 或从帮助菜单打开。
        """
        if globals().get("DISABLE_MANUAL_AUTO"):
            return
        pref = bool(getattr(self, "manual_show", None) and self.manual_show.get())
        if not pref:
            try:
                seen = self._usage_seen()
            except Exception:
                seen = True
            if seen or getattr(self, "_manual_intro_done", False):
                return
            # 首次打开：展示一次手册，不勾选「启动时显示用户手册」；
            # 立刻保存设置（写入 manual_show=False），避免非正常退出后反复弹出。
            self._manual_intro_done = True
            try:
                self.save_settings()
            except Exception:
                pass
        try:
            self.root.after(500, self.open_manual)
        except Exception:
            pass

    def _about(self):
        self.open_about()

    def open_about(self):
        """帮助 → 关于文稿台：只弹「关于」，不再整扇设置窗端出来。

        旧实现是先开设置再切到「关于」页，用户点「关于」却看见一个带左菜单的
        设置窗，像是点错了地方。
        """
        win = getattr(self, "about_win", None)
        if win is not None and win.winfo_exists():
            try:
                win.lift()
                win.focus_set()
            except Exception:
                pass
            return win
        win = self._sheet("关于文稿台", 560)
        self.about_win = win
        body = tk.Frame(win, bg=PANEL)
        body.pack(fill="both", expand=True, padx=self.sp("s5"),
                  pady=(self.sp("s4"), self.sp("s4")))
        try:
            self._build_settings_about(body)
        except Exception as exc:
            self._log("关于页绘制失败：%s" % exc, "err")
        self._sheet_foot(win, body, cancel_text="关闭")

        def _bye(e=None):
            self.about_win = None
            try:
                win.destroy()
            except Exception:
                pass
        win.protocol("WM_DELETE_WINDOW", _bye)
        self._sheet_done(win)
        return win

    def _build(self):
        self._build_menu()
        head = tk.Frame(self.root, bg=PAPER)
        head.pack(fill="x", padx=self.px(28), pady=(self.sp("s4"), 0))
        self.head = head
        tk.Label(head, text="文稿台", font=self.f_song_xl, fg=INK, bg=PAPER).pack(side="left")
        tag = tk.Frame(head, bg=PAPER)
        tag.pack(side="left", padx=(self.sp("s3"), 0), pady=(self.px(9), 0))
        # 副标题与标准号并排：同一款字、同一粗细、同一个灰阶，读起来是一句话的两个短语。
        # 楷体的汉字是实心笔画、拉丁数字却是细衬线，同字号并排看着「一重一轻」，
        # 所以这一对统一加粗：汉字与数字的笔画重量这才对得上。
        self.f_tag = (self.f_kai_s[0], T.TYPE["t11"], "bold")
        # 标准号是合规信息，不占标题栏黄金位置；它属于「关于」
        tk.Label(tag, text="公文排版", font=self.f_tag, fg=MUTED, bg=PAPER).pack(side="left")

        # 右上角不再挂「设置」：顶部菜单里已经有「设置」这一组，
        # 同一个入口在一屏里出现两次，第一件事就是让人怀疑哪个才是真的。
        self.settings_btn = None

        # 窗口窄到放不下三栏时，左栏收起来，这里冒出一个「文件 n ›」把它叫回来
        self.left_btn = tk.Label(head, text="", font=self.f_ui_xs, fg=SEAL, bg=PAPER,
                                 cursor="hand2", padx=self.px(6), pady=self.px(2))
        self.left_btn.bind("<Button-1>", lambda e: self._toggle_left())
        Tooltip(self.left_btn, "展开待排文件列表", self)

        self.headline = tk.Frame(self.root, bg=SEAL, height=self.px(2))
        self.headline.pack(fill="x", padx=self.px(28), pady=(self.sp("s3"), 0))

        # 字体降级黄条：缺标准字体时常驻一条，写清缺哪几款、各自落到什么字。
        # 建在这里（body 之前）是为了让 pack 顺序天然在正文上方；字体齐备时整条不 pack。
        self.fontbar_off = False
        self.fontbar = tk.Frame(self.root, bg=PAPER)
        edge = tk.Frame(self.fontbar, bg=WARN, width=self.px(3))
        edge.pack(side="left", fill="y")
        fb = tk.Frame(self.fontbar, bg=PAPER)
        fb.pack(fill="x", padx=self.sp("s3"), pady=self.px(7))
        self.fontbar_text = tk.Label(fb, text="", font=self.f_ui_xs, fg=MUTED,
                                     bg=PAPER, anchor="w", justify="left")
        self.fontbar_text.pack(side="left", fill="x", expand=True)
        self.fontbar_close = tk.Label(fb, text="×", font=self.f_ui_s, fg=FAINT,
                                      bg=PAPER, cursor="hand2")
        self.fontbar_close.pack(side="right", padx=(self.sp("s2"), 0))
        self.fontbar_close.bind("<Button-1>", lambda e: self._hide_fontbar())
        self._fontbar_btn = self._button(fb, "装字体", self.open_font_panel,
                                         level="text", size="s")
        self._fontbar_btn.pack(side="right", padx=(self.px(6), 0))

        # 动作条先占位（side=bottom），否则窗口不够高时排在最前的主体会把它挤到屏幕外
        self._build_footer()
        self._build_steps()

        # 四页同格叠放，靠 tkraise 切换。四页互不重排，切页不丢滚动位置。
        body = tk.Frame(self.root, bg=PAPER)
        body.pack(fill="both", expand=True, padx=self.px(28), pady=(self.sp("s4"), 0))
        self.body = body
        body.rowconfigure(0, weight=1)
        body.columnconfigure(0, weight=1)
        self.pages = {}
        for key in ("sel", "style", "prev", "done"):
            pg = tk.Frame(body, bg=PAPER)
            pg.grid(row=0, column=0, sticky="nsew")
            pg.rowconfigure(0, weight=1)
            self.pages[key] = pg

        # 第一步：单栏——上面是入口（有稿后自动压成一条），下面是文件列表。
        # 原来右侧那块「文件 / 结构」页签与这里的列表是同一份内容，两处都在讲
        # 「有哪些稿子」，还把中间挤成一条；v3.6 起第一步只有一个文件区。
        p1 = self.pages["sel"]
        p1.columnconfigure(0, weight=1)
        p1.rowconfigure(1, weight=1)
        self._build_drop(p1)
        self._build_files(p1, col=0, inline=True)

        # 第二步：左边配置（≥560），右边小样定宽 400
        p2 = self.pages["style"]
        p2.columnconfigure(0, weight=1, minsize=self.px(560))
        p2.columnconfigure(1, weight=0, minsize=self.px(400))
        self._build_rules(p2, col=0)
        self._build_sample(p2)

        # 第三步：结构 300 / 预览吃剩余。校验结论不再常驻右栏——
        # 它是「偶尔要看一眼」的东西，占掉 320 宽只会把纸面挤小，
        # 现在收进底栏一句「N 处需改 →」和一个二级窗（格式校验清单）。
        p3 = self.pages["prev"]
        p3.columnconfigure(0, weight=0, minsize=self.px(300))
        p3.columnconfigure(1, weight=1, minsize=self.px(520))
        self._build_struct(p3)
        self._build_preview(p3, col=1)

        # 第四步：完成。导出成功后才到这一页——把"这件事结束了"说清楚，
        # 并给唯一一条出路：回第一步重新开始（列表会清空）。
        self._build_done(self.pages["done"])

        self.show_step(0)
        self.switch_tab("format")
        self._refresh_fontbar()
        self.root.bind("<Control-o>", lambda e: self.add_files())
        self.root.bind("<Control-O>", lambda e: self.add_files())
        self.root.bind("<Control-Return>", lambda e: self.start())
        self.root.bind("<F11>", lambda e: (self.toggle_fullscreen(), "break")[1])
        self.root.bind("<Escape>", self._on_escape)
        self.root.bind("<Alt-Left>", lambda e: self._alt_step(-1))
        self.root.bind("<Alt-Right>", lambda e: self._alt_step(1))
        # Ctrl+Z 撤销参数。文本输入框里让位给框自己（Entry 里 Ctrl+Z 是删字），
        # 其余位置都归文稿台。
        self._bind_undo_watch()
        self.root.bind("<Control-z>", self._on_undo_key)
        self.root.bind("<Control-Z>", self._on_undo_key)

        # 尺寸变了才判断降级，拖动时不要每像素算一次
        self._layout_job = None
        self.root.bind("<Configure>", self._on_root_size, add="+")

        # 滚轮：全窗口只挂一次，按指针下的控件找最近的「可滚区」（见 _wheel_router）
        for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self.root.bind_all(seq, self._wheel_router, add="+")

    # ---------------------------------------------------------------- 滚轮派发
    def _wheel_router(self, event):
        """把滚轮派发给指针下面那个可滚区（左栏文件列表、右栏各页）。

        原来 <MouseWheel> 只绑在两个 canvas 上：鼠标停在输入框、下拉框、勾选框
        或者最近文件那一行上就滚不动。这里按坐标找控件，再沿 master 链往上找
        带 _gw_handler 标记的 canvas —— 控件在最里层，滚的仍然是它所在的那一页。
        """
        cands = []
        try:
            w = self.root.winfo_containing(event.x_root, event.y_root)
            if w is not None:
                cands.append(w)
        except Exception:
            pass
        cands.append(getattr(event, "widget", None))
        for start in cands:
            w = start
            while w is not None:
                h = getattr(w, "_gw_handler", None)
                if h is not None:
                    try:
                        h(event)
                    except Exception:
                        pass
                    return "break"
                w = getattr(w, "master", None)
        return None

    # ---------------------------------------------------------------- 降级
    def _on_root_size(self, event=None):
        if event is not None and event.widget is not self.root:
            return
        try:
            if self._layout_job:
                self.root.after_cancel(self._layout_job)
        except Exception:
            pass
        try:
            self._layout_job = self.root.after(90, self._apply_layout)
        except Exception:
            pass

    def _apply_layout(self):
        """窄屏 / 矮屏降级。只挪栏位与留白，不动控件尺寸与字号。"""
        self._layout_job = None
        try:
            w, h = self.root.winfo_width(), self.root.winfo_height()
        except Exception:
            return
        # 还没摆好、被最小化或正在重建时尺寸会读到 1，这时候判断降级会把界面拆散
        if w < 200 or h < 200:
            try:
                self._layout_job = self.root.after(160, self._apply_layout)
            except Exception:
                pass
            return
        narrow = w < self.px(T.BREAK["left"])
        short = h < self.px(T.BREAK["short"])
        if getattr(self, "fs", False):
            return      # 全屏预览时版面由 toggle_fullscreen 接管，不按窄/矮屏再降级
        if narrow != getattr(self, "_narrow", None):
            self._narrow = narrow
            # 变窄自动收；变宽自动放（手动点开/收起只在本档内有效）
            self._sync_left(not narrow, auto=True)
        if short != getattr(self, "_short", None):
            self._short = short
            self._sync_short(short)
        # 窄屏只收第三步的结构栏：校验结论已改成二级窗，这里不再有第三列要收。
        # （v3.7 之前这段还在 `self.verdict_panel.grid_remove()`，而面板已删成 None，
        #   AttributeError 被 except 吞掉 → 整个降级逻辑一次都没跑成，这才是「布局乱」的根。）
        try:
            p3 = self.pages["prev"]
            if narrow or getattr(self, "struct_collapsed", False):
                self.struct_panel.grid_remove()
                p3.columnconfigure(0, minsize=0)
                p3.columnconfigure(1, minsize=self.px(360))
            else:
                self.struct_panel.grid(row=0, column=0, sticky="nsew",
                                       padx=(0, self.sp("s4")))
                p3.columnconfigure(0, minsize=self.px(300))
                p3.columnconfigure(1, minsize=self.px(520))
        except Exception:
            pass

    def toggle_fullscreen(self, on=None):
        """全屏预览：F11 切换，Esc 退出。窗口真全屏，同时藏掉左右栏与底栏，只留纸张"""
        want = (not getattr(self, "fs", False)) if on is None else bool(on)
        if want == getattr(self, "fs", False):
            return
        self.fs = want
        try:
            if want:
                self._geom_before_fs = (self.root.winfo_width(), self.root.winfo_height(),
                                        self.root.winfo_x(), self.root.winfo_y())
                self._left_before_fs = getattr(self, "left_open", True)
                self.root.attributes("-fullscreen", True)
            else:
                self.root.attributes("-fullscreen", False)
                g = getattr(self, "_geom_before_fs", None)
                if g:
                    fit_size(self.root, g[0], g[1], g[2], g[3])
        except Exception:
            pass
        p = self.px
        try:
            if want:
                if getattr(self, "drawer_open", False):
                    self.drawer.pack_forget()
                self.head.pack_forget()
                self.headline.pack_forget()
                self.foot.pack_forget()
                self.body.pack_configure(padx=0, pady=0)
                self.left_box.grid_remove()
                self.panel.grid_remove()
                # 全屏只留纸：节点条与第三步左栏（文档/结构）都收起来，
                # 否则窗口是最大化了，纸还是被夹在中间一条（v3.6 的观感正是如此）
                try:
                    self.step_wrap.pack_forget()
                    self.struct_panel.grid_remove()
                    self.pages["prev"].columnconfigure(0, minsize=0)
                except Exception:
                    pass
                self.body.columnconfigure(0, minsize=0)
                self.body.columnconfigure(2, minsize=0)
                self.pv.grid_configure(padx=0, pady=0)
                self.pv.set_solo(True)
            else:
                self.body.pack_configure(padx=self.px(28), pady=(self.sp("s4"), 0))
                self.pv.grid_configure(padx=(0, self.sp("s4")))
                self.pv.set_solo(False)
                # 顶栏 / 红线 / 节点条按「从上到下」重新 pack：pack(before=body) 是把控件
                # 插到 body 前面，先插的在最上面，所以顺序照视觉顺序给。
                # 间距必须与 _build / _build_steps / _build_footer 里建的时候一字不差，
                # 差 7px 都会让退出全屏后的版面整体错位（probe6 用几何 diff 卡的这一条）。
                self.head.pack(fill="x", padx=self.px(28), pady=(self.sp("s4"), 0),
                               before=self.body)
                self.headline.pack(fill="x", padx=self.px(28), pady=(self.sp("s3"), 0),
                                   before=self.body)
                self.step_wrap.pack(fill="x", padx=self.px(28), pady=(self.sp("s4"), 0),
                                    before=self.body)
                self.foot.pack(side="bottom", fill="x", padx=self.px(28),
                               pady=(self.px(9), self.px(9))
                               if getattr(self, "_short_screen", False)
                               else (self.sp("s3"), self.sp("s4")), before=self.body)
                # 全屏时藏了两样东西，这里各自归位：第一步的文件列表回到 p1 第 1 行，
                # 第二步的「排版设置」回到 p2 第 0 列。body 第 0 列就是整页本身，
                # 别再给 body 加列宽，否则会凭空多出一列把页面挤窄
                # （v3.7「退出全屏后布局乱」的真正原因）。
                try:
                    self.left_box.grid(row=1, column=0, sticky="nsew")
                except Exception:
                    pass
                self.panel.grid(row=0, column=0, sticky="nsew")
                self.pv.grid_configure(padx=(0, self.sp("s4")))
                self.body.columnconfigure(2, minsize=0)
                self.left_open = True
                self.left_btn.pack_forget()
                if getattr(self, "drawer_open", False):
                    self.drawer.pack(side="bottom", fill="x", padx=p(28),
                                     pady=(0, p(9)), before=self.foot)
        except Exception:
            pass
        try:
            if want:
                # 全屏只该看纸：三页是叠着放的，不提第三步那页上来，看到的就是第 1 步的拖放框
                self.pages["prev"].tkraise()
                self._refresh_struct()
                self._refresh_verdict()
            else:
                self.show_step(self.wiz.step)
        except Exception:
            pass
        try:
            self.pv.fs_btn.configure(text="还原" if want else "全屏")
        except Exception:
            pass
        self._log("已全屏预览，F11 或 Esc 退出" if want else "已退出全屏", "dim")
        try:
            self.root.after(90, self._apply_layout)
        except Exception:
            pass

    def set_preview_engine(self, key=None):
        """预览画法：paint（内置渲染）/ auto / word / wps。换完把当前稿子重画一次"""
        if key is None:
            # 「输出」页在设置窗里，没开过设置窗时这些控件还不存在，退回当前偏好
            box = getattr(self, "preview_box", None)
            key = (dict(getattr(self, "preview_choices", [])).get(box.get(), "auto")
                   if box is not None else getattr(self, "engine_pref", "auto"))
        self.engine_pref = key
        self.engine_user = True          # 手动选过就照选，升级不再按新默认改写
        PV.set_engine(key)
        # 用户手动换过预览方式，就允许自动降级再试一次
        try:
            self.pv._fell_back = False
        except Exception:
            pass
        self.save_settings()
        name = {"paint": "内置渲染", "auto": "自动（WPS 优先）",
                "word": "Word", "wps": "WPS"}.get(key, key)
        self._log("预览改用：%s" % name, "dim")
        self._refresh_preview_hint()
        try:
            path, label, kind = self.pv.col_path, self.pv._name_full, getattr(self.pv, "kind", "原稿")
            if path:
                self.pv.col_path = ""
                self.pv.show(path, label, kind)
        except Exception:
            pass

    def _refresh_preview_hint(self):
        """选择器下面那句小字：只在确实要提醒时说一句（自绘时字形是近似的）。

        迭代18：没提示就不占行——空标签挂在「预览用」下方纯属留白，已去掉。
        """
        lbl = getattr(self, "preview_hint", None)
        if lbl is None:
            return
        how, why = PV.mode()
        text = (why or "内置渲染，字形略有出入") if how == "paint" else ""
        try:
            lbl.configure(text=text, fg=FAINT)
            if text:
                lbl.pack(fill="x", pady=(self.px(7), 0), padx=self.sp("s4"))
            else:
                lbl.pack_forget()
        except Exception:
            pass

    def _on_escape(self, _e=None):
        if getattr(self, "fs", False):
            self.toggle_fullscreen(False)
            return "break"
        return None

    def _toggle_left(self):
        want = not getattr(self, "left_open", True)
        if want:
            # 窄窗里手动叫回左栏，三栏放不下就会挤扁预览，所以顺手把窗口撑到够宽
            try:
                need = self.px(T.BREAK["left"])
                if self.root.winfo_width() < need:
                    sw = self.root.winfo_screenwidth()
                    self.root.geometry("%dx%d" % (min(need, sw - self.sp("s5")),
                                                  self.root.winfo_height()))
            except Exception:
                pass
        self._sync_left(want, auto=False)

    def _sync_left(self, open_, auto=False):
        """第一步改成单栏后，文件列表就是主栏，不再有「收起左栏」这件事。

        保留这个入口只为兼容旧调用（窄屏判断、全屏切换），一律当作"始终展开"，
        否则窄屏时会把唯一的主栏收掉，第一步只剩一个拖放框。
        """
        self.left_open = True
        self._left_manual = False
        try:
            self.left_btn.pack_forget()
        except Exception:
            pass

    def _log_rows(self):
        """日志抽屉的行数：矮屏 3 行，正常 4 行（两处判断走同一个数，免得各说各话）"""
        return 3 if getattr(self, "_short", False) else 4

    def _sync_short(self, short):
        """矮屏：底栏留白收紧、预览页脚让位、日志抽屉降成 4 行"""
        try:
            self.foot.pack_configure(pady=(self.px(6), self.px(6)) if short
                                     else (self.sp("s3"), self.sp("s4")))
        except Exception:
            pass
        try:
            if short:
                self.pv.foot.pack_forget()
            else:
                self.pv.foot.pack(fill="x", pady=(self.px(7), 0))
        except Exception:
            pass
        try:
            self.log.configure(height=self._log_rows())
        except Exception:
            pass

    def _build_files(self, parent, col=0, width=250, inline=False):
        # 单栏模式（第一步）：不设宽度、关掉分段控件，列表直接铺满主区
        box = tk.Frame(parent, bg=PAPER,
                       width=None if inline else self.px(width))
        if inline:
            box.grid(row=1, column=0, sticky="nsew", pady=(0, 0))
        else:
            box.grid(row=0, column=col, sticky="nsew",
                     padx=(0 if col == 0 else self.sp("s4"), 0))
        if not inline:
            box.grid_propagate(False)
        box.rowconfigure(4, weight=1)
        box.columnconfigure(0, weight=1)
        self.inline_list = bool(inline)
        self.left_box = box
        self.left_open = True
        self.view = {"top": "files", "side": "format"}

        # 文件 / 结构 两个视图的分段控件只在「独立左栏」时代存在；
        # 第一步改成单栏后不再画它（结构视图在第三步左栏，不在这一页）。
        self.left_seg = None
        self.left_cells = {}
        if not inline:
            self.left_seg, self.left_cells = self._seg_ctl(
                box, (("files", "文件"), ("struct", "结构")), self._left_tab, bucket="sm")
            self.left_seg.grid(row=0, column=0, sticky="ew")
            self._seg_paint(self.left_cells, "files")

        bar = tk.Frame(box, bg=PAPER)
        self.count_bar = bar
        bar.grid(row=1, column=0, sticky="ew", pady=(self.sp("s2"), 0))
        self.count_label = tk.Label(bar, text="待排文件 0", font=self.f_ui_b, fg=INK, bg=PAPER)
        self.count_label.pack(side="left")
        # 同一行右侧的提示位：文件页留空（空列表里已经把话说完了），只有结构页用它
        self.hint_label = tk.Label(bar, text="", font=self.f_ui_xs, fg=FAINT, bg=PAPER)
        self.hint_label.pack(side="right", pady=(self.px(3), 0))

        self.bar_canvas = tk.Canvas(box, height=self.px(3 if not inline else 1),
                                    bg=PAPER, highlightthickness=0, bd=0)
        self.bar_canvas.grid(row=2, column=0, sticky="ew", pady=(self.px(7), self.sp("s1")))
        self.bar_fill = self.bar_canvas.create_rectangle(
            0, 0, 0, self.px(3 if not inline else 1),
            fill=SEAL if not inline else HAIR, outline="")

        # 结构页的搜索行：只在「结构」视图出现，不占文件卡片的地方
        self.search_row = tk.Frame(box, bg=PAPER)
        self.search_row.grid(row=3, column=0, sticky="ew", pady=(0, self.px(6)))
        self.search_entry = self._entry(self.search_row, self.search_var, 14)
        self.search_entry.pack(side="left", fill="x", expand=True)
        # 搜索框右侧只有一个 ×（14px 图标位），不再占一颗「清除」按钮
        self.search_clear = tk.Label(self.search_row, text="×", font=self.f_ui_s, fg=FAINT,
                                     bg=PAPER, cursor="hand2")
        self.search_clear.pack(side="left", padx=(self.px(4), self.px(2)))
        self.search_clear.bind("<Button-1>", lambda e: self._clear_search())
        self.search_row.grid_remove()
        try:
            self.search_var.trace_add("write", self._on_search)
        except Exception:
            pass

        # 单栏模式下不套卡片：整页就是列表，省掉一圈边框与里面那层白底，
        # 也就没有「一大块空盒子」的观感（v3.6 截图里那块 557 高的白框）
        shell = tk.Frame(box, bg=LINE if not inline else PAPER)
        shell.grid(row=4, column=0, sticky="nsew")
        self.shell = shell
        self._dock_box = box          # 空态要把第 4 行的 weight 收回（见 _dock_weight）
        # 文件一多就得能看见「还能往下滚」：右侧挂一根自绘滚动条，与右栏 tab 内容同一种
        self.canvas = tk.Canvas(shell, bg=PANEL if not inline else PAPER,
                                highlightthickness=0, bd=0)
        self.list_bar = UI.ThinBar(shell, command=self.canvas.yview, orient="vertical",
                                   pal=self._pal(), px=self.px, grow=False,
                                   bg=PANEL if not inline else PAPER)
        self.list_bar.pack(side="right", fill="y", padx=(0, 1), pady=1)
        self.canvas.pack(side="left", fill="both", expand=True,
                         padx=(0 if inline else 1), pady=(0 if inline else 1))
        self.inner = tk.Frame(self.canvas, bg=PANEL if not inline else PAPER)
        self.win = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.inner.bind("<Configure>",
                        lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>",
                         lambda e: self.canvas.itemconfigure(self.win, width=e.width))
        self.canvas.configure(yscrollcommand=self.list_bar.set)
        self.canvas._gw_handler = self._on_wheel

        # 动作收成「一颗主按钮 + 一个更多」：加进来是第一件事，
        # 收拾列表与看结果都是低频，进菜单（同一动作在顶部菜单里也有，就近给一份）。
        ops = tk.Frame(box, bg=PAPER)
        ops.grid(row=5, column=0, sticky="ew", pady=(self.px(9), 0))
        self.ops = ops
        ops.columnconfigure(0, weight=1)
        if not inline:
            self._button(ops, "添加文件", self.add_files, level="secondary", size="m",
                         surface=PAPER).grid(row=0, column=0, sticky="ew")
        # 单栏模式下「添加文件」已经在上面那条入口里，这里只留「更多」，
        # 免得同一屏出现两颗一模一样的按钮（v3.5 之前正是两颗）。
        self.more_menu = self._menu(ops)
        self.more_menu.add_command(label="添加文件夹", command=self.add_folder)
        self.more_menu.add_separator()
        self.more_menu.add_command(label="打开输出文件夹", command=self._open_out)
        self.more_menu.add_command(label="重新开始", command=self.reset_all)
        self.more_menu.add_separator()
        self.more_menu.add_command(label="清空列表", command=self.clear_files)
        b = self._button(ops, "更多", None, level="secondary", size="s",
                         surface=PAPER, width=5)
        b.grid(row=0, column=0 if inline else 1,
               sticky="e" if inline else "e", padx=(self.sp("s2"), 0))
        if inline:
            b.grid_configure(sticky="w")
        b.bind("<Button-1>", lambda e: self._popup(self.more_menu, b), add="+")
        b.configure(cursor="hand2")
        Tooltip(b, "加文件夹、打开输出目录、重新开始、清空列表", self)
        if inline:
            ops.grid_remove()   # 单栏时这一行整块不占位：入口与计数行已经把这页说完了
        # 兼容旧引用：输出目录这块不再有独立按钮，状态由 _open_out 自己判断
        self.open_out = None
        self.redo = None

        for w in (self.root, self.canvas, self.inner):
            try:
                w.drop_target_register("DND_Files")
                w.dnd_bind("<<Drop>>", self._on_drop)
                w.dnd_bind("<<DropEnter>>", self._on_drag_in)
                w.dnd_bind("<<DropLeave>>", self._on_drag_out)
            except Exception:
                pass

    def _build_preview(self, parent, col=1):
        self.pv = PreviewPane(parent, self)
        self.pv.grid(row=0, column=col, sticky="nsew", padx=(0, self.sp("s4")))

    # ---------------------------------------------------------------- 文件 / 结构
    def set_view(self, **kw):
        """视图唯一状态源：顶部页签与右栏分段都从这里取，禁止各画各的。
        非法 key 回落默认值并留一条日志——静默清空选中态比报错更难查。"""
        view = self.view
        for k, allowed, default in (("top", ("files", "struct"), "files"),
                                    ("side", ("format", "header"), "format")):
            if k in kw and kw[k] != view[k]:
                if kw[k] in allowed:
                    view[k] = kw[k]
                else:
                    self._log("视图参数无效，已回到默认：%s" % kw[k], "dim")
        self.left_tab, self.tab = view["top"], view["side"]
        if getattr(self, "left_cells", None):
            self._seg_paint(self.left_cells, view["top"])
        try:
            self._seg_paint(self.tab_widgets, view["side"])
        except Exception:
            pass
        try:
            (self.tab_scrolls.get(view["side"]) or self.tab_format).tkraise()
        except Exception:
            pass
        if view["side"] == "format":
            self._parts_toggled()

    def _left_tab(self, key):
        """结构视图已经搬到第三步左栏；这一步起这里只认「文件」，
        留给旧脚本调用时不至于把列表换成空页。"""
        if key != "files":
            return
        self.set_view(top="files")
        self._refresh_rows()

    def _clear_search(self):
        try:
            self.search_var.set("")
        except Exception:
            pass
        self._refresh_rows()

    def _on_search(self, *_a):
        """打字时 250ms 合并一次重绘，避免每敲一个字都重建整列"""
        job = getattr(self, "_search_job", None)
        if job is not None:
            try:
                self.root.after_cancel(job)
            except Exception:
                pass
        self._search_job = self.root.after(250, self._refresh_rows)

    def _cur_file(self):
        idx = getattr(self, "sel_idx", -1)
        if 0 <= idx < len(self.files):
            return self.files[idx]
        return None

    def _ov(self, path=None):
        """取某份稿子的改判表（没有就现建一个空表）"""
        f = self._cur_file()
        path = path or (f["path"] if f else "")
        if not path:
            return {}
        return self.overrides.setdefault(path, {})

    def _fill_struct(self):
        """结构页：按当前规则把这稿子解析一遍，逐段列出「当成什么」"""
        f = self._cur_file()
        if f is None:
            self.count_label.configure(text="结构")
            self.hint_label.configure(text="先选一份稿子")
            tip = tk.Label(self.inner, text="选一份稿子，这里列出\n每一段被判成了什么。",
                           font=self.f_ui_s, fg=FAINT, bg=PANEL, justify="left")
            tip.pack(anchor="w", padx=self.sp("s3"), pady=self.sp("s4"))
            return
        self.hint_label.configure(text="点类型可改判")
        try:
            rows = E.outline(f["path"], self.collect_cfg(), log=lambda *a: None,
                             overrides=self.overrides.get(f["path"]))
        except E.EngineError as exc:
            self.count_label.configure(text="结构")
            tk.Label(self.inner, text=exc.message, font=self.f_ui_s, fg=SEAL, bg=PANEL,
                     wraplength=self.px(210), justify="left").pack(
                anchor="w", padx=self.sp("s3"), pady=self.sp("s3"))
            return
        except Exception as exc:
            self.count_label.configure(text="结构")
            tk.Label(self.inner, text="解析失败：%s" % exc, font=self.f_ui_s, fg=SEAL,
                     bg=PANEL, wraplength=self.px(210), justify="left").pack(
                anchor="w", padx=self.sp("s3"), pady=self.sp("s3"))
            return
        self.struct_rows = rows
        q = (self.search_var.get() or "").strip().lower()
        shown = [r for r in rows if not q or q in (r["text"] or "").lower()]
        fixed = sum(1 for r in rows if r["fixed"])
        self.count_label.configure(
            text="结构 %d 段" % len(rows)
            + ("，改 %d 处" % fixed if fixed else "")
            + ("，筛 %d" % len(shown) if q else ""))
        self.hint_label.configure(text="" if q else "点类型可改判")
        if q and not shown:
            tk.Label(self.inner, text="没有包含“%s”的段落" % self.search_var.get().strip(),
                     font=self.f_ui_s, fg=FAINT, bg=PANEL, justify="left",
                     wraplength=self.px(210)).pack(anchor="w", padx=self.sp("s3"),
                                                   pady=self.sp("s4"))
            return
        for r in shown:
            self._struct_row(r)

    def _struct_row(self, r):
        row = tk.Frame(self.inner, bg=PANEL)
        row.pack(fill="x")
        tk.Frame(row, bg=HAIR, height=1).pack(fill="x")
        body = tk.Frame(row, bg=PANEL)
        body.pack(fill="x", padx=(self.sp("s3"), self.px(9)), pady=(self.px(6), self.px(6)))

        top = tk.Frame(body, bg=PANEL)
        top.pack(fill="x")
        tk.Label(top, text="%d" % (r["i"] + 1), font=self.f_ui_xs, fg=FAINT, bg=PANEL,
                 width=3, anchor="w").pack(side="left")
        chip = self._button(top, "", lambda e=None, i=r["i"]: self._struct_menu(i),
                            level="text", size="s", surface=PANEL)
        self.btn_text(chip, E.OUTLINE_CN.get(r["kind"], r["kind"])
                      + (" · 改" if r["fixed"] else ""))
        self.btn_color(chip, SEAL if r["fixed"] else
                       (MUTED if r["kind"] in ("body",) else INK))
        chip.pack(side="left")
        Tooltip(chip, "点一下换类型；改判只影响排版，不改原文", self)

        txt = r["text"] or "（图片段）"
        sub = tk.Label(body, text=elide_lines(txt, self.tk_ui_xs, self.px(200), 2),
                       font=self.f_ui_xs, fg=MUTED if r["kind"] == "body" else INK,
                       bg=PANEL, anchor="w", justify="left")
        sub.pack(fill="x", padx=(self.px(3), 0), pady=(self.px(2), 0))
        Tooltip(sub, txt[:200], self)

    def _struct_menu(self, i):
        Tooltip.hide_current()      # 菜单弹出前收掉浮层，禁止提示与菜单叠在一起
        f = self._cur_file()
        if f is None:
            return
        cur = self.overrides.get(f["path"], {})
        m = tk.Menu(self.root, tearoff=0, font=self.f_ui_s, bg=PANEL, fg=INK,
                    activebackground=HAIR, activeforeground=INK, bd=0)
        if i in cur:
            m.add_command(label="恢复自动判定",
                          command=lambda: self._set_kind(i, None))
            m.add_separator()
        for k in E.OUTLINE_ORDER:
            if k == "figure":
                continue
            m.add_command(label=E.OUTLINE_CN[k],
                          command=lambda kk=k: self._set_kind(i, kk))
        m.tk_popup(self.root.winfo_pointerx(), self.root.winfo_pointery())

    def _set_kind(self, i, kind):
        """改一段的判法：记进改判表 → 结构页刷新 → 稍后重排一份预览"""
        f = self._cur_file()
        if f is None:
            return
        ov = self.overrides.setdefault(f["path"], {})
        if kind is None:
            ov.pop(i, None)
        else:
            ov[i] = kind
        self._refresh_rows()
        self._refresh_struct()
        self._schedule_struct_preview()

    def _schedule_struct_preview(self):
        """连点几下改判只重排一次：350ms 内的多次改判并成一次"""
        job = getattr(self, "_struct_job", None)
        if job is not None:
            try:
                self.root.after_cancel(job)
            except Exception:
                pass
        self._struct_job = self.root.after(350, self._struct_preview)

    def _struct_preview(self):
        self._struct_job = None
        f = self._cur_file()
        if f is None:
            return
        cfg = self.collect_cfg()
        outdir = os.path.join(P.cache_dir(), "gw_wengao_preview")
        try:
            os.makedirs(outdir, exist_ok=True)
            base = os.path.splitext(os.path.basename(f["path"]))[0]
            dst = os.path.join(outdir, base + "_改判.docx")
            E.format_docx(E.ensure_docx(f["path"], lambda *a: None), dst, cfg, None,
                          lambda *a: None, overrides=self.overrides.get(f["path"]))
        except Exception as exc:
            self._log("改判预览失败：%s" % exc, "err")
            return
        # 同一个目标文件反复覆盖，预览要强制重画（否则 path 没变会被跳过）
        self.pv.col_path = ""
        self.pv.show(dst, os.path.basename(f["path"]), "改判后")

    # ---------------------------------------------------------------- 选中与预览
    def select_file(self, idx):
        if not (0 <= idx < len(self.files)):
            return
        self.sel_idx = idx
        f = self.files[idx]
        out = f.get("out")
        if out and os.path.exists(out):
            self.pv.show(out, os.path.basename(f["path"]), "排版结果")
        else:
            self.pv.show(f["path"], os.path.basename(f["path"]), "原稿")
        self._refresh_rows()

    def open_current(self):
        idx = getattr(self, "sel_idx", -1)
        if not (0 <= idx < len(self.files)):
            return
        f = self.files[idx]
        target = f.get("out") if (f.get("out") and os.path.exists(f["out"])) else f["path"]
        self._safe_open(target)

    def _build_rules(self, parent, col=2):
        panel = tk.Frame(parent, bg=PANEL, highlightbackground=LINE, highlightthickness=1)
        panel.grid(row=0, column=col, sticky="nsew")
        self.panel = panel
        pad = {"padx": self.sp("s4")}
        hrow = tk.Frame(panel, bg=PANEL)
        hrow.pack(fill="x", pady=(self.sp("s3"), self.px(9)), **pad)
        self.hrow = hrow
        tk.Label(hrow, text="排版设置", font=self.f_ui_b, fg=INK, bg=PANEL,
                 anchor="w").pack(side="left")
        self.rule_link = self._button(hrow, "", self.open_rules, level="text",
                                      size="s", surface=PANEL)
        self.rule_link.pack(side="right", pady=(self.sp("s1"), 0))
        # 定宽：这几句状态文案长短不一（「规则：出厂默认 →」比「规则：自定义 →」宽两个字），
        # 不定宽时换一次规则文件，这一行的位置就动一次，几何回归也跟着报假差异。
        try:
            self.rule_link.configure(width=18, anchor="e")
        except Exception:
            pass
        self._paint_rule_link()

        self.seg_frame, self.seg_cells = self._seg_ctl(panel, PRESET_LABELS,
                                                       self.apply_preset)
        self.seg_frame.pack(fill="x", **pad)
        self._paint_seg("gb9704")

        # 两格标签：与上面的标准分段控件同一套（同高、同字体、同选中反馈）。
        # v2.28 后「部件」并进版式、「版记」并进红头；v2.29 又把「输出」搬进设置窗，
        # 面板里只剩「版式 / 红头」两格，一格 176px，字不再换行。
        self.tabs_frame, self.tab_widgets = self._seg_ctl(
            panel, (("format", "版式"), ("header", "红头")),
            self.switch_tab, hover=self._tab_hover)
        self.tabs_frame.pack(fill="x", pady=(self.sp("s3"), self.px(9)), **pad)
        tk.Frame(panel, bg=HAIR, height=1).pack(fill="x", **pad)

        holder = tk.Frame(panel, bg=PANEL)
        holder.pack(fill="both", expand=True)
        holder.rowconfigure(0, weight=1)
        holder.columnconfigure(0, weight=1)
        # 版式页的「更多参数 / 恢复默认 / 字体状态」页脚必须钉在卡片底边，
        # 不能跟着参数一起滚：页脚在滚动区内时，参数一多就被推到可视区外
        # （880 高的窗口上实测页脚 y=692、卡片只有 545，整行都看不见）。
        # 所以版式页多包一层：上滚动、下页脚。红头页没有页脚，仍直接放 holder。
        self.tab_format_box = tk.Frame(holder, bg=PANEL)
        self.tab_format_box.grid(row=0, column=0, sticky="nsew")
        self.tab_format_box.rowconfigure(0, weight=1)
        self.tab_format_box.columnconfigure(0, weight=1)
        self.tab_format = Scroll(self.tab_format_box, PANEL, app=self)
        self.tab_format.grid(row=0, column=0, sticky="nsew")
        self.tab_header = Scroll(holder, PANEL, app=self)
        self.tab_header.grid(row=0, column=0, sticky="nsew")
        self.tab_scrolls = {"format": self.tab_format_box, "header": self.tab_header}
        self._build_format(self.tab_format.inner)     # 正文 / 页面 / 装订线 / 六角括号
        self._build_header(self.tab_header.inner)     # 红头 / 版记
        # 尾巴留一格：滚到底时最后一行说明不贴边
        for _s in (self.tab_format, self.tab_header):
            tk.Frame(_s.inner, bg=PANEL, height=self.sp("s4")).pack(fill="x")
        self.tab_format_box.tkraise()

    def _build_output_page(self, parent):
        """导出：输出选项、预览引擎、数据目录（迭代6：存储区从主题页搬来；迭代9 导航改叫「导出」）。

        控件依赖 self.editor_box / self.preview_box 的方法一个字都不用改
        （`_refresh_preview_hint`、`choose_dir` 等）。
        格式（迭代6）：「标签 + 控件」统一走 `_label_row` 栅格——标签列定宽、
        控件同一起线、下拉等宽；旧版标签框定死高度又关 pack_propagate，行高和
        下拉差一截，两行控件起点对不齐，看着就是格式错乱。
        """
        pad = {"padx": self.sp("s4")}
        p = self.px
        self._section(parent, "输出")

        r1 = tk.Frame(parent, bg=PANEL)
        r1.pack(fill="x", **pad)
        self._check(r1, "同时导出 PDF", self.to_pdf).pack(side="left")
        self._check(r1, "完成后打开目录", self.open_after).pack(side="left", padx=(self.sp("s4"), 0))

        r2 = tk.Frame(parent, bg=PANEL)
        r2.pack(fill="x", pady=(self.px(6), 0), **pad)
        self._check(r2, "指定目录", self.use_custom_dir).pack(side="left")
        self.dir_label = tk.Label(r2, text="数据目录（temp 临时工作稿）", font=self.f_ui_s,
                                  fg=FAINT, bg=PANEL, anchor="w", cursor="hand2")
        self.dir_label.pack(side="left", padx=(self.sp("s3"), 0), fill="x", expand=True)
        self.dir_label.bind("<Button-1>", lambda e: self.choose_dir())
        try:
            self.use_custom_dir.trace_add("write", lambda *a: self._refresh_dir_label())
        except Exception:
            pass

        self.editors = find_editors()
        # 找不到 Word / WPS 时不留一个只有「跟随系统」的空下拉：那等于没得选
        self.editor_choices = [("跟随系统关联", "")]
        if self.editors.get("word"):
            self.editor_choices.append(("Microsoft Word", "word"))
        if self.editors.get("wps"):
            self.editor_choices.append(("WPS Office", "wps"))
        self.editor_box = None
        if len(self.editor_choices) > 1:
            row, cell = self._label_row(parent, "打开结果用")
            row.pack(fill="x", pady=(self.sp("s2"), 0), **pad)
            self.editor_box = self._combo(cell, [c[0] for c in self.editor_choices], 14)
            self.editor_box.set(self.editor_choices[0][0])
            self.editor_box.pack(side="left")

        self._section(parent, "预览")
        row, cell = self._label_row(parent, "预览用")
        row.pack(fill="x", **pad)
        self.preview_choices = [("内置渲染（不用 Office）", "paint"),
                                ("自动（WPS 优先）", "auto")]
        if self.editors.get("word"):
            self.preview_choices.append(("Microsoft Word", "word"))
        if self.editors.get("wps"):
            self.preview_choices.append(("WPS Office", "wps"))
        self.preview_box = self._combo(cell, [c[0] for c in self.preview_choices], 14)
        # 一建出来就按当前偏好显示（默认「自动（WPS 优先）」），不是固定写第一项
        cur = getattr(self, "engine_pref", "auto")
        self.preview_box.set(dict((k, n) for n, k in self.preview_choices).get(
            cur, self.preview_choices[1][0]))
        self.preview_box.pack(side="left")
        self.preview_box.bind("<<ComboboxSelected>>", lambda e: self.set_preview_engine())
        # 两行下拉等宽（迭代6）：GwCombo 宽度自适配最长项，两行宽度会参差；
        # 锁到同一像素宽，右边缘才齐。尺寸要等 Tk 跑过一轮 idle 才量得准——
        # 否则 reqheight 恒为 1，下拉会被压成一条线（实测教训）。
        if self.editor_box is not None:
            try:
                self.root.update_idletasks()
                wpx = max(self.editor_box.winfo_reqwidth(), self.preview_box.winfo_reqwidth())
                hpx = max(self.editor_box.winfo_reqheight(), self.preview_box.winfo_reqheight())
                if hpx < self.px(16):
                    hpx = self.px(28)   # GwCombo 设计高：idle 前 req 不可信，兜底
                for b in (self.editor_box, self.preview_box):
                    b.pack_propagate(False)
                    b.configure(width=wpx, height=hpx)
            except Exception:
                pass
        self.preview_hint = tk.Label(parent, text="", font=self.f_ui_xs,
                                     fg=FAINT, bg=PANEL, anchor="w", justify="left",
                                     wraplength=self.px(386))
        self._refresh_preview_hint()

        # 存储：数据目录可改可迁移。默认在 EXE 旁 data/，按类型分文件夹，
        # 不再散落 %TEMP%（还原卡/清临时目录会把缓存与作业清单一起清没）。
        # 迭代6：从主题页搬来——目录、导出、预览都是"东西往哪放"，一页说清。
        self._section(parent, "存储")
        sbox = tk.Frame(parent, bg=PANEL)
        sbox.pack(fill="x", padx=p(18), pady=(0, p(8)))
        self.storage_lbl = tk.Label(sbox, text=P.data_root(), font=self.f_ui_xs,
                                    fg=MUTED, bg=PANEL, anchor="w", justify="left",
                                    wraplength=p(360))
        self.storage_lbl.pack(fill="x")
        # 迭代8：占用可见 + 一键清理。只清 cache/temp 里的预览与非最终版中间文件，
        # 设置、排版历史、日志都留着（见 P.cleanup_cache）。
        # 迭代18：缓存占用长文案已去掉（质检：文字与留白过多），只留下面的清理按钮。
        srow = tk.Frame(parent, bg=PANEL)
        srow.pack(fill="x", padx=p(18), pady=(0, p(4)))
        # 迭代18：四个按钮样式统一（同一层级 secondary、同一尺寸 s），不再一个红底两个红字
        self._button(srow, "一键清理缓存", self._clean_cache_manual,
                     level="secondary", size="s").pack(side="left")
        self._button(srow, "更改数据目录", self._change_data_root,
                     level="secondary", size="s").pack(side="left", padx=(p(8), 0))
        # 四个按钮塞一行会把后两个挤出窗右缘（迭代8 截图实测），分两行放
        srow2 = tk.Frame(parent, bg=PANEL)
        srow2.pack(fill="x", padx=p(18), pady=(0, p(16)))
        self._button(srow2, "迁移历史数据", self._migrate_data,
                     level="secondary", size="s").pack(side="left")
        self._button(srow2, "恢复默认位置", self._reset_data_root,
                     level="secondary", size="s").pack(side="left", padx=(p(8), 0))

    def _label_row(self, parent, text):
        """「标签 + 控件」一行：标签列定宽（按实测字宽）、控件左接同一起线。

        返回 (行frame, 控件容器)。行高由控件撑、标签在行内垂直居中——
        旧版给标签框定死高度又关 pack_propagate，比下拉矮一截，两行控件
        起点也对不齐（迭代6 报的格式错乱）。
        """
        row = tk.Frame(parent, bg=PANEL)
        row.columnconfigure(1, weight=1)
        # 宽度按「最长的那句标签」实测字宽来定，不猜字符数（Label 的 width
        # 以字符为单位，汉字一格算两个，按字数写会截断）
        try:
            meas = max(self.tk_ui_s.measure(t) for t in ("打开结果用", "预览用"))
            hgt = self.tk_ui_s.metrics("linespace")
        except Exception:
            meas, hgt = self.px(84), self.px(24)
        box = tk.Frame(row, bg=PANEL, width=meas + self.sp("s3"), height=hgt)
        box.grid(row=0, column=0, sticky="w")
        # 盒内标签是 pack 进去的：尺寸传播要用 pack_propagate 拦。
        # 早先只关 grid_propagate 拦不住（那是给 grid 子级用的），标签文本
        # 会把盒撑成各自宽度——两行控件起点就错了 40px（迭代6 报的格式错乱）。
        box.pack_propagate(False)
        box.grid_propagate(False)
        tk.Label(box, text=text, font=self.f_ui_s, fg=MUTED, bg=PANEL,
                 anchor="w").pack(fill="both", expand=True)
        cell = tk.Frame(row, bg=PANEL)
        cell.grid(row=0, column=1, sticky="w")
        return row, cell

    # ---------------------------------------------------------------- 文字样式槽位
    def _init_style_store(self):
        """建 6 个角色的样式槽位；缺的键落默认（与规则出厂一致，保证零漂移）"""
        rev = dict((g, n) for n, g in SIZE_CHOICES)

        def label_for(size):
            return "%s %s" % (rev.get(size, ""), size)

        defaults = {
            "body":  ("仿宋", label_for(16), False, False),
            "title": ("方正小标宋简体", label_for(22), False, False),
            "h1":    ("黑体", label_for(16), False, False),
            "h2":    ("楷体", label_for(16), False, False),
            "h3":    ("仿宋", label_for(16), True, False),
            "h4":    ("仿宋", label_for(16), False, False),
        }
        for key, _label in STYLE_ROLES:
            if key not in self.style_store:
                f, sz, b, i = defaults[key]
                self.style_store[key] = {"font": f, "size": sz, "bold": b, "italic": i}

    def _stash_style(self):
        """把控件上的当前值收回当前角色的槽位"""
        role = getattr(self, "style_role", "body") or "body"
        slot = self.style_store.setdefault(role, {})
        try:
            f = self.font_box.get()
        except Exception:
            f = None
        if f is not None:
            slot["font"] = f
            # 「四级标题」与正文共用 font_body 候选链（规则里没有独立的 font_h4）：
            # 两处字体是同一项，改一个就同步另一个，免得 h4 槽里留着的旧字体把
            # 正文刚选的字体顶回默认（界面选「仿宋_GB2312」，生成却是「仿宋」）。
            if ROLE_CFG.get(role, ("",))[0] == "font_body":
                for _r in ("body", "h4"):
                    self.style_store.setdefault(_r, {})["font"] = f
        try:
            slot["size"] = self.size_box.get()
        except Exception:
            pass
        try:
            slot["bold"] = bool(self.body_bold.get())
            slot["italic"] = bool(self.body_italic.get())
        except Exception:
            pass

    def _sync_style_ui(self):
        """把当前角色槽位的值摊到字体/字号/加粗/斜体控件上"""
        role = getattr(self, "style_role", "body") or "body"
        self._init_style_store()
        slot = self.style_store.get(role) or {}
        try:
            self.font_box.set(slot.get("font") or "仿宋")
            self.size_box.set(slot.get("size") or "三号 16")
            self.body_bold.set(bool(slot.get("bold")))
            self.body_italic.set(bool(slot.get("italic")))
        except Exception:
            pass
        # 提示语跟着角色走：B/I 按钮 tooltip 不会再张冠李戴
        try:
            name = ROLE_LABEL.get(role, "正文")
            if getattr(self, "style_bold_btn", None) is not None:
                self.style_bold_btn._gw["orig"] = "%s 加粗" % name
            if getattr(self, "style_italic_btn", None) is not None:
                self.style_italic_btn._gw["orig"] = "%s 倾斜" % name
        except Exception:
            pass

    def _on_style_role(self, *_a):
        """下拉切换「设置哪个」：先收旧槽，再摊新槽"""
        try:
            label = self.role_box.get()
        except Exception:
            label = "正文"
        inv = dict((v, k) for k, v in STYLE_ROLES)
        self._stash_style()
        self.style_role = inv.get(label, "body")
        self._sync_style_ui()

    def _styles_from_cfg(self, cfg):
        """从一份 cfg 把 6 个角色的样式摊进 style_store（撤销/回填用）"""
        rev = dict((g, n) for n, g in SIZE_CHOICES)

        def label_for(size):
            if size is None or size == "":
                return None
            return "%s %s" % (rev.get(size, ""), size)

        for key, _label in STYLE_ROLES:
            fk, sk, bk, ik = ROLE_CFG[key]
            fonts = list(cfg.get(fk) or [])
            slot = self.style_store.setdefault(key, {})
            if fonts:
                slot["font"] = fonts[0]
            lab = label_for(cfg.get(sk))
            if lab:
                slot["size"] = lab
            # h3 加粗默认 True，其余默认 False；cfg 里缺键时按此回落
            default_bold = (key == "h3")
            slot["bold"] = bool(cfg.get(bk, default_bold)) if bk in cfg else default_bold
            slot["italic"] = bool(cfg.get(ik))

    def _styles_to_cfg(self, cfg, base):
        """把 6 个角色的样式写进 cfg（collect 用）。font_* 保持候选链：当前项置顶。"""
        size_map = dict(("%s %s" % (n, g), g) for n, g in SIZE_CHOICES)
        self._stash_style()
        written = set()
        for key, _label in STYLE_ROLES:
            fk, sk, bk, ik = ROLE_CFG[key]
            slot = self.style_store.get(key) or {}
            f = slot.get("font") or ""
            if fk not in written:
                base_font = list(base.get(fk) or base.get("font_body") or [])
                cfg[fk] = [f] + [x for x in base_font if x != f] if f else list(base_font)
                written.add(fk)
            sz = size_map.get(slot.get("size"))
            if sz is not None:
                cfg[sk] = sz
            elif sk not in cfg:
                cfg[sk] = base.get(sk) or base.get("size_body")
            default_bold = (key == "h3")
            cfg[bk] = bool(slot.get("bold", default_bold))
            cfg[ik] = bool(slot.get("italic"))

    def _build_format(self, parent):
        """版式页。v7：常用只留 6 项，其余收进「更多参数」。

        为什么改：这一页原先同屏 43 个可点物（全软件最多），六组同权重、无分界，
        第一次进来不知道该看哪。参数本身一个没删，只是把「每页左侧装订线线粗」
        这类一年改一次的项收起来。
        """
        pad = {"padx": self.sp("s4")}
        self._section(parent, "文字样式")
        # 统一样式编辑：先选「设置哪个」（正文 / 公文标题 / 各级标题），
        # 右边字体/字号/加粗/斜体跟着走。以前正文与标题各占一区，
        # 一到三级标题还得钻进排版规则弹窗，三处口径不一致。
        row = tk.Frame(parent, bg=PANEL)
        row.pack(fill="x", **pad)
        self.role_box = self._combo(row, [label for _, label in STYLE_ROLES], 8)
        self.role_box.set(ROLE_LABEL.get(self.style_role, "正文"))
        self.role_box.pack(side="left")
        self.role_box.bind("<<ComboboxSelected>>", self._on_style_role)
        self.font_box = self._combo(row, E.cjk_font_list(), 11)
        self.font_box.set("仿宋")
        self.font_box.pack(side="left", padx=(self.sp("s2"), 0))
        self.size_box = self._combo(row, ["%s %s" % (n, g) for n, g in SIZE_CHOICES], 8)
        self.size_box.set("三号 16")
        self.size_box.pack(side="left", padx=(self.sp("s2"), 0))
        # 字形：加粗 B / 加斜 I，与字号下拉同一行；tip 随当前角色变
        self.style_bold_btn = self._style_btn(row, "B", self.body_bold, "加粗",
                                              self._snap_later)
        self.style_bold_btn.pack(side="left", padx=(self.sp("s2"), 0))
        self.style_italic_btn = self._style_btn(row, "I", self.body_italic, "倾斜",
                                                self._snap_later)
        self.style_italic_btn.pack(side="left", padx=(self.sp("s1"), 0))
        # 切换角色时把当前控件值收进槽位，再把新角色的值摊到控件上
        self._init_style_store()
        self._sync_style_ui()

        row2 = tk.Frame(parent, bg=PANEL)
        row2.pack(fill="x", pady=(self.px(9), 0), **pad)
        tk.Label(row2, text="行距", font=self.f_ui_s, fg=MUTED, bg=PANEL).pack(side="left")
        self._entry(row2, self.line_value, 5).pack(side="left", padx=(self.px(6), self.sp("s1")))
        self.unit_box = self._combo(row2, ["磅", "倍"], 3)
        self.unit_box.set("磅")
        self.unit_box.pack(side="left")
        self.unit_box.bind("<<ComboboxSelected>>", self._unit_changed)
        tk.Label(row2, text="缩进", font=self.f_ui_s, fg=MUTED, bg=PANEL).pack(
            side="left", padx=(self.sp("s4"), 0))
        self._numfield(row2, self.indent_var, 1, "字").pack(side="left", padx=(self.px(6), 0))

        self._section(parent, "页码")
        prow = tk.Frame(parent, bg=PANEL)
        prow.pack(fill="x", **pad)
        self._check(prow, "加页码", self.add_pagenum).pack(side="left")

        # ---- 以下进「更多参数」：默认收起，展开状态记在配置里
        self.adv = tk.Frame(parent, bg=PANEL)
        self.adv_open = False

        self._section(self.adv, "页面")
        mrow = tk.Frame(self.adv, bg=PANEL)
        mrow.pack(fill="x", **pad)
        for i, (key, label) in enumerate((("top", "上"), ("bottom", "下"),
                                          ("left", "左"), ("right", "右"))):
            cell = tk.Frame(mrow, bg=PANEL)
            cell.grid(row=i // 2, column=i % 2, sticky="w",
                      pady=(0, self.sp("s2")) if i < 2 else 0)
            tk.Label(cell, text=label, font=self.f_ui_s, fg=MUTED, bg=PANEL,
                     width=2, anchor="w").pack(side="left")
            self._numfield(cell, self.margin_vars[key], 2, "mm").pack(
                side="left", padx=(self.sp("s1"), self.sp("s4")))

        prow_pos = tk.Frame(self.adv, bg=PANEL)
        prow_pos.pack(fill="x", pady=(self.sp("s2"), 0), **pad)
        tk.Label(prow_pos, text="页码位置", font=self.f_ui_s, fg=MUTED, bg=PANEL).pack(side="left")
        self.pos_box = self._combo(prow_pos, [p[0] for p in POS_CHOICES], 10)
        self.pos_box.set(POS_CHOICES[0][0])
        self.pos_box.pack(side="left", padx=(self.sp("s3"), 0))

        prow2 = tk.Frame(self.adv, bg=PANEL)
        prow2.pack(fill="x", pady=(self.px(9), 0), **pad)
        self._check(prow2, "删除正文中的空行", self.del_blank).pack(side="left")
        self._check(prow2, "排完自动校验", self.auto_check).pack(side="left", padx=(self.sp("s3"), 0))

        # 部件（装订线、六角括号）从单独一页并进版式：这两样本来就是「版式」的一部分
        self._build_parts(self.adv)

        # 折叠开关与「恢复默认」同一行：两颗都是低频动作，各占一行会让左栏显得散。
        # 折叠开关、恢复默认、字体状态：三颗都管「这一块参数本身」，所以钉在参数卡片的
        # 页脚上——既在框内（不在外面飘着），也不用先滚到底才找得到（v3.7.1 第 5 条）。
        util = tk.Frame(self.tab_format_box, bg=PANEL)
        util.grid(row=2, column=0, sticky="ew", pady=(self.sp("s2"), self.sp("s3")), **pad)
        self.util_row = util
        # 页脚上方一条细线：参数区滚动时不会把最后一行说明与页脚糊在一起
        foot_rule = tk.Frame(self.tab_format_box, bg=HAIR, height=1)
        foot_rule.grid(row=1, column=0, sticky="ew", padx=self.sp("s4"), pady=(0, 0))
        # 「更多参数 / 收起参数」放在参数组自己的框里、紧贴参数末尾：
        # 它管的是这一块参数，挂在卡片标题行上就变成了一个悬在外面的动作，
        # 用户第一反应是「这是干别的什么」（v3.7.1 第 5 条）。
        self.adv_btn = self._button(util, "更多参数", self._toggle_adv,
                                    level="text", size="s", surface=PANEL)
        self.btn_color(self.adv_btn, MUTED)
        self.adv_btn.pack(side="left")
        link = self._button(util, "恢复默认",
                            lambda: self.apply_preset(self.preset_key, quiet=False),
                            level="text", size="s", surface=PANEL)
        self.btn_color(link, MUTED)
        link.pack(side="right")

        # 字体状态也并进这一行：三颗都是「这一页的辅助动作」，各占一行会散成一列字
        self.font_hint = self._button(util, "", self.open_font_panel, level="text",
                                      size="s", surface=PANEL)
        self.font_hint.configure(anchor="e")
        self.font_hint.pack(side="right", padx=(0, self.sp("s4")))
        Tooltip(self.font_hint, "四款标准字体都在本机；缺哪款这里会写「查看」", self)
        self.font_state = self.font_hint

        # 收起时用一行灰字交代「现在是什么设置」：不展开也能确认，
        # 省得为了看一眼页边距把整块参数拉开
        self.adv_sum = tk.Label(parent, text="", font=self.f_ui_xs, fg=FAINT, bg=PANEL,
                                anchor="w", justify="left", wraplength=self.px(600))
        self.adv_sum.pack(fill="x", pady=(self.px(6), 0), **pad)
        self._paint_adv_sum()

        # 撤销栈的初值。监听统一挂在 root 上（见 _bind_undo_watch）：
        # Tk 的事件不会向父控件冒泡，绑在这一页的 Frame 上收不到子控件的事件。
        self._hist = []
        self._hist_last = self.collect_cfg()
        self._hist_job = None

    def _paint_adv_sum(self):
        """收起态的一行摘要。文案只报值，不解释（解释在展开后的标签里）。"""
        lab = getattr(self, "adv_sum", None)
        if lab is None:
            return
        if getattr(self, "adv_open", False):
            lab.configure(text="")
            return
        def m(k):
            try:
                return str(int(round(float(self.margin_vars[k].get()))))
            except Exception:
                return "-"
        parts = ["页边距 上%s 下%s 左%s 右%s mm"
                 % (m("top"), m("bottom"), m("left"), m("right"))]
        try:
            parts.append("装订线 " + ("开" if self.gutter_on.get() else "关"))
        except Exception:
            pass
        try:
            if not self.bracket_on.get():
                parts.append("数字括号 保持原样")
        except Exception:
            pass
        try:
            if self.add_pagenum.get():
                parts.append("页码 " + str(self.pos_box.get()))
            else:
                parts.append("不加页码")
        except Exception:
            pass
        # 「排完自动校验」这类开关不进摘要：摘要是给「页边距多少」这种数值用的，
        # 多一个布尔项就把一行撑成两行，第二行还会被卡片页脚切掉半截。
        lab.configure(text=" · ".join(parts))

    def _toggle_adv(self, force=None):
        """展开/收起低频参数。展开时插到页脚之前，收起时整块 forget——
        不是把控件藏成 1px，是真的不占位。"""
        want = (not self.adv_open) if force is None else bool(force)
        if want == self.adv_open:
            return
        self.adv_open = want
        if want:
            # 展开的这块要插在「页边距摘要」之后、卡片页脚之前。
            # 页脚已经搬到 panel 里去了（不在同一容器），所以 before 目标换回摘要行。
            anchor = getattr(self, "adv_sum", None)
            if anchor is not None and anchor.winfo_parent() == self.adv.winfo_parent():
                self.adv.pack(fill="x", before=anchor)
            else:
                self.adv.pack(fill="x")
        else:
            self.adv.pack_forget()
        self.adv_btn.configure(text="收起参数" if want else "更多参数")
        self._paint_adv_sum()
        # 展开态比收起态高一截，收起后画布原来的滚动位置就落到内容下方了，
        # 于是整块看着是空白（v3.5 截图里参数面板空掉正是这个原因）。
        # 这里把外层滚动区按新高度重量一次，并把视口拉回顶部。
        self._resync_scroll()

    def _resync_scroll(self):
        w = self.adv
        while w is not None:
            if isinstance(w, Scroll):
                try:
                    w.inner.update_idletasks()
                    w.canvas.configure(scrollregion=w.canvas.bbox("all"))
                    w.canvas.yview_moveto(0.0)
                except Exception:
                    pass
                return
            w = w.master
        try:
            self.adv.update_idletasks()
        except Exception:
            pass

    def _build_tail(self, parent):
        """版记：抄送一行、印发机关与日期一行，上下两条与版心等宽的细线。
        v2.28 并入「红头」页末尾（同属文头文尾那一块），单独一节、标题「版记」。"""
        pad = {"padx": self.sp("s4")}
        self._section(parent, "版记")
        top = tk.Frame(parent, bg=PANEL)
        top.pack(fill="x", **pad)
        self.tail_switch = self._check(top, "生成版记（抄送 / 印发）", self.tail_on)
        self.tail_switch.pack(side="left")
        self.tail_hint = tk.Label(top, text="排在末页", font=self.f_ui_xs, fg=FAINT, bg=PANEL)
        self.tail_hint.pack(side="right", pady=(self.px(3), 0))

        card = tk.Frame(parent, bg=LINE)
        card.pack(fill="x", pady=(self.sp("s3"), 0), **pad)
        self.tail_preview = tk.Canvas(card, height=self.px(96), bg=PANEL,
                                      highlightthickness=0, bd=0)
        self.tail_preview.pack(fill="x", padx=1, pady=1)
        self.tail_preview.bind("<Configure>", lambda e: self._draw_tail_preview())

        grid = tk.Frame(parent, bg=PANEL)
        grid.pack(fill="x", pady=(self.sp("s4"), 0), **pad)
        grid.columnconfigure(1, weight=1)
        for r, (label, var) in enumerate((("抄送", self.tail_cc),
                                          ("印发机关", self.tail_org),
                                          ("印发日期", self.tail_date))):
            tk.Label(grid, text=label, font=self.f_ui_s, fg=MUTED, bg=PANEL,
                     anchor="w").grid(row=r, column=0, sticky="w",
                                      pady=(0, self.px(7)) if r < 2 else 0)
            e = self._entry(grid, var, 22)
            e.grid(row=r, column=1, sticky="ew", padx=(self.sp("s2"), 0),
                   pady=(0, self.px(7)) if r < 2 else 0)
            setattr(self, ("tail_cc_entry", "tail_org_entry", "tail_date_entry")[r], e)

        pinrow = tk.Frame(parent, bg=PANEL)
        pinrow.pack(fill="x", pady=(self.sp("s3"), 0), **pad)
        self.tail_pin_switch = self._check(pinrow, "末条线贴版心下边缘（用 Word 量）",
                                           self.tail_pin)
        self.tail_pin_switch.pack(side="left")

        tk.Label(parent, text="抄送留空则不出该行；字号与线粗可在「排版规则」里改。",
                 font=self.f_ui_xs, fg=FAINT, bg=PANEL, anchor="w", justify="left",
                 wraplength=self.px(348)).pack(fill="x", pady=(self.sp("s2"), 0), **pad)
        try:
            self.tail_on.trace_add("write", lambda *a: self._tail_toggled())
            self.tail_pin.trace_add("write", lambda *a: self._tail_pin_changed())
            for var in (self.tail_cc, self.tail_org, self.tail_date):
                var.trace_add("write", lambda *a: self._draw_tail_preview())
        except Exception:
            pass
        self._tail_toggled()

    def _draw_tail_preview(self):
        """预览：两条线、抄送行、印发行。字多到放不下就掐尾，跟成品的视觉重心一致"""
        cv = getattr(self, "tail_preview", None)
        if cv is None:
            return
        cv.delete("all")
        w = cv.winfo_width()
        h = cv.winfo_height()
        if w < 40 or h < 30:
            return
        x0, x1 = self.sp("s4"), w - self.sp("s4")
        on = bool(self.tail_on.get())
        cc = self.tail_cc.get().strip()
        org = self.tail_org.get().strip()
        day = self.tail_date.get().strip()
        if not on or not (cc or org or day):
            cv.create_text((x0 + x1) // 2, h // 2,
                           text="未启用版记" if not on else "抄送、印发机关、日期都空着，不会生成",
                           font=self.f_ui_xs, fill=FAINT,
                           width=x1 - x0, justify="center")
            return
        y0, y1 = self.sp("s4"), h - self.sp("s4")
        cv.create_line(x0, y0, x1, y0, fill=STRONG)
        cv.create_line(x0, y1, x1, y1, fill=STRONG)
        rows = 2 if cc else 1
        step = (y1 - y0) / (rows + 1)
        if cc:
            t = "抄送：" + cc
            cv.create_text(x0 + self.px(1), y0 + step, text=elide(t, self.tk_ui_xs,
                                                                  x1 - x0 - self.px(2)),
                           font=self.f_ui_xs, fill=MUTED, anchor="w")
        yb = y0 + step * (2 if cc else 1)
        cv.create_text(x0 + self.px(1), yb,
                       text=elide(org, self.tk_ui_xs, int((x1 - x0) * 0.62)),
                       font=self.f_ui_xs, fill=INK, anchor="w")
        cv.create_text(x1 - self.px(1), yb,
                       text=elide(day, self.tk_ui_xs, int((x1 - x0) * 0.34)),
                       font=self.f_ui_xs, fill=MUTED, anchor="e")

    # ------------------------------------------------------------ 部件（并入版式）

    def _build_parts(self, parent):
        """部件：原稿里没有、要工具顺手补上的东西（装订线、六角括号）。

        v2.28 从单独一页并进「版式」：这两样本来就是版式的一部分。原来那页底下的
        「已在别处」状态行（页码 / 五角星 / 版记线）与三个跳转链接一并撤掉——
        同一份状态写两遍，改一处忘一处，比不写更坏。
        """
        pad = {"padx": self.sp("s4")}
        self._section(parent, "装订线")
        gtop = tk.Frame(parent, bg=PANEL)
        gtop.pack(fill="x", **pad)
        self.gutter_switch = self._check(gtop, "每页左侧画一条装订线", self.gutter_on)
        self.gutter_switch.pack(side="left")

        grow = tk.Frame(parent, bg=PANEL)
        grow.pack(fill="x", pady=(self.sp("s2"), 0), **pad)
        tk.Label(grow, text="距左边缘", font=self.f_ui_s, fg=MUTED, bg=PANEL,
                 width=5, anchor="w").pack(side="left")
        g1 = self._numfield(grow, self.gutter_dist, 3, "mm")
        g1.pack(side="left", padx=(self.sp("s1"), 0))
        self.gutter_dist_entry = g1.entry
        tk.Label(grow, text="线粗", font=self.f_ui_s, fg=MUTED, bg=PANEL,
                 width=3, anchor="w").pack(side="left", padx=(self.sp("s3"), 0))
        g2 = self._numfield(grow, self.gutter_w, 2, "0.125 磅")
        g2.pack(side="left", padx=(self.sp("s1"), 0))
        self.gutter_w_entry = g2.entry

        self._section(parent, "六角括号")
        btop = tk.Frame(parent, bg=PANEL)
        btop.pack(fill="x", **pad)
        self.bracket_switch = self._check(btop, "发文字号年份统一用〔〕", self.bracket_on)
        self.bracket_switch.pack(side="left")
        tk.Label(parent, text="只改发文字号所在段落，正文方括号不动。",
                 font=self.f_ui_xs, fg=FAINT, bg=PANEL, anchor="w", justify="left",
                 wraplength=self.px(348)).pack(fill="x", pady=(self.px(7), 0), **pad)

        try:
            self.gutter_on.trace_add("write", lambda *a: self._parts_toggled())
        except Exception:
            pass
        self._parts_toggled()

    # ---------------------------------------------------------------- 设置（二级界面）
    def open_settings(self):
        """设置二级界面：左边一列菜单，右边一页具体功能。

        v2.28 是「一屏三块纵向堆」（外观四宫格 + 动效），v2.29 又把「输出」从右栏
        搬进来，三块堆一屏就太长；改成左菜单右内容——列表横着排不下的东西，竖着排。
        换外观会整窗重建（颜色都在建控件时读），所以重建后这里会把窗口再开回来，
        并停在上次那一页。
        """
        win = getattr(self, "settings_win", None)
        if win is not None and win.winfo_exists():
            try:
                win.deiconify()
                win.lift()
                win.focus_set()
            except Exception:
                pass
            return win
        win = self._sheet("设置", 720)
        self.settings_win = win
        pad = self.sp("s5")

        # 标题栏已经写了「设置」，窗内不再放一个大字标题和一条红线
        body = tk.Frame(win, bg=PANEL, highlightthickness=1, highlightbackground=LINE)
        body.pack(fill="both", expand=True, padx=pad, pady=(self.sp("s4"), self.sp("s4")))
        body.rowconfigure(0, weight=1)
        body.columnconfigure(1, weight=1)
        body.columnconfigure(0, minsize=self.px(104))

        self.settings_nav = {}
        nav = tk.Frame(body, bg=PANEL)
        nav.grid(row=0, column=0, sticky="nsew", pady=self.sp("s2"))
        # 迭代11：更新设置不在客户端出现（管理员走配置文件/环境变量）；
        # 「导出诊断包」单列为「诊断」页，主题页收纳用户手册开关。
        for key, label in (("theme", "主题"), ("output", "导出"),
                           ("diag", "诊断"), ("about", "关于")):
            self._settings_nav_row(nav, key, label)
        tk.Frame(body, bg=LINE, width=1).grid(row=0, column=1, sticky="ns")

        # 三页叠在同一个格子里。内容多长都不许把窗撑出屏幕：每页包一层
        # Scroll（右侧自绘细滚动条），视口高度固定，超出就滚（迭代6：设置窗太长）。
        body.columnconfigure(2, minsize=self.px(430))
        pages = tk.Frame(body, bg=PANEL)
        pages.grid(row=0, column=2, sticky="nsew", padx=(0, self.px(2)),
                   pady=(self.px(2), self.px(2)))
        pages.rowconfigure(0, weight=1)
        pages.columnconfigure(0, weight=1)
        self.settings_pages = pages
        self.settings_views = {}
        page_h = self.px(470)
        for key, builder in (("theme", self._build_settings),
                             ("output", self._build_output_page),
                             ("diag", self._build_settings_diag),
                             ("about", self._build_settings_about)):
            holder = tk.Frame(pages, bg=PANEL)
            holder.grid(row=0, column=0, sticky="nsew")
            sc = Scroll(holder, PANEL, app=self)
            sc.pack(fill="both", expand=True)
            try:
                sc.canvas.configure(height=page_h)
            except Exception:
                pass
            builder(sc.inner)
            # 尾巴留一格：滚到底时最后一行不贴边
            tk.Frame(sc.inner, bg=PANEL, height=self.px(8)).pack(fill="x")
            self.settings_views[key] = holder
        self._settings_goto(getattr(self, "settings_page", "theme") or "theme")
        # 页脚只留一条退路：外观改坏了能一键回到默认（0 颗主按钮是允许的）
        self._sheet_foot(win, body, cancel_text="关闭",
                         extra_text="恢复默认外观", extra_cmd=self._reset_appearance)
        # 页脚是在 _settings_goto 之后才建的：再走一遍，让「恢复默认外观」按当前页显隐
        self._settings_goto(getattr(self, "settings_page", "theme") or "theme")
        win.bind("<Escape>", lambda e: self.close_settings())
        win.protocol("WM_DELETE_WINDOW", self.close_settings)
        self._sheet_done(win)
        return win

    def _reset_appearance(self):
        """外观改花了的退路：主题回宣纸、动效回跟随系统，不动排版配置。"""
        try:
            self.set_theme("xuan")
        except Exception:
            pass
        try:
            self.motion_pref = "auto"
            self.save_settings()
        except Exception:
            pass
        self._notify("外观已回到默认", "ok")
        self._settings_goto("theme")

    def _settings_nav_row(self, nav, key, label):
        """左菜单一行：选中时左侧一条印泥红细条 + 纸色底 + 正文色字，未选是灰字。

        行高固定 34、细条恒 3px（选中只换底色不换厚度），切页不许动布局。
        """
        row = tk.Frame(nav, bg=PANEL, cursor="hand2")
        row.pack(fill="x")
        bar = tk.Frame(row, bg=PANEL, width=self.px(3), height=self.px(34))
        bar.pack(side="left", fill="y")
        bar.pack_propagate(False)
        lab = tk.Label(row, text=label, font=self.f_ui_s, fg=MUTED, bg=PANEL, anchor="w")
        lab.pack(side="left", fill="x", expand=True, padx=(self.sp("s3"), self.px(6)))
        self.settings_nav[key] = (row, bar, lab)
        for w in (row, bar, lab):
            w.bind("<Button-1>", lambda e, k=key: self._settings_goto(k))

    def _settings_goto(self, key):
        self.settings_page = key
        pages = getattr(self, "settings_views", {})
        if key not in pages:
            key = "theme"
        for k, page in pages.items():
            on = (k == key)
            try:
                if on:
                    page.tkraise()
            except Exception:
                pass
            row, bar, lab = self.settings_nav[k]
            try:
                row.configure(bg=PAPER if on else PANEL)
                bar.configure(bg=SEAL if on else PANEL)
                lab.configure(bg=PAPER if on else PANEL, fg=INK if on else MUTED,
                              font=self.f_ui_bs if on else self.f_ui_s)
            except Exception:
                pass
        # 「恢复默认外观」只属于「主题」页：出现在输出/关于页，语义就对不上了
        try:
            btn = getattr(self.settings_win, "_extra_btn", None)
            if btn is not None:
                if key == "theme":
                    btn.pack(side="left", pady=self.px(4))
                else:
                    btn.pack_forget()
        except Exception:
            pass

    def close_settings(self):
        win = getattr(self, "settings_win", None)
        self.settings_win = None
        if win is not None:
            try:
                win.destroy()
            except Exception:
                pass
        try:
            self.settings_btn.focus_set()
        except Exception:
            pass

    def _build_settings(self, parent):
        """设置窗「主题」页：上面 2×2 四宫格换外观，下面动效三选。

        每格画的是**这套主题自己的颜色**（不是当前主题的颜色），所以并排看就能比出差别；
        选中只改描边与对勾，不改任何尺寸——换主题、换选中都不许动布局，
        几何回归靠这条（`回归/ui_geometry.py`）。
        """
        p = self.px
        pad = {"padx": p(18)}

        grid = tk.Frame(parent, bg=PANEL)
        grid.pack(fill="x", pady=(p(8), 0), **pad)
        dark = system_prefers_dark()
        self.theme_cards = {}
        # 迭代6：双列等宽网格（列宽 uniform 锁死一致）。以前用 pack(side=left,
        # expand=True) 排两列，组里落单的那张会被拉满整行——「One Dark」「高对比」
        # 「跟随系统」各自横贯，看着像列表错乱。grid 后奇数卡只占左格、
        # 宽度与别人一样，每组右边缘齐。
        grid.columnconfigure(0, weight=1, uniform="tcard")
        grid.columnconfigure(1, weight=1, uniform="tcard")
        gr = 0
        col = 0
        last_group = None
        for key, label in THEME_ORDER:
            grp = T.group_of(key)
            if grp != last_group:
                # 组切换前先收尾上一组落单的那张卡（col==1 时它还占着当前行），
                # 否则组标题会盖到它身上——截图里 One Dark/高对比 被切成一条缝
                if col == 1:
                    gr += 1
                    col = 0
                tk.Label(grid, text=grp, font=self.f_ui_xs, fg=FAINT, bg=PANEL,
                         anchor="w").grid(row=gr, column=0, columnspan=2, sticky="ew",
                                          pady=(p(6) if gr else 0, p(3)))
                gr += 1
                col = 0
                last_group = grp
            pal = T.theme(key, dark)
            card = tk.Frame(grid, bg=PANEL, highlightthickness=1, highlightbackground=LINE,
                            cursor="hand2", takefocus=1)
            card.grid(row=gr, column=col, sticky="nsew",
                      padx=(0, p(5)) if col == 0 else (p(5), 0),
                      pady=(0, p(5)))
            sw = tk.Canvas(card, width=p(40), height=p(24), bg=PANEL,
                           highlightthickness=0, bd=0)
            sw.pack(side="left", padx=(p(7), 0), pady=p(7))
            T.rounded_rect(sw, 0, 0, p(40), p(24), r=T.RADIUS["md"],
                           fill=pal["bg"], outline=pal.get("border") or pal["line"])
            T.rounded_rect(sw, 3, 3, p(13), p(21), r=T.RADIUS["sm"],
                           fill=pal["surface2"], outline="")
            T.rounded_rect(sw, p(16), 5, p(37), 8, r=1.5,
                           fill=pal["text_faint"], outline="")
            T.rounded_rect(sw, p(16), 11, p(31), 14, r=1.5,
                           fill=pal["text_faint"], outline="")
            T.rounded_rect(sw, p(16), 17, p(26), 20, r=1.5,
                           fill=pal["accent"], outline="")
            tk.Label(card, text=label, font=self.f_ui_s, fg=INK, bg=PANEL).pack(
                side="left", padx=(p(8), 0))
            mark = tk.Label(card, text="", font=self.f_ui_bs, fg=SEAL, bg=PANEL, width=2)
            mark.pack(side="right", padx=(0, p(7)))
            self.theme_cards[key] = (card, mark)
            self._bind_card(card, key)
            col += 1
            if col == 2:
                col = 0
                gr += 1
        if col == 1:
            gr += 1
        self._paint_theme_cards()

        self._section(parent, "动效")
        self.motion_frame, self.motion_cells = self._seg_ctl(
            parent, (("auto", "跟随系统"), ("on", "减少"), ("off", "正常")),
            self.pick_motion, bucket="md")
        self.motion_frame.pack(fill="x", padx=p(18), pady=(0, p(16)))
        self._seg_paint(self.motion_cells, getattr(self, "motion_pref", "auto"))

        # 「视图 → 显示日志」并进设置：开关这类全局偏好只该有一个家
        self._section(parent, "日志")
        row = tk.Frame(parent, bg=PANEL)
        row.pack(fill="x", padx=p(18), pady=(0, p(16)))
        self.log_var = tk.BooleanVar(value=bool(getattr(self, "drawer_open", False)))
        holder = self._check(row, "显示日志面板", self.log_var)
        holder.pack(side="left")
        self.log_chk = holder
        self.log_chk_var = self.log_var
        try:
            self.log_var.trace_add("write", lambda *a: self._log_from_var())
        except Exception:
            pass

        # 迭代13：「启动时显示用户手册」挪到主题页最后面（与手册页脚共用 manual_show）。
        self._section(parent, "用户手册")
        mrow = tk.Frame(parent, bg=PANEL)
        mrow.pack(fill="x", padx=p(18), pady=(0, p(16)))
        self.manual_chk = self._check(mrow, "启动时显示用户手册", self.manual_show)
        self.manual_chk.pack(side="left")

        def _save_manual(_e=None):
            # 点一下即落盘：只改变量不保存的话，关掉设置窗但没退出程序时就丢了
            try:
                self.save_settings()
            except Exception:
                pass
        for _w in (self.manual_chk,) + tuple(self.manual_chk.winfo_children()):
            _w.bind("<ButtonRelease-1>", _save_manual, add="+")

        # （迭代6）存储区已搬到「导出」页：数据目录、输出目录、导出选项
        # 都是"东西往哪放"，放一页说得清；主题页只管外观与手册开关。

        if getattr(self, "settings_focus", None) in self.theme_cards:
            # 键盘换完主题会整窗重建，焦点找回来，好继续用方向键挑
            key = self.settings_focus

            def back():
                try:
                    self.theme_cards[key][0].focus_set()
                except Exception:
                    pass
            self.root.after(80, back)

    # ---------------------------------------------------------------- 自动更新（迭代10 / 迭代11）
    def _init_updates(self):
        """建立唯一更新协调器；测试/几何采集设 DISABLE_UPDATE 时只建实例不启动线程。"""
        try:
            if self.update_mgr is None:
                self.update_mgr = UPD.UpdateManager(
                    self,
                    log=lambda msg, lvl="dim": self._log(msg, lvl),
                    notify=lambda text, kind="info": self._notify(text, kind))
            disabled = bool(globals().get("DISABLE_UPDATE")) or \
                os.environ.get("GW_DISABLE_UPDATE") == "1"
            if not disabled:
                self.update_mgr.startup()
        except Exception as ex:
            try:
                self._log("自动更新初始化失败：%s" % ex, "err")
            except Exception:
                pass

    def check_updates(self, manual=True):
        """帮助 → 检查更新（迭代11 起客户端不提供更新设置，源与间隔由配置决定）。"""
        try:
            if self.update_mgr is None:
                self._init_updates()
            if self.update_mgr is not None:
                self.update_mgr.check(manual=bool(manual))
        except Exception as ex:
            self._notify("检查更新失败：%s" % ex, "err")
            self._log("检查更新失败：%s" % ex, "err")

    def _update_guard(self):
        """替换前检查：有正在跑的任务或还没导出的稿子时，拦一下并提示。

        迭代18（质检 Q3）：判定「已排版但未导出」——`out` 是排版中间稿路径，
        导出成功才写 `exported_path`；以前误判 `out_path or out`，排过版就算过。
        """
        if getattr(self, "running", False):
            return False, "当前正在排版或校验，请等这次任务结束后再更新。"
        pending = [f for f in getattr(self, "files", [])
                   if f.get("out") and not f.get("exported_path")]
        if pending:
            return False, ("列表里还有 %d 份稿件没有导出。更新会重启程序并清空当前列表，\n"
                           "请先把它们导出（或清空列表）后再更新。" % len(pending))
        return True, ""

    def _finish_update_restart(self):
        """替换脚本已在后台等待本进程退出：保存设置后立刻退出，让新版本接管。"""
        try:
            self.save_settings()
        except Exception:
            pass
        try:
            self._log("自动更新：程序退出后由替换脚本完成替换并重启", "ok")
        except Exception:
            pass
        try:
            if getattr(self, "update_mgr", None) is not None:
                self.update_mgr.shutdown()
        except Exception:
            pass
        try:
            self.root.destroy()
        except Exception:
            pass
        os._exit(0)

    def _build_settings_diag(self, parent):
        """设置窗「诊断」页：导出诊断包（迭代11 从「关于」页单列出来）。

        更新设置（源、间隔、是否自动检查）不允许在客户端改，所以设置窗里没有
        「更新」页；这里只留诊断导出，关于页回到"这是什么版本"。
        """
        p = self.px
        pad = {"padx": p(18)}
        box = tk.Frame(parent, bg=PANEL)
        box.pack(fill="x", pady=(p(18), 0), **pad)
        tk.Label(box, text="诊断", font=self.f_song_xl, fg=INK, bg=PANEL,
                 anchor="w").pack(fill="x")
        tk.Label(box, text="排错了让程序把现场打成一个压缩包", font=self.f_ui_xs,
                 fg=MUTED, bg=PANEL, anchor="w").pack(fill="x", pady=(p(4), 0))
        tk.Label(parent, text="遇到排版异常或程序报错时，点下面按钮导出诊断包，"
                              "连同问题描述发给支持人员。",
                 font=self.f_ui_s, fg=INK, bg=PANEL, anchor="w", justify="left",
                 wraplength=p(360)).pack(fill="x", pady=(p(14), p(10)), **pad)
        self._button(parent, "导出诊断包", self.export_diag,
                     level="primary", size="m").pack(anchor="w", **pad)

        self._section(parent, "诊断包里有什么")
        for k, v in (("环境", "系统版本、程序版本、可用字体与运行环境"),
                     ("规则", "当前排版规则与字距参数"),
                     ("批次", "最近的排版任务记录"),
                     ("日志", "运行日志与报错信息"),
                     ("稿件", "属性摘要与首段前 40 字（不含全文正文）"),
                     ("不外传", "只保存到你选的位置，程序不会上传数据")):
            row = tk.Frame(parent, bg=PANEL)
            row.pack(fill="x", pady=(0, p(6)), **pad)
            tk.Label(row, text=k, font=self.f_ui_xs, fg=FAINT, bg=PANEL, width=7,
                     anchor="w").pack(side="left")
            tk.Label(row, text=v, font=self.f_ui_xs, fg=MUTED, bg=PANEL,
                     anchor="w", justify="left", wraplength=p(300)).pack(side="left")
        tk.Label(parent, text="诊断包保存为 .zip，位置由你在保存对话框里选。",
                 font=self.f_ui_xs, fg=FAINT, bg=PANEL, anchor="w",
                 justify="left", wraplength=p(360)).pack(fill="x", pady=(p(10), p(4)), **pad)

    def _build_settings_about(self, parent):
        """设置窗「关于」页：这是什么、什么版本、什么条件能用。不写宣传语。

        迭代11：用户手册开关移到「主题」页，导出诊断包单列为「诊断」页。
        """
        p = self.px
        pad = {"padx": p(18)}
        box = tk.Frame(parent, bg=PANEL)
        box.pack(fill="x", pady=(p(18), 0), **pad)
        tk.Label(box, text="文稿台", font=self.f_song_xl, fg=INK, bg=PANEL,
                 anchor="w").pack(fill="x")
        tk.Label(box, text="公文排版  ·  版本 %s" % VERSION, font=self.f_ui_xs, fg=MUTED,
                 bg=PANEL, anchor="w").pack(fill="x", pady=(p(4), 0))
        tk.Label(box, text="按 GB/T 9704-2012 排成标准格式", font=self.f_ui_s, fg=INK, bg=PANEL,
                 anchor="w").pack(fill="x", pady=(p(14), 0))
        tk.Label(box, text="版头、正文、版记、页码到位，原文件不动。", font=self.f_ui_s, fg=INK,
                 bg=PANEL, anchor="w").pack(fill="x", pady=(p(2), 0))

        tk.Frame(parent, bg=HAIR, height=1).pack(fill="x", pady=(p(14), p(10)), **pad)
        for k, v in (("支持格式", "docx / doc / rtf / wps"),
                     ("导 PDF", "需本机装有 Word 或 WPS"),
                     ("联网", "仅检查更新、装字体时联网"),
                     ("稿件", "只在本机处理，不上传、不外发"),
                     ("更新", "由管理员统一配置，帮助菜单可检查"),
                     ("诊断", "设置 → 诊断 导出；仅摘要与首段前 40 字")):
            row = tk.Frame(parent, bg=PANEL)
            row.pack(fill="x", pady=(0, p(6)), **pad)
            tk.Label(row, text=k, font=self.f_ui_xs, fg=FAINT, bg=PANEL, width=10,
                     anchor="w").pack(side="left")
            tk.Label(row, text=v, font=self.f_ui_xs, fg=MUTED, bg=PANEL,
                     anchor="w", justify="left").pack(side="left")

        # 字体授权是这一行最容易被忽略的风险：标准里点名的几款是商业字库，
        # 本软件只做「检测 + 指引安装」，不随包分发，也不替用户取得授权。
        tk.Frame(parent, bg=HAIR, height=1).pack(fill="x", pady=(p(10), p(8)), **pad)
        tk.Label(parent, text="字体授权", font=self.f_ui_xs, fg=FAINT, bg=PANEL,
                 anchor="w").pack(fill="x", **pad)
        tk.Label(parent, text="GB/T 9704 点名的方正小标宋等为商业字库，本软件不随包分发。"
                              "检测到缺失时只给安装指引，授权需自行取得；"
                              "未取得时可用近似字体，字宽会有差异。",
                 font=self.f_ui_xs, fg=MUTED, bg=PANEL, anchor="w", justify="left",
                 wraplength=p(360)).pack(fill="x", pady=(p(3), p(4)), **pad)

    def export_diag(self):
        """把环境、规则、批次、日志、当前稿件摘要打成一个 zip——排错了让用户一键给全料"""
        try:
            docs = [f["path"] for f in self.files[:3] if f.get("path")]
            try:
                log_text = self.log.get("1.0", "end")
            except Exception:
                log_text = ""
            # 以前直接落在当前工作目录：从快捷方式启动时那是 exe 所在目录，
            # 装到 Program Files 下就会写失败，用户只看到"生成失败"却不知道往哪写。
            target = filedialog.asksaveasfilename(
                parent=self.root, title="保存诊断包", defaultextension=".zip",
                initialfile="文稿台诊断包-%s.zip"
                            % datetime.datetime.now().strftime("%Y%m%d-%H%M%S"),
                initialdir=os.path.expanduser("~"),
                filetypes=[("Zip 压缩包", "*.zip")])
            if not target:
                return
            out = DG.build(out_zip=target, docs=docs, log_text=log_text,
                           journal_path=getattr(self, "journal_path", ""),
                           cfg=dict(E.PRESETS.get(self.preset_key or "gb9704", {})))
            self._log("诊断包：%s" % out, "ok")
            self._notify("诊断包已保存到 %s" % os.path.basename(out), "ok")
        except Exception as exc:
            self._log("诊断包生成失败：%s" % exc, "err")

    def _bind_card(self, card, key):
        """一张主题卡：点击、悬停、聚焦、回车/空格、四向键——卡片里的小色块也要能点"""
        def walk(w):
            yield w
            for ch in w.winfo_children():
                for x in walk(ch):
                    yield x

        def click(_e=None):
            self.settings_focus = key
            try:
                card.focus_set()
            except Exception:
                pass
            self.pick_theme(key)

        def hover(on):
            on_ = bool(on)
            try:
                if key != self.theme_key:
                    card.configure(highlightbackground=STRONG if on_ else LINE)
            except Exception:
                pass

        for w in walk(card):
            w.bind("<Button-1>", click)
            w.bind("<Enter>", lambda e: hover(True))
            w.bind("<Leave>", lambda e: hover(False))
        for w in (card,):
            w.bind("<Return>", click)
            w.bind("<space>", click)
            w.bind("<Left>", lambda e: self._theme_step(key, -1))
            w.bind("<Right>", lambda e: self._theme_step(key, 1))
            w.bind("<Up>", lambda e: self._theme_step(key, -2))
            w.bind("<Down>", lambda e: self._theme_step(key, 2))

    def _theme_step(self, key, delta):
        """四宫格按行优先排，左/右在 2×2 里绕圈走，上/下跳一行；任何一个位置都能用键盘走到"""
        keys = [k for k, _ in THEME_ORDER]
        try:
            i = (keys.index(key) + delta) % len(keys)
        except ValueError:
            return
        self.settings_focus = keys[i]
        self.pick_theme(keys[i])

    def _paint_theme_cards(self):
        """选中只改描边与对勾，厚度恒为 1px——所以选中态不影响几何"""
        for key, (card, mark) in getattr(self, "theme_cards", {}).items():
            on = (key == self.theme_key)
            try:
                card.configure(highlightbackground=SEAL if on else LINE,
                               highlightcolor=SEAL if on else LINE)
                mark.configure(text="✓" if on else "")
            except Exception:
                pass

    def pick_theme(self, key):
        if key == self.theme_key:
            return
        self.set_theme(key)      # set_theme 会整窗重建，选中态按新的 theme_key 重画

    def pick_motion(self, pref):
        """动效三选：auto 跟系统、on 减少、off 正常"""
        self.motion_pref = pref if pref in ("auto", "on", "off") else "auto"
        self.save_settings()
        try:
            self._seg_paint(self.motion_cells, self.motion_pref)
        except Exception:
            pass
        self._log("动效：%s" % {"auto": "跟系统设置", "on": "已减少",
                              "off": "正常"}[self.motion_pref], "dim")

    # ---------------------------------------------------------------- 数据目录
    def _change_data_root(self):
        """改数据根目录并迁移：配置/缓存/临时/日志/作业整体搬家"""
        d = filedialog.askdirectory(parent=self.root, title="选择数据目录",
                                    initialdir=P.data_root())
        if not d:
            return
        try:
            new_root = P.set_data_root(d, migrate=True)
        except Exception as ex:
            messagebox.showerror("更改数据目录", "设置失败：%s" % ex, parent=self.root)
            return
        try:
            self.storage_lbl.configure(text=new_root)
        except Exception:
            pass
        self.save_settings()
        self._notify("数据目录已迁到 %s" % new_root, "ok")

    def _migrate_data(self):
        """把历史版本散落的配置/日志/作业搬进当前数据目录（只复制，不删源）"""
        try:
            report = P.migrate_from_legacy()
        except Exception as ex:
            messagebox.showerror("迁移历史数据", "迁移失败：%s" % ex, parent=self.root)
            return
        copied = sum(1 for _s, _d, st in report if st == "copied")
        skipped = sum(1 for _s, _d, st in report if st == "skip")
        if not report:
            self._notify("没有找到可迁移的历史数据", "dim")
        else:
            self._notify("迁移完成：搬入 %d 项，跳过 %d 项" % (copied, skipped), "ok")

    def _reset_data_root(self):
        """回到默认的 EXE 同目录 data/（不删任何数据，只取消覆盖）"""
        root = P.reset_data_root()
        try:
            self.storage_lbl.configure(text=root)
        except Exception:
            pass
        self.save_settings()
        self._notify("数据目录已回到默认：%s" % root, "ok")

    # ---------------------------------------------------------------- 缓存清理（迭代8）
    def _refresh_cache_lbl(self):
        """迭代18：缓存占用文案已去掉，保留调用点以免清理链路断裂。"""
        return

    def _purge_transient(self, notify=False):
        """清掉预览与非最终版中间产物，只碰 cache/ 与 temp/。

        排版彻底结束回到第一步时自动调用；设置页「一键清理缓存」也走这里。
        配置、排版历史（jobs）、日志、崩溃转储一律保留。
        """
        if getattr(self, "running", False):
            return {"files": 0, "dirs": 0, "bytes": 0, "errors": ["排版中"]}
        root = os.path.abspath(P.data_root())
        # 预览窗可能正指着缓存里的 pdf/docx：先放掉指针，免得清完还挂着旧图
        try:
            pv = getattr(self, "pv", None)
            cur = getattr(pv, "col_path", "") or ""
            if cur and os.path.commonpath([os.path.abspath(cur), root]) == root:
                pv.col_path = ""
                pv.idle("缓存已清理。", "重新选择文档即可继续。")
        except Exception:
            pass
        try:
            stat = P.cleanup_cache()
        except Exception as ex:
            self._log("清理缓存失败：%s" % ex, "err")
            if notify:
                self._notify("清理缓存失败：%s" % ex, "err")
            return {"files": 0, "dirs": 0, "bytes": 0, "errors": [str(ex)]}
        self._refresh_cache_lbl()
        freed = P._fmt_size(stat["bytes"])
        self._log("缓存清理：删除 %d 个文件、%d 个目录，释放 %s"
                  % (stat["files"], stat["dirs"], freed))
        if notify:
            if stat["files"] or stat["dirs"]:
                tail = ("；%d 项被占用，下次再清" % len(stat["errors"])) if stat["errors"] else ""
                self._notify("缓存已清理，释放 %s%s" % (freed, tail), "ok")
            else:
                self._notify("缓存已经是空的", "dim")
        return stat

    def _clean_cache_manual(self):
        """设置 → 导出 → 一键清理缓存"""
        self._purge_transient(notify=True)

    def _parts_toggled(self):
        on = bool(self.gutter_on.get())
        try:
            for w in (self.gutter_dist_entry, self.gutter_w_entry):
                w.configure(state="normal" if on else "disabled",
                            fg=INK if on else FAINT)
        except Exception:
            pass

    def _tail_toggled(self):
        """版记没勾选时三个输入框灰掉：让人一眼看出「这些字现在不生效」"""
        on = bool(self.tail_on.get())
        try:
            for w in (self.tail_cc_entry, self.tail_org_entry, self.tail_date_entry):
                w.configure(state="normal" if on else "disabled",
                            fg=INK if on else FAINT)
        except Exception:
            pass
        if hasattr(self, "tail_hint"):
            try:
                self.tail_hint.configure(
                    text=(("贴在版心下边缘" if self.tail_pin.get() else "排在末页")
                          if on else "未启用"))
            except Exception:
                pass
        if hasattr(self, "tail_pin_switch"):
            try:
                lbl = self.tail_pin_switch.winfo_children()[1]
                lbl.configure(fg=INK if (on and self.tail_pin.get()) else FAINT)
            except Exception:
                pass
        self._draw_tail_preview()

    def _tail_pin_changed(self):
        """勾/不勾「贴版心」只影响排版后那一趟 Word 量高，预览不用重画"""
        if hasattr(self, "tail_hint"):
            try:
                self.tail_hint.configure(
                    text=("贴在版心下边缘" if self.tail_pin.get() else "排在末页")
                    if self.tail_on.get() else "未启用")
            except Exception:
                pass

    def _paint_rule_link(self):
        st = R.state()
        if st.get("error"):
            txt, col = "规则文件有问题 →", SEAL
        elif st.get("custom"):
            txt, col = "规则：自定义 →", MUTED
        else:
            txt, col = "规则：出厂默认 →", FAINT
        try:
            self.btn_text(self.rule_link, txt)
            self.btn_color(self.rule_link, col)
        except Exception as ex:
            self._dbg("rule_link.configure 失败: %r" % (ex,))

    def _dbg(self, msg):
        """GWDEBUG 下把界面状态写到临时文件，供打包后排查"""
        if not os.environ.get("GWDEBUG"):
            return
        try:
            with open(os.path.join(P.temp_dir(), "gongwen_diag.txt"),
                      "a", encoding="utf-8") as f:
                f.write(msg + "\n")
        except Exception:
            pass

    def open_rules(self):
        RulesDialog(self)

    def _build_header(self, parent):
        pad = {"padx": self.sp("s4")}
        top = tk.Frame(parent, bg=PANEL)
        top.pack(fill="x", pady=(self.sp("s3"), 0), **pad)
        self.header_switch = self._check(top, "套用红头（生成版头）", self.header_on)
        self.header_switch.pack(side="left")
        try:
            self.header_on.trace_add("write", lambda *a: self._header_toggled())
        except Exception:
            pass

        # 常用红头：下拉占满一行，操作按钮落到下一行右对齐（392px 栏宽里塞一行会被截断）
        row = tk.Frame(parent, bg=PANEL)
        row.pack(fill="x", pady=(self.sp("s3"), 0), **pad)
        tk.Label(row, text="常用红头", font=self.f_ui_s, fg=MUTED, bg=PANEL).pack(side="left")
        self.header_box = self._combo(row, [], 8)
        self.header_box.pack(side="left", fill="x", expand=True, padx=(self.sp("s2"), 0))
        self.header_box.bind("<<ComboboxSelected>>", self._header_picked)
        # 三颗并排（编辑/新建/模板）在 392px 栏里挤成一片：留「新建」，
        # 编辑与模板进「更多」——这两件事都是偶尔做一次。
        acts = tk.Frame(parent, bg=PANEL)
        acts.pack(fill="x", pady=(self.px(6), 0), **pad)
        hdr_menu = self._menu(acts)
        hdr_menu.add_command(label="编辑这个红头", command=self.edit_header)
        hdr_menu.add_command(label="从模板库选…", command=self.open_templates)
        # 两颗按钮先并进一个右对齐的小框：直接 pack 进 acts 时，
        # 后 pack 的那颗会把前面的挤成整行宽（Tk 的 side 对齐不给宽度分配）。
        actbox = tk.Frame(acts, bg=PANEL)
        actbox.pack(side="right")
        mt = self._button(actbox, "更多", None, level="secondary", size="s",
                          surface=PANEL, width=6)
        mt.pack(side="right")
        mt.bind("<Button-1>", lambda e: self._popup(hdr_menu, mt), add="+")
        self._plain_button(actbox, "新建", self.new_header).pack(
            side="right", padx=(0, self.px(6)))

        card = tk.Frame(parent, bg=LINE)
        card.pack(fill="x", pady=(self.sp("s3"), 0), **pad)
        self.preview = tk.Canvas(card, height=self.px(104), bg=PANEL, highlightthickness=0, bd=0)
        self.preview.pack(fill="x", padx=1, pady=1)
        self.preview.bind("<Button-1>", lambda e: self.edit_header())
        self.preview.bind("<Configure>", lambda e: self._draw_preview())

        self.header_note = tk.Label(parent, text="", font=self.f_ui_xs, fg=FAINT, bg=PANEL,
                                    anchor="w", justify="left", wraplength=self.px(348))
        self.header_note.pack(fill="x", pady=(self.sp("s2"), 0), **pad)

        tk.Label(parent, text="勾选则重排版头，不勾则保留原红头。",
                 font=self.f_ui_xs, fg=FAINT, bg=PANEL, anchor="w", justify="left",
                 wraplength=self.px(348)).pack(fill="x", pady=(self.px(6), 0), **pad)

        # 版记（抄送 / 印发机关 / 印发日期 / 末条线）：文头与文尾本来就是一块，
        # v2.28 起并进本页末尾，不再单开一格 tab
        self._build_tail(parent)

    # ---------------------------------------------------------------- 向导：步骤条（v6）
    def _build_steps(self):
        """顶部流程节点条：几何 / 四态 / 热区全在 gw_stepper，这里只挂上去。

        条高 56（≥1200）/ 48（更窄），由控件自己按宽度换档；条下 16 才开始正文。
        """
        wrap = tk.Frame(self.root, bg=PAPER)
        wrap.pack(fill="x", padx=self.px(28), pady=(self.sp("s4"), 0))
        self.step_wrap = wrap
        self.stepper = STEP.Stepper(wrap, self, WZ.STEP_NAMES, on_jump=self.jump_step)
        self.stepper.pack(fill="x")
        # 兼容旧引用（外部脚本早年取过这两个名字）
        self.stepsbar = self.stepper

    def _sync_steps(self):
        """节点状态只有一个来源：wiz.step + wiz.busy + 该步是否有错。"""
        st = getattr(self, "stepper", None)
        if st is None:
            return
        st.set_busy(self.wiz.busy)
        st.set_step(self.wiz.step)
        err = None
        if self.wiz.step == 1 and self.wiz.errors:
            err = 1
        elif self.wiz.step == 2 and self.wiz.errors.get("_run"):
            err = 2
        st.set_error(err)

    def _on_step_click(self, k):
        """旧入口保留：一律走 jump_step（节点条与动作条同一个转移）。"""
        self.jump_step(k)

    def jump_step(self, k):
        """点前序节点 = 跳回该步。转移交给状态机，界面只负责重画。"""
        if self.wiz.busy or k >= self.wiz.step:
            return
        ok, why = self.wiz.act("jump", to=k)
        if ok:
            self.show_step(self.wiz.step)
            if hasattr(self, "_refresh_struct"):
                self._refresh_struct()
        else:
            self._notify(why)

    # ---------------------------------------------------------------- 向导：动作条
    def show_step(self, k):
        order = ("sel", "style", "prev", "done")
        k = max(0, min(int(k), len(order) - 1))
        last = getattr(self, "_step_shown", None)
        self._step_shown = k
        self.pages[order[k]].tkraise()
        self._sync_steps()
        if k == 2:
            self._refresh_struct()
            self._refresh_verdict()
            # 刚排完进来（或从别处回到预览）时，缩放回 100%：
            # 100% 在这里就是"按窗口自适应"——纸面按画布反算 A4，窗口多大纸就多大。
            if last != 2:
                try:
                    self.pv.set_zoom(1.0)
                except Exception:
                    pass
        if k == 1:
            self._paint_sample()
        if k == 3:
            self._paint_done()
        self._refresh_actions()

    def _refresh_actions(self):
        """一屏一主按钮：文字随页变，位置不动。禁用不靠变淡，靠文案说清缺什么。"""
        k = self.wiz.step
        if k == 0:
            text = "下一步"
            ok, why = self.wiz.can_next()
        elif k == 1:
            # 第二步这一下只是"去预览"，真正排版的动词留给用户按下去的那颗按钮，
            # 所以文案与第一步统一叫「下一步」，不再写「开始排版」。
            text = "下一步"
            ok, why = self.wiz.can_start()
        elif k == 2:
            text = "导出"
            ok, why = self.wiz.can_export()
        else:
            text = "继续排版"
            ok, why = True, ""
        self._cta_state(text, SEAL if ok else PAPER)
        try:
            self.cta_lbl.configure(fg=ON_ACCENT if ok else MUTED)
            self.cta.configure(highlightthickness=0 if ok else self.px(1),
                               highlightbackground=LINE)
        except Exception:
            pass
        self._cta_ok = ok
        # 「上一步」与主按钮同一套按钮样式（描边），只是颜色压暗一档；
        # 到第一步就没有上一步可走，直接隐去而不是留一个灰字。
        # 迭代6：完成页也放行——「可以一直上一步」，回预览还能再导出/再改。
        show_back = k in (1, 2, 3)
        try:
            if show_back:
                self.back_btn.grid()
            else:
                self.back_btn.grid_remove()
        except Exception:
            pass
        try:
            self.back_btn.configure(cursor="hand2")
            self.back_lbl.configure(fg=MUTED, cursor="hand2")
        except Exception:
            pass
        self._why = why
        # 底栏只报"出错"这一类信息。校验几处需确认属于第三步的事，
        # 常驻在每一页左下角既占地方又和「上一步」挤在一起（v3.7.2 第 1 条）。
        msg, color, act = "", MUTED, None
        if not ok:
            # 第一步空列表不再常驻「先选一个文档」：拖放区和空态按钮已经说明了
            # 该做什么，底栏再写一遍只是噪音。禁用原因仍保留在主按钮悬停提示，
            # 用户主动点「下一步」时也仍会收到即时反馈。
            if not (k == 0 and not self.files):
                msg, color, act = (why or ""), SEAL, None
        elif getattr(self, "wiz", None) and any(
                f.get("status") == "失败" for f in self.files):
            msg, color, act = self._status_of()[0], SEAL, "log"
        self._status_action = act
        try:
            self.cta_tip.text = "" if ok else (why or "")
        except Exception:
            pass
        try:
            self._paint_adv_sum()
        except Exception:
            pass
        try:
            self.status_lbl.configure(text=msg, fg=color,
                                      cursor="hand2" if act else "arrow")
        except Exception:
            pass
        self._cta_state_text = text

    def _bind_undo_watch(self):
        """任何一步参数变更都记一笔（350ms 去抖）。只看事件源是否落在第二步内。"""
        for seq in ("<ButtonRelease-1>", "<<ComboboxSelected>>", "<KeyRelease>",
                    "<FocusOut>"):
            try:
                self.root.bind(seq, self._on_param_event, add="+")
            except Exception:
                pass

    def _in_style_page(self, w):
        page = (getattr(self, "pages", None) or {}).get("style")
        while w is not None:
            if w is page:
                return True
            w = getattr(w, "master", None)
        return False

    def _on_param_event(self, e=None):
        try:
            if e is not None and self._in_style_page(getattr(e, "widget", None)):
                self._snap_later()
        except Exception:
            pass

    def _on_undo_key(self, e=None):
        w = self.root.focus_get()
        if isinstance(w, (tk.Entry, tk.Text)) and w is not None:
            return None
        return self.undo_style()

    def _alt_step(self, d):
        """Alt+←/→ 翻步。用 Alt 不用 Ctrl：Ctrl+← 在输入框里是跳词。"""
        w = self.root.focus_get()
        if isinstance(w, (tk.Entry, tk.Text)):
            return "break"
        if d < 0:
            self.step_back()
        elif self.wiz.step == 0:
            self.step_next()
        return "break"

    def step_back(self):
        ok, why = self.wiz.act("back")
        if ok:
            self.show_step(self.wiz.step)
        else:
            self._notify(why)

    def step_next(self):
        ok, why = self.wiz.act("next")
        if ok:
            self.show_step(self.wiz.step)
        else:
            self._notify(why)
            self._refresh_actions()

    def _cta_fire(self):
        if self.running:
            return
        if not getattr(self, "_cta_ok", True):
            self._notify(getattr(self, "_why", "") or "还不能继续")
            return
        k = self.wiz.step
        if k == 0:
            self.step_next()
        elif k == 1:
            self._style_forward()
        elif k == 2:
            # 第三步的「导出」只管一件事：把已排好的 docx 另存到你指定的位置。
            # 以前这里顺手调 start() 再排一遍——start() 看到没有"待排"文件就直接
            # 返回，还把页位拽回第二步，于是点了导出等于什么都没发生。
            self.export_result()
        else:
            # 完成页只有一条路：清空列表、回第一步重新开始
            self.restart_all()

    def _style_forward(self):
        """第二步主按钮「下一步」：结果还在且配置没改就直接回预览；否则重排。

        迭代6 修的断点：预览「上一步」回到这里后再点「下一步」，旧代码只走
        start()，文件全是「已完成」→ todo 为空 → 直接 return，wiz.busy 却已经
        置上——按钮看着能点，实际哪也去不了。现在先试 resume（放行已有结果），
        不行才重排；重排前把可排文件打回「待排」，跑不起来就把 busy 放掉。
        """
        wiz = self.wiz
        ok, _why = wiz.act("resume")
        if ok:
            self.show_step(wiz.step)
            return
        # 需要排版（还没排过 / 改过配置 / 回第一步清过结果）：重置待排再跑
        ok, why = wiz.act("start")
        if not ok:
            self._notify(why or "还不能排版")
            self._refresh_actions()
            return
        self.start()
        if not self.running and wiz.busy:
            # start() 提前返回（没有待排文件等）——busy 归还，别把「下一步」卡死
            wiz.act("cancel")
            self._refresh_actions()

    def export_result(self, path=None):
        """第三步「导出」：另存已排好的 docx。path 为空时弹保存框。"""
        if not self.files:
            self._notify("还没有可导出的文件")
            return False
        cur = min(self.wiz.current, len(self.files) - 1)
        f = self.files[cur]
        ok, why = self.wiz.can_export()
        if not ok:
            self._notify(why)
            return False
        src = f.get("out") or ""
        if not src or not os.path.exists(src):
            self._notify("找不到排版结果，请重新排版")
            return False
        if path is None:
            name = os.path.splitext(os.path.basename(src))[0]
            path = filedialog.asksaveasfilename(
                parent=self.root, title="导出排版结果",
                defaultextension=".docx", initialfile=name + ".docx",
                initialdir=self._export_dir_for(f),
                filetypes=[("Word 文档", "*.docx")])
            if not path:
                return False
        pdf_dst = None
        try:
            path = os.path.abspath(path)
            if os.path.abspath(src) != path:
                shutil.copy2(src, path)
            # 「同时导出 PDF」的稿子在工作区里有同名 PDF：导出时一起带到成品旁边
            pdf_src = C.sibling_pdf(src)
            if pdf_src:
                pdf_dst = os.path.splitext(path)[0] + ".pdf"
                if os.path.abspath(pdf_src) != os.path.abspath(pdf_dst):
                    shutil.copy2(pdf_src, pdf_dst)
        except Exception as ex:
            self._notify("导出失败：%s" % ex, "err")
            return False
        self.wiz.exported[cur] = path
        # 迭代18（质检 Q3）：文件条目上也记一份导出路径，供更新前「未导出拦截」判断
        f["exported_path"] = path
        self._log("已导出：%s%s" % (path, "（含同名 PDF）" if pdf_dst else ""), "ok")
        self._notify("已导出 %s" % os.path.basename(path), "ok")
        # 导出成功 = 这一批做完了：进第 4 步「完成」，节点条上的终点亮起来
        try:
            self.wiz.act("export", out=path)
            self.show_step(3)
        except Exception:
            self._refresh_actions()
        return True

    def _back_hover(self, on):
        if self.wiz.step not in (1, 2, 3):
            return
        try:
            self.back_btn.configure(highlightbackground=SEAL if on else LINE,
                                    bg=DOCK if on else PAPER)
            self.back_lbl.configure(fg=INK if on else MUTED, bg=DOCK if on else PAPER)
        except Exception:
            pass

    # ---------------------------------------------------------------- 第一步：拖放区
    def _build_drop(self, parent):
        p = self.px
        box = tk.Frame(parent, bg=PAPER, height=p(208))
        box.grid(row=0, column=0, sticky="ew", pady=(0, self.sp("s4")))
        box.grid_propagate(False)
        self.drop_box = box
        box.columnconfigure(0, weight=1)
        box.rowconfigure(0, weight=1)
        cv = tk.Canvas(box, bg=PAPER, highlightthickness=0, bd=0, cursor="hand2",
                       height=p(208))
        cv.grid(row=0, column=0, sticky="nsew")
        self.drop_cv = cv
        self._drop_hover = False
        cv.bind("<Configure>", lambda e: self._paint_drop())
        # 整块可点：但「用示例稿试一次」是画布上的一个图元，
        # 画布级 <Button-1> 不会因为图元 tag 绑定 return "break" 就停下
        # （Tk 里 tag 绑定只拦同一图元上的后续绑定）。所以在这里先判一次：
        # 点中的是不是那行示例字，是就交给它自己处理，别再弹文件选择窗。
        cv.bind("<Button-1>", self._drop_click)
        # 示例入口的可点热区（画布坐标矩形），由 _paint_drop 每次重绘时刷新。
        # 用矩形范围判定而非逐图元 tag：Tk 的 tag_bind 与控件级绑定顺序在不同
        # 平台/事件源下不一致，且 find_overlapping 的 1px 容差在热区边缘会漏判，
        # 表现为「点示例却弹出选择文件窗」（历史反复复现）。矩形判定最稳。
        self._demo_hitbox = None
        cv.bind("<Enter>", lambda e: self._drop_in(True))
        cv.bind("<Leave>", lambda e: self._drop_in(False))
        try:
            cv.drop_target_register("DND_Files")
            cv.dnd_bind("<<Drop>>", self._on_drop)
            cv.dnd_bind("<<DropEnter>>", lambda e: self._drop_dnd(True))
            cv.dnd_bind("<<DropLeave>>", lambda e: self._drop_dnd(False))
            self._dnd_ready = True
        except Exception as exc:
            self._dnd_ready = False
            self._log("拖放组件未就绪（%s）：仍可用「添加文件」" % exc, "dim")

    def _drop_click(self, event):
        """整块可点，但「用示例稿试一次」是画布上的一个入口，绝不能误弹选择文件窗。

        历史四修：先是用 "current"（只在鼠标移动时更新，直接点常为空）→ 弹窗；
        再改 find_overlapping 逐图元反查（1px 容差，点在热区外缘 ±2px 仍漏判）→ 弹窗；
        三改「矩形命中盒」后仍偶发：同一次点击会先走 tag 绑定里的 open_demo，
        加稿触发 _refresh_rows → _paint_drop 把命中盒清成 None、图元也删光，
        随后本函数再跑时两路判据都空 → 落到 add_files() 弹选择文件窗。
        现在：open_demo 一进门就打时间戳，本函数开头先看时间戳——孪生绑定已
        处理过的那次点击直接吞掉，什么都不弹。不依赖图元、不依赖命中盒存续。
        """
        # 同一次点击的孪生绑定（tag_bind 与画布绑定各触发一次）已在 open_demo
        # 里记过账：这次直接吞掉，绝不能落到「弹文件选择窗」。
        if time.time() - getattr(self, "_demo_fired", 0) < 0.25:
            return "break"
        cv = self.drop_cv
        try:
            x = event.x if event is not None else 0
            y = event.y if event is not None else 0
        except Exception:
            x, y = 0, 0
        # 第一判据：示例入口命中盒（矩形范围 + 容差），最稳
        hb = getattr(self, "_demo_hitbox", None)
        if hb and hb[0] <= x <= hb[2] and hb[1] <= y <= hb[3]:
            self.open_demo()
            return "break"
        # 第二判据：保留逐图元反查作兜底（例如绘制与点击之间的一次竞态）
        try:
            hits = cv.find_overlapping(x - 1, y - 1, x + 1, y + 1)
        except Exception:
            hits = ()
        for item in hits:
            if "demo" in cv.gettags(item):
                self.open_demo()
                return "break"
        self.add_files()
        return "break"

    def _sync_drop_box(self):
        """有稿子之后，入口压成一条：首屏那块大拖放区留着 208 高只会把列表推下去。"""
        box = getattr(self, "drop_box", None)
        cv = getattr(self, "drop_cv", None)
        if box is None or cv is None:
            return
        h = self.px(84)
        if not self.files:
            # 空态：入口就是这一页唯一的东西，让它吃掉大半页高，
            # 虚线框自然落在视觉中央；有稿子后压成一条 84
            h = self.px(208)
            try:
                avail = box.master.winfo_height()
            except Exception:
                avail = 0
            if avail > self.px(420):
                h = max(self.px(260), min(avail - self.px(110), self.px(430)))
        try:
            box.configure(height=h)
            cv.configure(height=h)
        except Exception:
            pass
        self._paint_drop()

    def _flash_add(self):
        """空批次被拦下时，把入口闪一下，让人知道该点哪儿"""
        cv = getattr(self, "drop_cv", None)
        if cv is None:
            return
        self._drop_hover = True
        self._paint_drop()

        def back():
            self._drop_hover = False
            self._paint_drop()

        try:
            self.root.after(650, back)
        except Exception:
            pass

    def _drop_in(self, on):
        """鼠标进区只加深边框；真的把文件拖进来（DND）才转红。两者不是一回事。"""
        if getattr(self, "_drop_near", False) != on:
            self._drop_near = on
            self._paint_drop()

    def _drop_dnd(self, on):
        if getattr(self, "_drop_hover", False) != on:
            self._drop_hover = on
            self._paint_drop()

    def _paint_drop(self):
        cv = getattr(self, "drop_cv", None)
        if cv is None:
            return
        w, h = cv.winfo_width(), cv.winfo_height()
        if w < 60 or h < 60:
            return
        p = self.px
        cv.delete("all")
        self._demo_hitbox = None  # 重绘先清空，空态下面若画了示例再赋值
        hot = getattr(self, "_drop_hover", False)
        near = getattr(self, "_drop_near", False)
        if self.files:
            # 有稿子：压成一条"再加一份"的入口，不再占半屏
            bw, bh = w - p(2), h - p(8)
            cv.create_rectangle(p(1), p(4), bw, p(4) + bh,
                                outline=SEAL if hot else (STRONG if near else LINE),
                                dash=(p(5), p(4)), width=max(1, p(1)))
            cv.create_text(w // 2, p(4) + bh / 2,
                           text="＋ 添加文件　　把文档拖到这里也行",
                           font=self.f_ui_s, fill=MUTED if not hot else INK)
            return
        # 虚线框内缩成一张"入纸口"：定宽 520、定高 260，居中。
        # 之前铺满整块，看着像一张红色围栏，反而压住了标题
        bw = min(p(520), w - p(48))
        bh = min(p(260), h - p(48))
        x0, y0 = (w - bw) // 2, (h - bh) // 2
        x1, y1 = x0 + bw, y0 + bh
        cv.create_rectangle(x0, y0, x1, y1,
                            outline=SEAL if hot else (STRONG if near else LINE),
                            dash=(p(5), p(4)), width=max(1, p(1)))
        cx, cy = w // 2, (y0 + y1) // 2
        # 两行就够：动作 + 入口。扩展名清单与「50MB」是解释性文字，
        # 只有真的拖进来不支持的东西时才需要说（那时才出提示）
        cv.create_text(cx, cy - p(16), text="把文档拖进来", font=self.f_ui_b, fill=INK,
                       width=bw - p(40))
        cv.create_text(cx, cy + p(18), text="或点此选择", font=self.f_ui_xs, fill=MUTED,
                       width=bw - p(40))
        # 第一次用的人手上常常没有"格式乱"的稿子，给一份现成的：
        # 一行文字入口，字号与上一行一致，不抢主入口的位置
        demo = cv.create_text(cx, cy + p(52), text="用示例稿试一次 → ",
                              font=self.f_ui_xs, fill=MUTED, width=bw - p(40),
                              tags=("demo",))
        # 文字底下垫一块同色热区：只靠文字那几像素高，点偏一点就落到画布上，
        # 于是又被当成「点空白」弹选择文件窗。热区给足高度，命中才稳。
        bb = cv.bbox(demo)
        if bb:
            pad_x, pad_y = p(14), p(10)
            hx0, hy0 = bb[0] - pad_x, bb[1] - pad_y
            hx1, hy1 = bb[2] + pad_x, bb[3] + pad_y
            hot_rect = cv.create_rectangle(hx0, hy0, hx1, hy1,
                                          outline="", fill=PAPER, tags=("demo",))
            cv.tag_lower(hot_rect, demo)
            # 命中盒比可见热区再外扩 10px：人手点文字行附近时不因差几个像素
            # 落到「点空白=选择文件」分支。这是本 bug 反复复现的根治点。
            self._demo_hitbox = (hx0 - p(10), hy0 - p(10),
                                 hx1 + p(10), hy1 + p(10))
        else:
            self._demo_hitbox = None
        cv.tag_bind("demo", "<Button-1>", lambda e: (self.open_demo(), "break")[1])
        cv.tag_bind("demo", "<Enter>", lambda e: cv.configure(cursor="hand2"))
        cv.tag_bind("demo", "<Leave>", lambda e: cv.configure(cursor=""))

    # ---------------------------------------------------------------- 第二步：小样
    def _build_sample(self, parent):
        p = self.px
        box = tk.Frame(parent, bg=PANEL, highlightbackground=LINE, highlightthickness=1,
                       width=p(400))
        box.grid(row=0, column=1, sticky="nsew")
        box.grid_propagate(False)
        tk.Label(box, text="版面小样", font=self.f_ui_b, fg=INK, bg=PANEL,
                 anchor="w").pack(fill="x", padx=self.sp("s4"),
                                  pady=(self.sp("s4"), self.px(2)))
        self.sample_hint = tk.Label(box, text="", font=self.f_ui_xs, fg=FAINT,
                                    bg=PANEL, anchor="w")
        self.sample_hint.pack(fill="x", padx=self.sp("s4"))
        self.sample_cv = tk.Canvas(box, bg=PANEL, highlightthickness=0, bd=0,
                                   width=p(357), height=p(505))
        self.sample_cv.pack(pady=(self.sp("s4"), 0))
        self._sample_job = None
        self._paint_sample()

    def _sample_later(self):
        """300ms 去抖：拖滑块不会每毫秒重画一遍小样。"""
        if self._sample_job:
            try:
                self.root.after_cancel(self._sample_job)
            except Exception:
                pass
        self._sample_job = self.root.after(300, self._paint_sample)

    def _paint_sample(self):
        cv = getattr(self, "sample_cv", None)
        if cv is None:
            return
        self._sample_job = None
        p = self.px
        cv.delete("all")
        W, H = p(357), p(505)
        cv.create_rectangle(0, 0, W, H, fill=DOC_PAPER, outline=LINE)
        # 版心：A4 210×297 → 357×505 是 1.7 倍缩小，边距按同一比例缩
        try:
            top = float(self.wiz.style.get("top", 37))
            bottom = float(self.wiz.style.get("bottom", 35))
            left = float(self.wiz.style.get("left", 28))
            right = float(self.wiz.style.get("right", 26))
        except Exception:
            top, bottom, left, right = 37, 35, 28, 26
        k = W / 210.0
        x0, y0 = left * k, top * k
        x1, y1 = W - right * k, H - bottom * k
        cv.create_rectangle(x0, y0, x1, y1, outline=LINE, dash=(p(3), p(3)))
        title = (self.wiz.files[self.wiz.current].get("title") if
                 self.wiz.current < len(self.wiz.files) else "") or "关于做好年度工作的通知"
        inner_w = max(40, int(x1 - x0))
        cv.create_text((x0 + x1) / 2, y0 + p(14), text=title, font=self.f_song_s,
                       fill=DOC_INK, width=inner_w)
        body_y = y0 + p(40)
        indent = int(float(self.wiz.style.get("indent", 2) or 2) * 8)
        lines = ("各部门：", "为做好本年度有关工作，现就有关事项通知如下。",
                 "一、总体要求", "坚持问题导向，压实各方责任。")
        # 每段画完立刻量 bbox，按实际高度落下一段：写死行距一定会在换行处叠字
        y = body_y
        for i, ln in enumerate(lines):
            ind = p(indent) if i >= 1 else 0
            if y > y1 - p(18):
                break
            it = cv.create_text(x0 + ind, y, text=ln, font=self.f_song_s, fill=DOC_INK,
                                anchor="nw", width=max(40, int(inner_w - ind)))
            bb = cv.bbox(it)
            y = (bb[3] if bb else y) + p(5)
        cv.create_text((x0 + x1) / 2, H - bottom * k / 2,
                       text=str(self.wiz.style.get("page_fmt", "— 1 —")).replace("1", "1"),
                       font=self.f_ui_xs, fill=DOC_INK)
        # 这里原写「行距 28.99 pt · 首行缩进 2 字」——同一屏左边表单里就是这两个值，
        # 抄一遍只是噪音。小样只用眼睛说话。

    # ---------------------------------------------------------------- 第三步：结构
    def _build_struct(self, parent):
        p = self.px
        panel = tk.Frame(parent, bg=PANEL, highlightbackground=LINE, highlightthickness=1)
        panel.grid(row=0, column=0, sticky="nsew", padx=(0, self.sp("s4")))
        self.struct_panel = panel
        # 这一栏现在是三件事：换稿子（本文档）、看它被判成什么、就地改判。
        # 换稿必须在结果页能做——否则查看第 2 份结果要走回第一步。
        hdr = tk.Frame(panel, bg=PANEL)
        hdr.pack(fill="x", padx=self.sp("s4"), pady=(self.sp("s4"), self.px(2)))
        tk.Label(hdr, text="文档", font=self.f_ui_b, fg=INK, bg=PANEL,
                 anchor="w").pack(side="left")
        # 整栏可收起：只留预览的时候，纸能多吃 300px 宽。
        # 收起后左侧冒出一条竖窄条「文 档」，点一下就回来。
        self.struct_toggle = tk.Label(hdr, text="‹ 收起", font=self.f_ui_xs, fg=FAINT,
                                      bg=PANEL, cursor="hand2")
        self.struct_toggle.pack(side="right")
        self.struct_toggle.bind("<Button-1>", lambda e: self._toggle_struct(True))
        self.struct_toggle.bind("<Enter>", lambda e: self.struct_toggle.configure(fg=INK))
        self.struct_toggle.bind("<Leave>", lambda e: self.struct_toggle.configure(fg=FAINT))
        self.doc_box = tk.Frame(panel, bg=PANEL)
        self.doc_box.pack(fill="x", padx=self.sp("s2"))
        tk.Frame(panel, bg=HAIR, height=1).pack(fill="x", padx=self.sp("s4"),
                                               pady=(self.px(8), 0))
        tk.Label(panel, text="结构", font=self.f_ui_b, fg=INK, bg=PANEL,
                 anchor="w").pack(fill="x", padx=self.sp("s4"),
                                  pady=(self.px(10), self.px(2)))
        self.struct_hint = tk.Label(panel, text="尚未排版", font=self.f_ui_xs, fg=FAINT,
                                    bg=PANEL, anchor="w")
        self.struct_hint.pack(fill="x", padx=self.sp("s4"))
        tk.Frame(panel, bg=HAIR, height=1).pack(fill="x", padx=self.sp("s4"),
                                               pady=(self.px(8), 0))
        body = tk.Frame(panel, bg=PANEL)
        body.pack(fill="both", expand=True, pady=(self.px(4), 0))
        self.struct_scroll = Scroll(body, PANEL, app=self)
        self.struct_scroll.pack(fill="both", expand=True)
        self.struct_inner = self.struct_scroll.inner
        self._struct_tree_rows = []
        # 收起态的窄条（默认不显示）
        rail = tk.Frame(parent, bg=PANEL, width=p(26), highlightbackground=LINE,
                        highlightthickness=1, cursor="hand2")
        rail.grid_propagate(False)
        lab = tk.Label(rail, text="文\n档", font=self.f_ui_xs, fg=MUTED, bg=PANEL,
                       justify="center", cursor="hand2")
        lab.pack(expand=True)
        for w in (rail, lab):
            w.bind("<Button-1>", lambda e: self._toggle_struct(False))
        self.struct_rail = rail
        self.struct_collapsed = False

    def _toggle_struct(self, collapse=None):
        """收起 / 展开第三步左边的「文档与结构」栏。"""
        want = (not getattr(self, "struct_collapsed", False)) if collapse is None \
            else bool(collapse)
        self.struct_collapsed = want
        p3 = self.pages["prev"]
        try:
            if want:
                self.struct_panel.grid_remove()
                p3.columnconfigure(0, minsize=0)
                self.struct_rail.grid(row=0, column=0, sticky="nsw",
                                      padx=(0, self.sp("s2")))
            else:
                self.struct_rail.grid_remove()
                self.struct_panel.grid(row=0, column=0, sticky="nsew",
                                       padx=(0, self.sp("s4")))
                p3.columnconfigure(0, minsize=self.px(300))
        except Exception:
            pass
        self._log("左栏已收起。" if want else "左栏已展开。", "dim")

    # ---------------------------------------------------------------- 第四步：完成
    def _build_done(self, page):
        """完成页：一句「排版完成」+ 这次排了几份、放在哪，再提示下一步只剩一件事。

        这一页刻意做得很空：走到这里用户已经不需要任何参数、不需要预览，
        他只想知道"成了没有、文件在哪、还能不能再排一批"。
        """
        page.columnconfigure(0, weight=1)
        wrap = tk.Frame(page, bg=PAPER)
        wrap.grid(row=0, column=0, sticky="n", pady=(self.sp("s8"), 0))
        self.done_wrap = wrap
        tk.Label(wrap, text="排版完成", font=self.f_song_xl, fg=INK,
                 bg=PAPER).pack()
        self.done_sum = tk.Label(wrap, text="", font=self.f_ui_s, fg=MUTED, bg=PAPER,
                                 justify="center")
        self.done_sum.pack(pady=(self.sp("s3"), 0))
        self.done_files = tk.Frame(wrap, bg=PAPER)
        self.done_files.pack(pady=(self.sp("s5"), 0), fill="x")
        self.done_hint = tk.Label(wrap, text="点右下「继续排版」回到第一步，列表会清空。",
                                  font=self.f_ui_xs, fg=FAINT, bg=PAPER)
        self.done_hint.pack(pady=(self.sp("s5"), 0))

    def _paint_done(self):
        n = len([f for f in getattr(self, "files", []) if f.get("out")])
        total = len(getattr(self, "files", []))
        try:
            self.done_sum.configure(
                text=("这 %d 份已排好，可以直接交稿。" % n) if n else "没有生成任何结果。")
        except Exception:
            pass
        box = getattr(self, "done_files", None)
        if box is None:
            return
        for w in box.winfo_children():
            w.destroy()
        for f in getattr(self, "files", [])[:8]:
            out = f.get("out") or ""
            row = tk.Frame(box, bg=PAPER)
            row.pack(fill="x", pady=(0, self.px(6)))
            tk.Label(row, text="✓" if out else "·", font=self.f_ui_s,
                     fg=OK_GREEN if out else FAINT, bg=PAPER, width=2).pack(side="left")
            tk.Label(row, text=os.path.basename(out or f["path"]), font=self.f_ui_s,
                     fg=INK if out else FAINT, bg=PAPER, anchor="w").pack(side="left")
            if out:
                tk.Label(row, text="所在目录", font=self.f_ui_xs, fg=SEAL, bg=PAPER,
                         cursor="hand2").pack(side="left", padx=(self.sp("s4"), 0))
                row.winfo_children()[-1].bind(
                    "<Button-1>", lambda e, p=out: self._safe_open(os.path.dirname(p)))
        if total > 8:
            tk.Label(box, text="…另有 %d 份" % (total - 8), font=self.f_ui_xs,
                     fg=FAINT, bg=PAPER).pack(anchor="w")

    def restart_all(self):
        """回到第一步并清空列表（完成页的唯一出路）。"""
        self.wiz.act("again")
        self.sel_idx = -1
        self.wiz.current = 0
        # 第一步的清单是 self.inner（_refresh_rows 重画），第三步的是 doc_box
        # （_refresh_docs）。两处都要刷：只刷后者时，回到第一步会留下一屏
        # 「待排文件 3」的旧行，跟空列表自相矛盾。
        for fn in ("_refresh_rows", "_refresh_docs"):
            try:
                getattr(self, fn)()
            except Exception:
                pass
        try:
            self._sync_drop_box()
        except Exception:
            pass
        try:
            self.pv.idle("尚未排版", "把 Word 公文拖进来，或点上面的「添加文件」")
        except Exception:
            pass
        # 迭代8：一件事彻底做完、回到第一步时才清缓存（预览 PDF、改判试排稿、
        # 转换中间目录）。排版历史、设置、日志按用户要求保留。
        self._purge_transient()
        self._log("列表已清空，回到第一步。", "dim")
        self.show_step(0)

    def _refresh_docs(self):
        box = getattr(self, "doc_box", None)
        if box is None:
            return
        for w in box.winfo_children():
            w.destroy()
        if not self.files:
            return
        for i, f in enumerate(self.files):
            cur = (i == self.wiz.current)
            row = tk.Frame(box, bg=HAIR if cur else PANEL)
            row.pack(fill="x", pady=(0, self.px(1)))
            if cur:
                tk.Frame(row, bg=SEAL, width=self.px(2)).pack(side="left", fill="y")
            nm = os.path.basename(f["path"])
            # 只给「出过事」的稿子加标记。原来按 f.get("ok") 判，未排的稿子一律
            # 被标成「（未成）」，等于把"还没做"说成"做坏了"。
            flag = "（失败）" if f.get("status") == "失败" else ""
            lab = tk.Label(row, text="%s%s" % (nm, flag), font=self.f_ui_s,
                           fg=INK if cur else MUTED,
                           bg=HAIR if cur else PANEL, anchor="w",
                           justify="left", wraplength=self.px(232))
            num = tk.Label(row, text=str(i + 1), font=self.f_ui_xs, fg=FAINT,
                           bg=HAIR if cur else PANEL, width=2, anchor="e")
            num.pack(side="left", padx=(0, self.px(4)),
                     pady=(self.px(5), self.px(5)))
            lab.pack(side="left", fill="x", expand=True,
                     padx=(0, self.sp("s2")),
                     pady=(self.px(4), self.px(4)))
            for w in (row, lab, num):
                w.bind("<Button-1>", lambda e, k=i: self._switch_doc(k))
                w.bind("<Button-3>", lambda e, k=i: self._row_menu(k, e))
            Tooltip(lab, nm, self)

    def _switch_doc(self, i):
        """结果页换稿：只换看哪一份，不动已排好的结果"""
        if not (0 <= i < len(self.files)) or i == self.wiz.current:
            return
        self.wiz.current = i
        self.sel_idx = i
        self._refresh_docs()
        self._refresh_struct()
        self._refresh_verdict()
        self._paint_result_preview()

    def _paint_result_preview(self):
        i = self.wiz.current
        if not (0 <= i < len(self.files)):
            return
        f = self.files[i]
        out = f.get("out")
        try:
            if out and os.path.exists(out):
                self.pv.col_path = ""
                self.pv.show(out, os.path.basename(f["path"]), "排版结果")
            else:
                self.pv.show(f["path"], os.path.basename(f["path"]), "原稿")
        except Exception:
            pass

    def _refresh_struct(self):
        inner = getattr(self, "struct_inner", None)
        if inner is None:
            return
        for w in inner.winfo_children():
            w.destroy()
        self._struct_tree_rows = []
        self._refresh_docs()
        rows = self._outline_current()
        self._struct_cache = rows
        if not rows:
            # 标题「结构」已经说明了这一栏是什么，空栏就让它空着：
            # v6 之前这里是「标题 + 正文」两句「尚未排版」，与纸面、底栏凑成四遍。
            self.struct_hint.configure(text="")
            return
        self.struct_hint.configure(text="共 %d 段 · 点击对应结构可调整" % len(rows))
        # 上面这句常驻文字已经把「可以点、点了能调」说清楚了，不再给 hint 挂浮层：
        # 迭代8 反馈的「提示重复、黑框挡住目录」多半来自一行多 tooltip 叠加。
        # 目录采用「序号 + 类型 + 摘要 + 箭头」。类型显式写出来，不再只靠
        # 缩进猜层级；整行可点并有悬停反馈，让「可以调整」在点击前就能被发现。
        short_kind = {
            "title": "标题", "title_cont": "标题", "zhusong": "主送",
            "h1": "一级", "h2": "二级", "h3": "三级", "h4": "四级",
            "body": "正文", "attach": "附件", "attach_cont": "附件",
            "attach_page": "附件", "attach_title": "附件", "sign": "署名",
            "date": "日期", "note": "附注", "passed": "说明",
            "figure": "图片", "roster": "名单",
        }
        heading_depth = 0
        for r in rows[:80]:
            kind = r.get("kind") or "body"
            if kind in ("h1", "h2", "h3", "h4"):
                heading_depth = int(kind[1])
                lvl = heading_depth - 1
            elif kind in ("body", "roster"):
                lvl = heading_depth
            else:
                heading_depth = 0 if kind in ("title", "title_cont") else heading_depth
                lvl = 0
            # 最多三级缩进，给类型标签和摘要留足空间。
            ind = self.px(T.ZONE["tree_indent"]) * min(lvl, 3)
            wrap = tk.Frame(inner, bg=PANEL, height=self.px(T.ZONE["tree_row"]),
                            cursor="hand2")
            wrap.pack(fill="x", pady=(0, self.px(1)))
            wrap.pack_propagate(False)
            num = tk.Label(wrap, text="%02d" % (r.get("i", 0) + 1),
                           font=self.f_ui_xs, fg=FAINT, bg=PANEL,
                           anchor="e", width=3, cursor="hand2")
            num.pack(side="left", padx=(self.sp("s2"), self.px(3)))
            is_heading = kind in ("title", "title_cont", "h1", "h2", "h3", "h4")
            badge = tk.Label(wrap, text=short_kind.get(kind, kind[:2]),
                             font=self.f_ui_xs, fg=SEAL if r.get("fixed") else
                             (INK if is_heading else MUTED),
                             bg=HAIR if is_heading else PANEL,
                             width=4, anchor="center", cursor="hand2")
            badge.pack(side="left", padx=(ind, self.px(6)), pady=self.px(3))
            arrow = tk.Label(wrap, text="›", font=self.f_ui_s, fg=FAINT,
                             bg=PANEL, cursor="hand2")
            arrow.pack(side="right", padx=(0, self.sp("s2")))
            txt = (r.get("text") or "（图片段）").strip()
            room = max(self.px(70), self.px(142) - ind)
            lab = tk.Label(wrap, text=elide(txt, self.tk_ui_xs, room),
                           font=self.f_ui_xs, fg=INK if is_heading else MUTED,
                           bg=PANEL, anchor="w", cursor="hand2")
            lab.pack(side="left", fill="x", expand=True)
            parts = (wrap, num, badge, arrow, lab)
            for w in parts:
                w.bind("<Button-1>", lambda e, k=r.get("i", 0): self._struct_menu(k))

            def hover(on, widgets=parts, heading=is_heading, arrow=arrow):
                for w in widgets:
                    try:
                        w.configure(bg=HAIR if on else PANEL)
                    except Exception:
                        pass
                if on:
                    arrow.configure(fg=SEAL)
                else:
                    arrow.configure(fg=FAINT)
                    if heading:
                        badge.configure(bg=HAIR)

            wrap.bind("<Enter>", lambda e, fn=hover: fn(True))
            wrap.bind("<Leave>", lambda e, fn=hover: fn(False))
            # 迭代8：一行最多一个提示，且只在摘要被省略时给出全文。
            # 不再挂「点击调整这一段的类型」——标题/正文这类条目本来就一眼
            # 看得懂是什么，重复弹同样的黑框只会挡住下面的目录行。
            if elide(txt, self.tk_ui_xs, room) != txt:
                Tooltip(lab, txt, self)
            self._struct_tree_rows.append((wrap, badge, lab, arrow))
        if len(rows) > 80:
            tk.Label(inner, text="另有 %d 段，可在文档中继续查看" % (len(rows) - 80),
                     font=self.f_ui_xs, fg=FAINT, bg=PANEL, anchor="w").pack(
                fill="x", padx=self.sp("s3"), pady=self.sp("s2"))

    def _outline_current(self):
        """按当前文件现解析一遍大纲。结构行可改判，改判只影响排版不改原文。"""
        i = self.wiz.current
        if not (0 <= i < len(self.files)):
            return []
        f = self.files[i]
        if f.get("block") not in ("A", "B"):
            return []
        try:
            return E.outline(f["path"], self.collect_cfg(), log=lambda *a: None,
                             overrides=self.overrides.get(f["path"])) or []
        except Exception:
            return []

    # ---------------------------------------------------------------- 第三步：结论
    def _build_verdict(self, parent):
        """v3.7 起右栏不再常驻校验结论（见 _build 第三步注释）。
        方法保留为空壳：外部脚本或旧调用打到这里不该炸，也不该再画出面板。"""
        self.verdict_panel = None
        self.verdict_hint = None
        self.verdict_body = None
        self.verdict_btn = None

    # ---------------------------------------------------------------- 校验入口
    def _refresh_check_link(self):
        pv = getattr(self, "pv", None)
        if pv is None:
            return
        i = self.wiz.current
        rep = None
        if 0 <= i < len(self.files):
            rep = self.files[i].get("check")
        if rep is None:
            pv.set_check("")
            return
        items = getattr(rep, "items", []) or []
        bad = len([x for x in items if x.get("level") == C.ERR])
        txt = ("校验 %d 项" % len(items)) if items else "校验"
        txt += ("　·　%d 处需改 →" % bad) if bad else "　·　无不合规 →"
        pv.set_check(txt, (i, self.files[i].get("out") or self.files[i]["path"]))

    def _open_check_sheet(self, idx=None, path=None):
        """二级窗：格式校验清单。预览右上角与底栏状态都从这里进。"""
        rep = None
        if idx is not None and 0 <= idx < len(self.files):
            rep = self.files[idx].get("check")
            path = path or self.files[idx].get("out") or self.files[idx]["path"]
        if rep is None:
            worst = None
            for f in self.files:
                r = f.get("check")
                if r is None:
                    continue
                score = r.count(C.ERR) * 10 + r.count(C.WARN)
                if worst is None or score > worst[0]:
                    worst = (score, r, f.get("out") or f["path"])
            if worst:
                rep, path = worst[1], worst[2]
        if rep is None:
            self._notify("这份还没校验：先排一次，或按 F6")
            return
        CheckDialog(self, rep, path)

    def _refresh_verdict(self):
        """校验结论已移到二级窗（格式校验清单）与底栏一句状态；
        这里只负责把预览右上角那枚「校验 N 项 →」刷新一下，不再画一块面板。"""
        self._refresh_check_link()
        body = getattr(self, "verdict_body", None)
        if body is None:
            return
        for w in body.winfo_children():
            w.destroy()
        rep = None
        if self.wiz.current < len(self.files):
            rep = self.files[self.wiz.current].get("check")
        if rep is None:
            # 没跑过校验就写明，别留一块只有标题的空面板
            self.verdict_hint.configure(text="尚未校验", fg=FAINT)
            tk.Label(body, text="排版后自动校验。\nF6 可单独校验这一份",
                     font=self.f_ui_xs, fg=FAINT, bg=PANEL, anchor="w",
                     justify="left").pack(
                fill="x", padx=self.sp("s4"), pady=self.px(6))
            return
        items = getattr(rep, "items", []) or []
        bad = [x for x in items if x.get("level") == C.ERR]
        warn = [x for x in items if x.get("level") == C.WARN]
        self.verdict_hint.configure(
            text="%d 项　不合规 %d　提示 %d" % (len(items), len(bad), len(warn)))
        self.verdict_hint.configure(wraplength=self.px(268), justify="left")
        show = (bad or warn)
        if not show:
            tk.Label(body, text="无不合规项", font=self.f_ui_s, fg=OK_GREEN, bg=PANEL,
                     anchor="w").pack(fill="x", padx=self.sp("s4"), pady=self.px(6))
            return
        show = show[:12]
        for x in show:
            tk.Label(body, text="· " + (x.get("title") or "").strip(), font=self.f_ui_xs,
                     fg=SEAL if x.get("level") == C.ERR else WARN, bg=PANEL,
                     anchor="w", justify="left", wraplength=self.px(280)).pack(
                fill="x", padx=self.sp("s4"), pady=(0, self.px(5)))

    def _build_footer(self):
        """底栏＝状态栏（常驻一行）+ 日志抽屉（点「日志」展开），矮屏不再顶穿底边"""
        self._short_screen = self.root.winfo_screenheight() < 1000
        self.drawer_open = False

        foot = tk.Frame(self.root, bg=PAPER)
        foot.pack(side="bottom", fill="x", padx=self.px(28),
                  pady=(self.px(9), self.px(9)) if self._short_screen
                  else (self.sp("s3"), self.sp("s4")))
        self.foot = foot
        foot.columnconfigure(0, weight=1)
        # 动作条 64：三页同一条，左「上一步」/ 中一句结论 / 右主按钮。
        # 底栏不再兼状态栏——状态只在需要时出现一句话，不再常驻一行灰字。
        row_h = self.px(T.ZONE["actions"])
        foot.rowconfigure(0, minsize=row_h)

        bar = tk.Frame(foot, bg=PAPER, height=row_h)
        bar.grid(row=0, column=0, sticky="nsew")
        bar.grid_propagate(False)
        bar.rowconfigure(0, minsize=row_h)

        # 「上一步」与右侧主按钮用同一套按钮语言：等高的描边块、同款字号，
        # 只是颜色压暗一档（主按钮实心、它空心）。原来它是一行灰字，
        # 和左边那行状态挤在一起，既看不出是按钮，点起来也没反馈。
        self.back_btn = tk.Frame(bar, bg=PAPER, highlightthickness=self.px(1),
                                 highlightbackground=LINE, cursor="hand2")
        self.back_lbl = tk.Label(self.back_btn, text="上一步", font=self.f_ui_s, fg=MUTED,
                                 bg=PAPER, padx=self.px(16), pady=self.px(7), cursor="hand2")
        self.back_lbl.pack()
        # sticky="" 而不是 "ns"：这一格高 64，拉满会变成一条竖长空框，
        # 描边框只要包住两个字，与右侧主按钮等高即可。
        self.back_btn.grid(row=0, column=0, sticky="", padx=(0, self.sp("s5")))
        for w in (self.back_btn, self.back_lbl):
            w.bind("<Button-1>", lambda e: self.step_back())
            w.bind("<Enter>", lambda e: self._back_hover(True))
            w.bind("<Leave>", lambda e: self._back_hover(False))

        bar.columnconfigure(1, weight=1)
        self.status_lbl = tk.Label(bar, text="", font=self.f_ui_s, fg=MUTED, bg=PAPER,
                                   anchor="w", justify="left", padx=0)
        self.status_lbl.grid(row=0, column=1, sticky="nsew")
        # 「1 处需改 →」原来只是个带箭头的灰字/红字：光标变了、点击没反应，
        # 这是最典型的「按钮按不了」。整行挂点击，箭头才名副其实。
        self.status_lbl.bind("<Button-1>", self._status_click)
        # 中段不再放「文种 · 规则」与版本号：这两样在设置里各有一处真相，
        # 底栏再写一遍就是三处入口。状态行只留一句「缺什么 / 几处要改」。
        self.status_mid = None
        self.status_ver = None
        self.log_btn = tk.Label(bar, text="日志 ▸", font=self.f_ui_xs, fg=MUTED, bg=PAPER,
                                cursor="hand2", padx=0)
        self.log_btn.grid(row=0, column=3, sticky="ns", padx=(self.sp("s4"), self.sp("s4")))

        # 主按钮固定 128 宽、36 高，贴右端：三页位置完全一致，换页时它不搬家
        # 用 place 钉在右端：grid 的列在某些最小宽度组合下会把这一格压成 1px，
        # 而主按钮消失是最不可接受的失败，宁可用绝对定位换确定性
        # 主按钮就是一个 Label：外层再套一层 Frame 时，place 与 pack 一起用
        # 会在重绘时把这一格算成 1px（按钮退化成右边一条红线），单控件没有这个坑。
        # 宽度用 padx 撑到 120 以上，与另两页位置完全一致。
        bar.columnconfigure(5, minsize=self.px(T.ZONE["btn_w"]))
        cta = tk.Label(bar, text="下一步", font=self.f_ui_bs, bg=SEAL, fg=ON_ACCENT,
                       cursor="hand2", padx=self.px(8), pady=self.px(5), bd=0,
                       highlightthickness=0, anchor="center")
        # sticky="ew" 拉满这一格（列 minsize 128），文字仍居中：宽一律 128，
        # 换页只换字，"导出"不会比"开始排版"窄出一截
        cta.grid(row=0, column=5, sticky="ew", pady=(0, 0))
        self.cta, self.cta_lbl = cta, cta
        # 禁用的原因不再常驻成一行橙字（v6 删掉的那行），改挂悬停气泡：
        # 想看的人看得到，不想看的人不被一行提示挡着。
        self.cta_tip = Tooltip(cta, "", self)

        cta.bind("<Button-1>", lambda e: self._cta_fire())
        cta.bind("<Enter>", lambda e: self._cta_hover(True))
        cta.bind("<Leave>", lambda e: self._cta_hover(False))
        self.log_btn.bind("<Button-1>", lambda e: self._toggle_log())
        self.log_btn.bind("<Enter>", lambda e: self.log_btn.configure(fg=INK))
        self.log_btn.bind("<Leave>", lambda e: self.log_btn.configure(fg=MUTED))

        self.drawer = tk.Frame(self.root, bg=PANEL)
        self.log = tk.Text(self.drawer, height=6, bg=PANEL, fg=MUTED, font=self.f_ui_s, bd=0,
                           highlightthickness=1, highlightbackground=LINE,
                           highlightcolor=LINE, padx=self.sp("s3"), pady=self.sp("s2"),
                           wrap="none")
        self.log.pack(fill="both", expand=True)
        self.log.configure(state="disabled")
        self.log.tag_configure("ok", foreground=OK_GREEN)
        self.log.tag_configure("err", foreground=SEAL)
        self.log.tag_configure("run", foreground=INK)
        self.log.tag_configure("dim", foreground=FAINT)
        self.log.tag_configure("ts", foreground=FAINT)

        self._cta_state("下一步", SEAL)
        self._refresh_status()

    def _cta_state(self, text, color):
        """主按钮的文字与底色（单控件，文字与底一起改，不会漏一层）"""
        self._cta_base = color
        try:
            self.cta.configure(text=text, bg=color, fg=ON_ACCENT)
        except Exception:
            pass

    def _cta_hover(self, on):
        """主按钮悬停：禁用时保持原底色，避免「鼠标移开后残留红底」看不清灰字。"""
        try:
            base = getattr(self, "_cta_base", SEAL)
            if not getattr(self, "_cta_ok", True):
                self.cta.configure(bg=base)
                return
            if getattr(self, "running", False):
                self.cta.configure(bg=INK if on else base)
            else:
                self.cta.configure(bg=(SEAL_HOVER if on else base))
        except Exception:
            pass

    # ---------------------------------------------------------------- 组件
    def _section(self, parent, text):
        holder = tk.Frame(parent, bg=PANEL)
        holder.pack(fill="x", padx=self.sp("s4"), pady=(self.sp("s3"), self.px(6)))
        tk.Label(holder, text=text, font=self.f_ui_xs, fg=FAINT, bg=PANEL).pack(side="left")
        tk.Frame(holder, bg=HAIR, height=1).pack(side="left", fill="x", expand=True,
                                                  padx=(self.sp("s2"), 0))

    def _btn_pad(self, bucket, tk_font=None):
        """让按钮的内边距凑出档位高度：h = 行高 + 2×内边距 + 6px。
        那个 6 是 Label 的 bd 与 highlight 边框实测出来的固定开销，
        所以同档按钮会真的等高，而不是「看着差不多」。"""
        f = tk_font or self.tk_ui_s
        h = self.px(T.BTN[bucket])
        return max(1, int(round((h - f.metrics("linespace") - 6) / 2.0)))

    def _seg_ctl(self, parent, items, on_pick, hover=None, bucket="lg"):
        """分段控件：灰底槽 + 等分格 + 选中白底加粗 + 底部 2px 印泥红细线。
        「标准」和「版式/红头/输出」两处用同一套，尺寸与反馈完全一致。"""
        p = self.px
        slot = tk.Frame(parent, bg=DOCK, highlightthickness=1,
                        highlightbackground=STRONG, highlightcolor=STRONG)
        for i in range(len(items)):
            slot.columnconfigure(i, weight=1, uniform="seg")
        slot.rowconfigure(0, minsize=p(T.BTN[bucket]))
        cells = {}
        for i, (key, label) in enumerate(items):
            cell = tk.Frame(slot, bg=DOCK)
            cell.grid(row=0, column=i, sticky="nsew", padx=p(2), pady=p(2))
            line = tk.Frame(cell, bg=DOCK, height=p(2))
            line.pack(side="bottom", fill="x")
            lbl = tk.Label(cell, text=label, font=self.f_ui_s, bg=DOCK, fg=MUTED,
                           cursor="hand2")
            lbl.pack(fill="both", expand=True)
            lbl.bind("<Button-1>", lambda e, k=key: on_pick(k))
            if hover is not None:
                lbl.bind("<Enter>", lambda e, k=key: hover(k, True))
                lbl.bind("<Leave>", lambda e, k=key: hover(k, False))
            cells[key] = (lbl, line, cell)
        return slot, cells

    def _seg_paint(self, cells, key):
        """选中项：白底 + t12 粗字 + 底部红线；其余回灰槽"""
        for k, (lbl, line, cell) in cells.items():
            on = (k == key)
            bg = SEG_ON if on else DOCK
            cell.configure(bg=bg)
            lbl.configure(bg=bg, fg=INK if on else MUTED,
                          font=self.f_ui_bs if on else self.f_ui_s)
            line.configure(bg=SEAL if on else DOCK)

    # ---------------------------------------------------------------- 按钮（只此一份实现）
    def _btn_face(self, level, surface, tone, emphasis):
        """一层按钮的五个颜色：底、字、边、悬停底、悬停边（六状态都从这里派生）"""
        bg = surface if surface is not None else PAPER
        if level == "primary":                       # 主操作：实底白字
            base = tone or SEAL
            return {"bg": base, "fg": ON_ACCENT, "bd": base,
                    "hover_bg": SEAL_HOVER if tone is None else INK,
                    "hover_bd": SEAL_HOVER if tone is None else INK,
                    "hover_fg": ON_ACCENT, "press_bg": SEAL_HOVER}
        if level == "danger":                        # 破坏性操作：透明底 + 强边红字，悬停才填实
            # 默认不填色：一屏里填色块只能有一个（主按钮），危险操作靠颜色与描边区分，
            # 按下前的第二次确认才是真正的防误触。
            return {"bg": bg, "fg": DANGER, "bd": DANGER,
                    "hover_bg": DANGER, "hover_bd": DANGER, "hover_fg": ON_ACCENT,
                    "press_bg": DANGER}
        if level == "text":                          # 文字入口：无底无边
            return {"bg": bg, "fg": SEAL, "bd": bg,
                    "hover_bg": bg, "hover_bd": bg, "hover_fg": INK,
                    "press_bg": bg}
        # 次操作：透明底 + 1px 强边。边必须对底 ≥3:1，否则按钮在白卡片上等于隐形
        return {"bg": bg, "fg": INK if emphasis else MUTED,
                "bd": STRONG,
                "hover_bg": DOCK, "hover_bd": STRONG, "hover_fg": INK,
                "press_bg": DOCK}

    def _button(self, parent, text, cmd, level="secondary", size="m",
                surface=None, tone=None, emphasis=False, width=None):
        """统一按钮：四层级（primary/secondary/text/danger）× 三尺寸（s/m/l）
        × 六状态（默认/悬停/按下/禁用/聚焦/加载），全界面只在这里实现一次。

        尺寸只影响高度档（30/40/46）与内边距，不靠字号撑高；
        状态只改颜色，不改任何尺寸——所以按钮不会因为悬停、聚焦而跳动。
        """
        bucket = BTN_SIZE_BUCKET.get(size, "sm")
        face = self._btn_face(level, surface, tone, emphasis)
        xs = (bucket == "xs")
        size_pt = T.TYPE["t11"] if xs else T.TYPE["t12"]
        bold = level in ("primary", "danger") or emphasis
        # 粗体的行高比常规大 2~3px，用同一份字体对象算内边距，同档才真的等高
        fobj = self.tk_ui_xs if xs else (self.tk_ui_sb if bold else self.tk_ui_s)
        pad_y = self._btn_pad("xs", fobj) if level == "text" else self._btn_pad(bucket, fobj)
        pad_x = 1 if level == "text" else self.px(14 if level in ("primary", "danger") else 12)
        b = tk.Label(parent, text=text,
                     font=(self.ui_family, size_pt, "bold") if bold else (self.ui_family, size_pt),
                     fg=face["fg"], bg=face["bg"],
                     padx=pad_x, pady=pad_y, cursor="hand2",
                     takefocus=1 if level != "text" else 0,
                     bd=0,
                     highlightthickness=0 if level == "text" else 1,
                     highlightbackground=face["bd"], highlightcolor=face["bd"])
        if width:
            b.configure(width=width)
        b._gw = {"level": level, "size": size, "face": face, "cmd": cmd,
                 "enabled": True, "busy": False, "focus": False, "hover": False,
                 "text": text, "orig": text}
        b.bind("<Enter>", lambda e: self._btn_paint(b, hover=True))
        b.bind("<Leave>", lambda e: self._btn_paint(b, hover=False))
        b.bind("<ButtonPress-1>", lambda e: self._btn_paint(b, press=True))
        b.bind("<ButtonRelease-1>", lambda e: self._btn_fire(b))
        b.bind("<FocusIn>", lambda e: self._btn_paint(b, focus=True))
        b.bind("<FocusOut>", lambda e: self._btn_paint(b, focus=False))
        # 键盘可达：Tab 落到按钮上，回车/空格等同点击
        b.bind("<Return>", lambda e: self._btn_activate(b))
        b.bind("<space>", lambda e: self._btn_activate(b))
        # 第一次上屏时按实测高度自校正一次：估算的 linespace 在粗体上会差 1~2px，
        # 与其相信算式，不如量一遍再补内边距。
        b.bind("<Map>", lambda e: self._btn_fit(b), add="+")
        return b

    def _btn_fit(self, b):
        g = getattr(b, "_gw", None)
        if not g or g.get("fitted"):
            return
        g["fitted"] = True
        b.update_idletasks()
        h = b.winfo_height()
        if h <= 4:
            g["fitted"] = False          # 还没真正布局，等下次 Map
            return
        target = self.px(T.BTN["xs"] if g["level"] == "text"
                         else T.BTN[BTN_SIZE_BUCKET.get(g["size"], "sm")])
        delta = target - h
        if abs(delta) >= 1:
            py = int(str(b.cget("pady")))
            py = max(0, py + (delta + 1) // 2 if delta > 0 else py + delta // 2)
            b.configure(pady=py)

    def _btn_fire(self, b):
        self._btn_paint(b, press=False)
        self._btn_activate(b)

    def _btn_activate(self, b):
        g = getattr(b, "_gw", None)
        if not g or not g["enabled"] or g["busy"]:
            return "break"
        try:
            g["cmd"]()
        except Exception:
            pass
        return "break"

    def _btn_paint(self, b, hover=None, press=None, focus=None):
        """状态重绘：只改颜色与光标，任何状态下尺寸都不变"""
        g = getattr(b, "_gw", None)
        if not g:
            return
        if hover is not None:
            g["hover"] = bool(hover)
        if focus is not None:
            g["focus"] = bool(focus)
        f = g["face"]
        if not g["enabled"]:
            bg, fg, bd = f["bg"], FAINT, f["bd"]
        elif press:
            bg, fg, bd = f["press_bg"], f["hover_fg"], f["hover_bd"]
        elif g["hover"]:
            bg, fg, bd = f["hover_bg"], f["hover_fg"], f["hover_bd"]
        else:
            bg, fg, bd = f["bg"], f["fg"], f["bd"]
        if g["focus"] and g["level"] != "text":
            bd = FOCUS                     # 聚焦环单独一色：与印泥红分开，套主题时不会撞色
        elif g["focus"]:
            fg = INK
        if g["busy"]:
            fg = MUTED
        try:
            # 丝滑悬停：把 bg/fg 拆成 5 段色值过渡（reduce_motion 时直接落定）
            self._tween_widget(b, g, bg, fg, bd)
        except Exception:
            try:
                b.configure(bg=bg, fg=fg, highlightbackground=bd, highlightcolor=bd,
                            cursor="arrow" if (not g["enabled"] or g["busy"]) else "hand2")
            except Exception:
                pass

    def _tween_widget(self, b, g, bg, fg, bd):
        """按钮等 Label 的悬停色过渡。取消上一段动画，只跑当前目标色。"""
        cur = g.get("_tween_job")
        if cur:
            try:
                self.root.after_cancel(cur)
            except Exception:
                pass
            g["_tween_job"] = None
        steps = 1 if self.reduce_motion() else 5
        try:
            start_bg = str(b.cget("bg"))
            start_fg = str(b.cget("fg"))
        except Exception:
            start_bg, start_fg = bg, fg
        try:
            cursor = "arrow" if (not g.get("enabled", True) or g.get("busy")) else "hand2"
        except Exception:
            cursor = "hand2"
        if steps <= 1 or start_bg == bg:
            try:
                b.configure(bg=bg, fg=fg, highlightbackground=bd,
                            highlightcolor=bd, cursor=cursor)
            except Exception:
                pass
            return

        def step(i=0):
            if not b.winfo_exists():
                return
            t = (i + 1) / float(steps)
            try:
                b.configure(bg=T.lerp_color(start_bg, bg, t),
                            fg=T.lerp_color(start_fg, fg, t),
                            highlightbackground=bd, highlightcolor=bd,
                            cursor=cursor)
            except Exception:
                return
            if i + 1 < steps:
                g["_tween_job"] = self.root.after(self.dur("fast") // steps,
                                                  lambda: step(i + 1))
            else:
                g["_tween_job"] = None
        g["_tween_job"] = self.root.after(0, step)

    def btn_enable(self, b, on=True):
        """启用/禁用（禁用后点击与回车都不响，字色降一档）"""
        g = getattr(b, "_gw", None)
        if not g:
            return b
        g["enabled"] = bool(on)
        b.configure(takefocus=1 if (on and g["level"] != "text") else 0)
        self._btn_paint(b)
        return b

    def btn_loading(self, b, on=True, text=None):
        """加载态：屏蔽点击、字色变浅；宽度不变（要换文案就传 text）"""
        g = getattr(b, "_gw", None)
        if not g:
            return b
        g["busy"] = bool(on)
        if text is not None:
            b.configure(text=text)
        self._btn_paint(b)
        return b

    def btn_text(self, b, text):
        """改按钮的常驻文案（原样记下来，btn_reset 时回到这一句）"""
        g = getattr(b, "_gw", None)
        if g:
            g["text"] = text
            g["orig"] = text
        b.configure(text=text)
        return b

    def btn_reset(self, b):
        """回到建按钮时那句文案，并恢复可点击"""
        g = getattr(b, "_gw", None)
        if not g:
            return b
        g["busy"] = False
        g["enabled"] = True
        g["text"] = g.get("orig", g["text"])
        b.configure(text=g["text"])
        self._btn_paint(b)
        return b

    # 四个旧名保留成薄封装：调用点一行不用改，实现只有 _button 一份
    def _ghost_button(self, parent, text, cmd, primary=False, surface=None, bucket="md"):
        """次操作（1px 细边）：primary=True 时加粗+深边，作为一块区域里的主操作"""
        return self._button(parent, text, cmd, level="secondary",
                            size=BUCKET_SIZE.get(bucket, "m"),
                            surface=surface, emphasis=primary)

    def _plain_button(self, parent, text, cmd, primary=False):
        """面板里的次操作：与 _ghost_button 同一套外观，只是底为面板色"""
        return self._button(parent, text, cmd, level="secondary", size="s",
                            surface=PANEL, emphasis=primary)

    def _solid_button(self, parent, text, cmd, tone=None, bucket="md"):
        """主操作（实底）：同档时与细边方框等高，只靠底色分主次"""
        return self._button(parent, text, cmd, level="primary",
                            size=BUCKET_SIZE.get(bucket, "m"), tone=tone)

    def _link_button(self, parent, text, cmd, surface=None, color=None):
        """文字入口（无边框无底）：只是「点这里」的一句话"""
        b = self._button(parent, text, cmd, level="text", surface=surface)
        if color:
            b._gw["face"] = dict(b._gw["face"], fg=color)
            b.configure(fg=color)
        return b

    def _entry(self, parent, var, width):
        return tk.Entry(parent, textvariable=var, width=width, font=self.f_ui_s, fg=INK, bg=FIELD,
                        disabledbackground=PANEL, disabledforeground=FAINT,
                        bd=0, relief="flat", highlightthickness=1,
                        highlightbackground=LINE, highlightcolor=FOCUS,
                        insertbackground=INK, justify="left")

    def _numfield(self, parent, var, width, unit):
        """数值 + 单位合在一个框里：单位不再飘在输入框外面，基线也就自然齐了。"""
        sp = self.sp
        box = tk.Frame(parent, bg=FIELD, highlightthickness=1, highlightbackground=LINE)
        e = tk.Entry(box, textvariable=var, width=width, font=self.f_ui_s, fg=INK, bg=FIELD,
                     disabledbackground=FIELD, disabledforeground=FAINT, bd=0, relief="flat",
                     highlightthickness=0, insertbackground=INK, justify="right")
        # 与下拉同高（28）：按行高反算内边距，而不是关掉尺寸传播——
        # 关掉之后框宽会退成 1px，数字就「看不见」了（v6 试过，已回退）
        try:
            ls = tkfont.Font(font=self.f_ui_s).metrics("linespace")
            pad_y = max(1, int(round((self.px(T.CONTROL["md"]) - ls - 2) / 2.0)))
        except Exception:
            pad_y = sp("s1")
        e.pack(side="left", fill="x", expand=True, padx=(sp("s2"), 0), pady=pad_y)
        if unit:
            # anchor="w" 让单位贴着数字，不然 Label 居中会在中间留一道 6~8px 的空
            tk.Label(box, text=unit, font=self.f_ui_xs, fg=FAINT, bg=FIELD,
                     anchor="w").pack(side="left", padx=(0, sp("s2")))
        e.bind("<FocusIn>", lambda ev: box.configure(highlightbackground=FOCUS))
        e.bind("<FocusOut>", lambda ev: box.configure(highlightbackground=LINE))
        box.entry = e
        return box

    def _pal(self):
        """当前主题的色表（给自绘控件用；每次现取，切主题不用重建）。

        同时给旧键名（border / success / warning / selection）与《主题统一》里的
        语义名（line / line_strong / text / paper / focus / accent_press），
        免得组件各写一套别名、换主题时漏一半。
        """
        return {"bg": PAPER, "surface": PANEL, "surface2": DOCK, "border": LINE,
                "border_strong": STRONG, "text": INK, "text_muted": MUTED,
                "text_faint": FAINT, "accent": SEAL, "accent_hover": SEAL_HOVER,
                "on_accent": ON_ACCENT, "field": FIELD, "selection": SEL_BG,
                "hair": HAIR, "success": OK_GREEN, "warning": WARN,
                "danger": DANGER, "seg_on": SEG_ON,
                "line": LINE, "line_strong": STRONG, "paper": PAPER,
                "accent_press": PRESS, "focus": FOCUS}

    def _combo(self, parent, values, width):
        """自绘下拉：ttk 的 Combobox 在深色下是白底，且展开层还是系统白，
        所以这里换成 gw_ui.GwCombo（外观与接口都照旧，调用点不用改）。"""
        return UI.GwCombo(parent, values, width_chars=width, pal=self._pal(),
                          px=self.px, font=self.f_ui_s)

    def _check(self, parent, text, var, surface=None):
        """自绘复选：16px 方框 + 勾，颜色走令牌（原生 Checkbutton 的指示器在深色主题下发灰）

        surface 给容器底色：对话框/弹窗常用 PAPER 底，设置页用 PANEL 底。
        不传则用 PANEL，保持既有调用点外观不变。
        """
        s = self.sp("s4")
        bg = surface or PANEL
        holder = tk.Frame(parent, bg=bg, cursor="hand2")
        box = tk.Canvas(holder, width=s, height=s, bg=bg, highlightthickness=0, bd=0,
                        cursor="hand2")
        box.pack(side="left", pady=self.px(1))
        lbl = tk.Label(holder, text=text, font=self.f_ui_s, fg=MUTED, bg=bg, cursor="hand2")
        lbl.pack(side="left", padx=(self.px(T.SPACE["s2"] - 2), 0))

        def paint(*_a):
            # 自绘复选的 var trace 可能晚于控件销毁（关窗瞬间变量再变一次），
            # 那时 box 已不存在，delete 会抛 TclError 污染日志。先问存在性。
            try:
                if not box.winfo_exists():
                    return
            except Exception:
                return
            on = bool(var.get())
            box.delete("all")
            if on:
                box.create_rectangle(1, 1, s - 1, s - 1, fill=SEAL, outline=SEAL)
                w = max(1, self.px(2))
                box.create_line(s * 0.26, s * 0.52, s * 0.44, s * 0.70,
                                fill=ON_ACCENT, width=w)
                box.create_line(s * 0.44, s * 0.70, s * 0.76, s * 0.32,
                                fill=ON_ACCENT, width=w)
            else:
                box.create_rectangle(1, 1, s - 1, s - 1, fill=bg, outline=FAINT)
            lbl.configure(fg=INK if on else MUTED)

        def toggle(_e=None):
            var.set(not var.get())

        for w in (holder, box, lbl):
            w.bind("<Button-1>", toggle)
        try:
            var.trace_add("write", lambda *a: paint())
        except Exception:
            pass
        paint()
        holder._paint = paint
        return holder

    def _style_btn(self, parent, char, var, tip, on_change=None):
        """加粗/加斜切换：一个方块字钮（B / I），按下即开、再按即关。

        用方块字钮而不是复选框：这两项是「字形开关」，跟字号下拉并排时
        一排 B I 就是一组，比两行「加粗✓ 加斜✓」紧凑，也更像排版工具。
        选中压强调色底、未选中是灰底——开关状态一眼可辨，不动尺寸。
        """
        p = self.px
        b = tk.Label(parent, text=char, width=2, anchor="center", cursor="hand2",
                     takefocus=1, bd=0, highlightthickness=1)
        b._style_char = char

        def paint(*_a):
            on = bool(var.get())
            try:
                if not b.winfo_exists():
                    return
            except Exception:
                return
            b.configure(bg=SEAL if on else FIELD, fg=ON_ACCENT if on else MUTED,
                        highlightbackground=SEAL if on else LINE,
                        font=(self.ui_family, T.TYPE["t12"], "bold") if on
                             else (self.ui_family, T.TYPE["t12"]))
            if on and char == "I":
                # 斜体字钮按下后用斜体字形示意，与「加粗」的粗体字形同理
                b.configure(font=(self.ui_family, T.TYPE["t12"], "italic"))

        def toggle(_e=None):
            var.set(not var.get())
            if on_change:
                try:
                    on_change()
                except Exception:
                    pass
            return "break"

        for w in (b,):
            w.bind("<Button-1>", toggle)
            w.bind("<Return>", toggle)
            w.bind("<space>", toggle)
        try:
            var.trace_add("write", lambda *a: paint())
        except Exception:
            pass
        paint()
        if tip:
            Tooltip(b, tip, self)
        b._paint = paint
        return b

    # ---------------------------------------------------------------- 交互
    def _paint_seg(self, key):
        """标准分段控件：槽是 surface2，选中项浮成 surface 并压一条红线"""
        try:
            self.seg_frame.configure(bg=DOCK)
        except Exception:
            pass
        self._seg_paint(self.seg_cells, key)

    def _tab_hover(self, key, on):
        if key == getattr(self, "tab", "format"):
            return
        try:
            self.tab_widgets[key][0].configure(fg=INK if on else MUTED)
        except Exception:
            pass

    def switch_tab(self, key):
        """右栏两段（版式 / 红头）：走 set_view，与顶部页签共用一份状态"""
        self.set_view(side=key)

    # ---------------------------------------------------------------- 参数撤销（20 步）
    def _snap_later(self):
        """去抖：连点同一个下拉、连续敲数字，合成一步。"""
        try:
            if self._hist_job:
                self.root.after_cancel(self._hist_job)
        except Exception:
            pass
        try:
            self._hist_job = self.root.after(350, self._snap_style)
        except Exception:
            self._hist_job = None

    def _snap_style(self):
        self._hist_job = None
        try:
            cfg = self.collect_cfg()
        except Exception:
            return
        last = getattr(self, "_hist_last", None)
        if last is not None and cfg == last:
            return
        hist = getattr(self, "_hist", None)
        if hist is None:
            hist = self._hist = []
        if last is not None:
            hist.append((self.preset_key, last))
            del hist[:-20]                     # 只留最近 20 步
        self._hist_last = cfg

    def apply_cfg(self, cfg, preset=None):
        """把一份参数按回去。collect_cfg 的逆运算——两边字段必须一一对应。"""
        if preset and preset != self.preset_key:
            self.apply_preset(preset, quiet=True)
        try:
            # 文字样式：6 个角色一起回填（撤销的逆运算，与 collect_cfg 对称）
            self._styles_from_cfg(cfg)
            self._sync_style_ui()
            self.line_value.set("%g" % float(cfg.get("line_value", 29)))
            self.unit_box.set("倍" if cfg.get("line_mode") == "multiple" else "磅")
            self.indent_var.set("%g" % float(cfg.get("indent_chars", 2)))
            for k, v in (cfg.get("margins_mm") or {}).items():
                if k in self.margin_vars:
                    self.margin_vars[k].set("%g" % float(v))
            self.add_pagenum.set(bool(cfg.get("page_numbers", True)))
            self.del_blank.set(bool(cfg.get("remove_blank", True)))
            pos = cfg.get("page_pos")
            back = dict((v, n) for n, v in POS_CHOICES)
            if pos in back:
                self.pos_box.set(back[pos])
            tail = cfg.get("版记") or {}
            self.tail_on.set(bool(tail.get("启用", False)))
            self.tail_cc.set(tail.get("抄送", "") or "")
            self.tail_org.set(tail.get("印发机关", "") or "")
            self.tail_date.set(tail.get("印发日期", "") or "")
            self.tail_pin.set(bool(tail.get("贴版心", True)))
            parts = cfg.get("部件") or {}
            g = parts.get("装订线") or {}
            self.gutter_on.set(bool(g.get("启用", False)))
            self.gutter_dist.set("%g" % float(g.get("距左_mm", 10)))
            self.gutter_w.set("%g" % float(g.get("线粗_八分之一磅", 6)))
            self.bracket_on.set(bool((parts.get("六角括号") or {}).get("启用", True)))
        except Exception as e:
            self._log("参数回填失败：%s" % e, "err")
            return False
        for fn in ("_tail_toggled", "_parts_toggled", "_paint_sample", "_refresh_preview_hint"):
            try:
                getattr(self, fn)()
            except Exception:
                pass
        try:
            self._paint_adv_sum()
        except Exception:
            pass
        return True

    def undo_style(self):
        """Ctrl+Z：只回退参数，不动文件列表、不动已排结果。"""
        hist = getattr(self, "_hist", None) or []
        if not hist:
            self._log("没有可撤销的参数改动（本版只记参数，不记文件操作）", "dim")
            return "break"
        preset, cfg = hist.pop()
        if self.apply_cfg(cfg, preset):
            self._hist_last = self.collect_cfg()
            self._log("已撤销一步参数改动", "dim")
        else:
            hist.append((preset, cfg))
        return "break"

    def apply_preset(self, key, quiet=False):
        self.preset_key = key
        self._paint_seg(key)
        p = E.PRESETS[key]
        # 文字样式：6 个角色的槽位一次性摊进 store，再同步到当前控件
        self._styles_from_cfg(p)
        self._sync_style_ui()
        if p["line_mode"] == "fixed":
            self.line_value.set("%g" % p["line_value"])
            self.unit_box.set("磅")
        else:
            self.line_value.set("%g" % p["line_value"])
            self.unit_box.set("倍")
        self.indent_var.set("%g" % p["indent_chars"])
        for k, v in p["margins_mm"].items():
            self.margin_vars[k].set("%g" % v)
        self.add_pagenum.set(p["page_numbers"])
        self.del_blank.set(p["remove_blank"])
        self.pos_box.set(dict((v, n) for n, v in POS_CHOICES)[p["page_pos"]])
        bj = p.get("版记") or {}
        self.tail_on.set(bool(bj.get("启用", False)))
        self.tail_cc.set(bj.get("抄送", "") or "")
        self.tail_org.set(bj.get("印发机关", "") or "")
        self.tail_date.set(bj.get("印发日期", "") or "")
        self.tail_pin.set(bool(bj.get("贴版心", True)))
        pre_parts = p.get("部件") or {}
        g = pre_parts.get("装订线") or {}
        self.gutter_on.set(bool(g.get("启用", False)))
        self.gutter_dist.set("%g" % float(g.get("距左_mm", 10)))
        self.gutter_w.set("%g" % float(g.get("线粗_八分之一磅", 6)))
        self.bracket_on.set(bool((pre_parts.get("六角括号") or {}).get("启用", True)))
        self._update_font_hint()
        if not quiet:
            self._log("已套用标准：%s" % p["name"])

    def _update_font_hint(self):
        self._font_rows = font_report(self.preset_key)
        self._paint_font_state()
        self._refresh_fontbar()

    # ---------------------------------------------------------------- 字体黄条
    def _fontbar_msg(self, rows):
        """一句话说清：缺几款字、落到什么。字太多就折成「等 N 款」，明细在字体面板里"""
        gap = []
        for r in rows:
            if r["state"] in ("ok", "unknown"):
                continue
            pair = (r["want"], r["got"])
            if pair not in gap:
                gap.append(pair)
        if not gap:
            # 还没查过（Linux 无字体目录 / Windows 还没点检查）时不出条：
            # 「还没查」不是问题，挂一条黄条只是噪音
            return ""
        # 缺得多时点名前三款：光说"缺 N 款"，用户不知道该去哪找
        names = []
        for r in rows:
            if r["state"] in ("ok", "unknown"):
                continue
            if r["want"] not in names:
                names.append(r["want"])
        head = "、".join(names[:3]) + ("等 %d 款" % len(names) if len(names) > 3 else "")
        return "缺 %s · 预览用替身，成稿不变" % head

    def _refresh_fontbar(self):
        if not hasattr(self, "fontbar"):
            return
        rows = getattr(self, "_font_rows", None) or font_report(self.preset_key)
        msg = self._fontbar_msg(rows)
        if not msg or self.fontbar_off:
            try:
                self.fontbar.pack_forget()
            except Exception:
                pass
            return
        try:
            self.fontbar_text.configure(text=msg)
        except Exception:
            pass
        if not self.fontbar.winfo_manager():
            try:
                self.fontbar.pack(fill="x", padx=self.px(28), pady=(self.sp("s3"), 0),
                                  before=self.body)
            except Exception:
                pass

    def _hide_fontbar(self):
        """本次运行不再提示；下次启动照常出现（字体没装就还得说）"""
        self.fontbar_off = True
        try:
            self.fontbar.pack_forget()
        except Exception:
            pass
        self._log("已收起字体提示（本次运行不再显示）", "dim")

    def _paint_font_state(self):
        """字体提示行：三种状态（缺/近似/齐备），前两种可点，齐备只作说明。
        点不点得动交给按钮的禁用态，不再靠 cursor 与分叉的文案各写一遍。"""
        if not hasattr(self, "font_state"):
            return
        rows = getattr(self, "_font_rows", [])
        gap = [r for r in rows if r["state"] != "ok"]
        miss = [r for r in rows if r["state"] == "miss"]
        near = [r for r in rows if r["state"] == "near"]
        unknown = [r for r in rows if r["state"] == "unknown"]
        if unknown and not miss and not near:
            txt, col, can = "查字体", MUTED, True
        elif miss:
            # 数字与顶部黄条同口径：都数「标准字体没装齐」的款数，
            # 至于其中几款只能兜底，明细留给字体面板和校验报告。
            txt, col, can = "缺 %d 款 · 去安装" % len(gap), SEAL, True
        elif near:
            txt, col, can = "字体近似 · 查看", MUTED, True
        else:
            txt, col, can = "字体已齐", OK_GREEN, False
        self.btn_text(self.font_state, txt)
        self.btn_color(self.font_state, col)
        self.btn_enable(self.font_state, can)

    def open_font_panel(self):
        FontDialog(self)

    def _unit_changed(self, _=None):
        if self.unit_box.get() == "倍" and self.line_value.get() in ("29", "28", "28.8"):
            self.line_value.set("1.5")
        elif self.unit_box.get() == "磅" and self.line_value.get() in ("1", "1.5", "2"):
            self.line_value.set("29")

    def _on_wheel(self, event):
        # 列表是空的时候整块别动：空态就一屏，滚起来只是把提示语晃一下，
        # 让人以为「还有东西没看到」。等真有文件了才接管滚轮。
        if not self.files and getattr(self, "left_tab", "files") == "files":
            return "break"
        if event.delta:
            delta = -1 * (event.delta // 120)
        else:
            delta = 1 if event.num == 5 else -1
        self.canvas.yview_scroll(delta, "units")

    def _on_drop(self, event):
        try:
            paths = self.root.tk.splitlist(event.data)
        except Exception:
            paths = (event.data,)
        self._on_drag_out()
        self.add_paths(paths)

    def _on_drag_in(self, _e=None):
        try:
            self.canvas.configure(bg=PANEL)
        except Exception:
            pass

    def _on_drag_out(self, _e=None):
        try:
            self.canvas.configure(bg=PANEL)
        except Exception:
            pass

    def add_files(self):
        paths = filedialog.askopenfilenames(
            title="选择 Word 文件",
            filetypes=[("Word 文档", "*.docx *.doc *.rtf *.dotx *.docm *.wps"),
                       ("所有文件", "*.*")])
        self.add_paths(paths)

    def add_folder(self):
        d = filedialog.askdirectory(title="选择文件夹")
        if d:
            self.add_paths([d])

    def open_demo(self):
        """空态里的「用示例试一下」：现场生成一份格式混乱的通知，直接进列表。

        不依赖包内示例文件（onefile 打包后没有「示例」目录），生成一次缓存复用。
        内容是故意写乱的：行首缩进、半角标点、空行都在，好让「排完自动校验」
        立刻有东西可说——用户第一次用就能看到这份工具到底在干什么。
        """
        # 一次点击会在 tag 绑定与画布绑定各触发一遍：进门先记账再判重，
        # 第二遍直接吞掉。孪生那次若把稿加了再走 _drop_click，会因命中盒
        # 被重绘清空而误弹选择文件窗（见 _drop_click 注释）。
        now = time.time()
        if now - getattr(self, "_demo_fired", 0) < 0.25:
            return
        self._demo_fired = now
        path = os.path.join(P.temp_dir(), "文稿台示例-通知.docx")
        if not os.path.isfile(path):
            try:
                from docx import Document
            except Exception as exc:
                self._notify("缺少 python-docx，无法生成示例：%s" % exc)
                return
            try:
                d = Document()
                d.add_paragraph("关于做好本年度有关工作的通知")
                d.add_paragraph("各部门:")
                d.add_paragraph("  为做好本年度有关工作,现就有关事项通知如下。")
                d.add_paragraph("")
                d.add_paragraph("一、总体要求")
                d.add_paragraph("坚持问题导向,压实各方责任,确保各项任务落地见效。")
                d.add_paragraph("(一)明确责任分工。各部门主要负责同志是第一责任人。")
                d.add_paragraph("(二)加强督促检查。每季度通报一次进展情况。")
                d.add_paragraph("二、工作安排")
                d.add_paragraph("请于每季度末前报送阶段性进展,重要情况随时报告。")
                d.add_paragraph("")
                d.add_paragraph("示例市人民政府办公室")
                d.add_paragraph("2026年12月16日")
                d.save(path)
            except Exception as exc:
                self._notify("示例生成失败：%s" % exc)
                return
        self.add_paths([path])
        self._notify("示例稿已加入，点「下一步」继续")

    def add_paths(self, paths):
        added = 0
        used = []
        for p in paths:
            p = str(p).strip().strip('"')
            if os.path.isdir(p):
                hit = False
                for name in sorted(os.listdir(p)):
                    full = os.path.join(p, name)
                    if name.lower().endswith(E.WORD_EXTS) and not name.startswith("~$"):
                        if self._push(full):
                            added += 1
                            hit = True
                if hit:
                    used.append(p)
            elif os.path.isfile(p) and p.lower().endswith(E.WORD_EXTS):
                if self._push(p):
                    added += 1
                    used.append(p)
            elif os.path.isfile(p):
                self._log("跳过不支持的文件：%s" % os.path.basename(p), "err")
        # 「最近」只记真的收进来的路径，并且从末尾往前插，保持拖入顺序
        for p in reversed(used):
            self._remember(p)
        self._refresh_rows()
        if added:
            self._log("已添加 %d 个文件" % added)

    def _push(self, path):
        if any(f["path"] == path for f in self.files):
            return False
        # 行由状态机造：格式档位、可否编辑、"为什么不能排"都在那一处定，
        # 界面只负责显示，不另写一套后缀判断
        self.wiz.add_paths([path])
        self.files[-1].update(status="待排", color=MUTED, out="", err="")
        return True

    def clear_files(self):
        if self.running:
            return
        self.wiz.act("again")        # 原地清空同一 list，并把步位退回第一步
        self._refresh_rows()
        self._sync_steps()
        self._purge_transient()      # 迭代8：彻底结束后顺手清预览/中间稿，不占存储
        self._log("列表已清空")

    def reset_all(self):
        if self.running:
            return
        for f in self.files:
            f.update(status="待排", color=MUTED, out="", err="")
        self._refresh_rows()
        self._paint_progress(0, 0)
        self._out_ready = False                    # 结果路径清了，菜单项点了会提示"还没有输出目录"
        self._log("已重置状态，可重新排版")

    def choose_dir(self):
        d = filedialog.askdirectory(title="选择输出目录")
        if d:
            self.out_dir = d
            self.use_custom_dir.set(True)
            self._refresh_dir_label()

    def _refresh_dir_label(self):
        """「指定目录」旁那行说明：未指定时显示默认落到数据目录 temp。"""
        lbl = getattr(self, "dir_label", None)
        if lbl is None:
            return
        try:
            if self.use_custom_dir.get() and self.out_dir:
                lbl.configure(text=elide(self.out_dir, self.tk_ui_s, self.px(200)), fg=INK)
            elif self.use_custom_dir.get():
                lbl.configure(text="未选择目录，点击选择", fg=FAINT)
            else:
                lbl.configure(text="数据目录（temp 临时工作稿）", fg=FAINT)
        except Exception:
            pass

    def _export_dir_for(self, f):
        """导出/报告默认目录：源文件所在目录（迭代17：导出默认跳回源文件目录）。"""
        p = (f.get("path") or "") if f else ""
        d = os.path.dirname(os.path.abspath(p)) if p else ""
        if d and os.path.isdir(d):
            return d
        if self.use_custom_dir.get() and self.out_dir and os.path.isdir(self.out_dir):
            return self.out_dir
        return os.getcwd()

    def _export_dir_for_result(self, path):
        """校验窗里拿的是结果路径：找到对应源文件，导出报告仍默认回源文件目录。"""
        rp = os.path.normcase(os.path.abspath(path)) if path else ""
        for f in getattr(self, "files", []) or []:
            for key in ("out", "path"):
                v = f.get(key) or ""
                if rp and v and os.path.normcase(os.path.abspath(v)) == rp:
                    return self._export_dir_for(f)
        d = os.path.dirname(os.path.abspath(path)) if path else ""
        work = os.path.normcase(os.path.abspath(P.work_dir()))
        if d and os.path.isdir(d) and os.path.normcase(d) != work:
            return d
        return os.path.expanduser("~")

    def _purge_work_drafts(self, keep_paths=()):
        """默认工作区里只保留本批仍有效的结果；重排同一份稿不再堆出「(2)」副本。"""
        keep = set()
        for p in keep_paths or ():
            if p:
                keep.add(os.path.normcase(os.path.abspath(p)))
        d = P.work_dir()
        try:
            names = os.listdir(d)
        except Exception:
            return 0
        removed = 0
        for name in names:
            p = os.path.abspath(os.path.join(d, name))
            if os.path.normcase(p) in keep:
                continue
            if not os.path.isfile(p) or not name.lower().endswith((".docx", ".pdf")):
                continue
            try:
                os.remove(p)
                removed += 1
            except Exception:
                pass
        return removed

    def _open_out(self):
        target = ""
        if self.use_custom_dir.get() and self.out_dir and os.path.isdir(self.out_dir):
            target = self.out_dir
        else:
            for f in self.files:
                p = f.get("path") or ""
                d = os.path.dirname(os.path.abspath(p)) if p else ""
                if d and os.path.isdir(d):
                    target = d
                    break
        if target and os.path.isdir(target):
            os.startfile(target)
        else:
            self._notify("还没有可打开的目录，先添加并排一份文件", "warn")

    def _row_menu(self, idx, event=None):
        f = self.files[idx]
        m = tk.Menu(self.root, tearoff=0, font=self.f_ui_s, bg=PANEL, fg=INK,
                    activebackground=HAIR, activeforeground=INK, bd=0)
        m.add_command(label="打开源文件", command=lambda: self._safe_open(f["path"]))
        m.add_command(label="打开所在文件夹",
                      command=lambda: self._safe_open(os.path.dirname(f["path"])))
        if f.get("out"):
            m.add_separator()
            m.add_command(label="打开排版结果", command=lambda: self._safe_open(f["out"]))
        if f.get("check") is not None:
            m.add_command(label="查看校验结果",
                          command=lambda: CheckDialog(self, f["check"],
                                                      f.get("out") or f["path"]))
            m.add_command(label="导出校验报告",
                          command=lambda: self._export_report(f["check"],
                                                              f.get("out") or f["path"],
                                                              initialdir=self._export_dir_for(f)))
            m.add_command(label="重新校验", command=lambda: self._check_one(idx))
        m.add_separator()
        if self.editors.get("word"):
            m.add_command(label="用 Word 打开源文件",
                          command=lambda: open_with(f["path"], "word", self.editors))
            if f.get("out"):
                m.add_command(label="用 Word 打开结果",
                              command=lambda: open_with(f["out"], "word", self.editors))
        if self.editors.get("wps"):
            m.add_command(label="用 WPS 打开源文件",
                          command=lambda: open_with(f["path"], "wps", self.editors))
            if f.get("out"):
                m.add_command(label="用 WPS 打开结果",
                              command=lambda: open_with(f["out"], "wps", self.editors))
        m.add_separator()
        m.add_command(label="重新排这个文件", command=lambda: self._retry_one(idx))
        m.add_command(label="从列表移除", command=lambda: self._remove_one(idx))
        m.tk_popup(self.root.winfo_pointerx(), self.root.winfo_pointery())

    def editor_key(self):
        if getattr(self, "editor_box", None) is None:
            return ""
        try:
            name = self.editor_box.get()
        except Exception:
            return ""
        for label, key in self.editor_choices:
            if label == name:
                return key
        return ""

    def _safe_open(self, path):
        try:
            if not path or not os.path.exists(path):
                return
            if os.path.isfile(path):
                open_with(path, self.editor_key(), getattr(self, "editors", {}))
            else:
                os.startfile(path)
        except Exception:
            pass

    def _check_one(self, idx):
        if idx >= len(self.files):
            return
        f = self.files[idx]
        target = f.get("out") or f["path"]
        try:
            rep = C.check_docx(target, cfg=self.collect_cfg(), preset_key=self.preset_key,
                               pdf=C.sibling_pdf(target))
        except Exception as exc:
            self._log("校验失败：%s" % exc, "err")
            return
        f["check"] = rep
        self._refresh_rows()
        self._log("校验 %s：%s" % (os.path.basename(target), rep.verdict),
                  "ok" if not rep.count(C.ERR) else "err")
        CheckDialog(self, rep, target)

    def _check_pick(self):
        """校验手上已有的稿子：选文件 → 逐份核对 → 出清单"""
        paths = filedialog.askopenfilenames(
            title="选择要校验的 Word 文件",
            filetypes=[("Word 文档", "*.docx *.doc *.docm"), ("所有文件", "*.*")])
        if not paths:
            return
        cfg = self.collect_cfg()
        reps = []
        for p in paths:
            if os.path.splitext(p)[1].lower() not in (".docx", ".docm"):
                self._log("校验只支持 .docx（.doc 请先用 Word 另存）：%s"
                          % os.path.basename(p), "err")
                continue
            try:
                rep = C.check_docx(p, cfg=cfg, preset_key=self.preset_key,
                                   pdf=C.sibling_pdf(p))
            except Exception as exc:
                self._log("校验失败 %s：%s" % (os.path.basename(p), exc), "err")
                continue
            reps.append((p, rep))
            self._log("校验 %s：%s（通过 %d / 提示 %d / 不合规 %d）"
                      % (os.path.basename(p), rep.verdict, rep.count(C.OK),
                         rep.count(C.WARN), rep.count(C.ERR)),
                      "ok" if not rep.count(C.ERR) else "err")
        if not reps:
            return
        bad = [r for r in reps if r[1].count(C.ERR)]
        CheckDialog(self, (bad or reps)[0][1], (bad or reps)[0][0])

    def _export_report(self, rep, path, initialdir=None):
        base = os.path.splitext(os.path.basename(path))[0] + "_校验报告.md"
        target = filedialog.asksaveasfilename(
            title="导出校验报告", defaultextension=".md", initialfile=base,
            initialdir=initialdir or self._export_dir_for_result(path),
            filetypes=[("Markdown", "*.md"), ("所有文件", "*.*")])
        if not target:
            return
        try:
            with open(target, "w", encoding="utf-8") as fh:
                fh.write(rep.to_markdown())
            self._log("校验报告已导出：%s" % os.path.basename(target), "ok")
        except Exception as exc:
            self._log("报告写不进去：%s" % exc, "err")

    def _retry_one(self, idx):
        if self.running or idx >= len(self.files):
            return
        self.files[idx].update(status="待排", color=MUTED, out="", err="")
        self._refresh_rows()
        self.start()

    def _remove_one(self, idx):
        if self.running:
            return
        if idx < len(self.files):
            self.files.pop(idx)
            self._refresh_rows()

    # ---------------------------------------------------------------- 红头
    def active_header(self):
        for h in self.headers:
            if h["id"] == self.active_id:
                return h
        return self.headers[0] if self.headers else None

    def _header_toggled(self):
        if self.header_on.get():
            h = self.active_header()
            if not h or not (h.get("org") or "").strip():
                self._log("先选一个常用红头，或点“新建”补全机关标志。", "err")
        self._refresh_header_ui()

    def _header_picked(self, _e=None):
        name = self.header_box.get()
        for h in self.headers:
            if h["name"] == name:
                self.active_id = h["id"]
                break
        self._refresh_header_ui()

    def _draw_preview(self):
        if getattr(self, "_preview_busy", False):
            return
        w = self.preview.winfo_width()
        if w < 20:
            w = self.px(344)
        h = self.active_header()
        self._preview_busy = True
        try:
            if not h:
                self.preview.delete("all")
                self.preview.create_text(w // 2, self.px(52), text="还没有保存的红头",
                                         font=self.f_ui_s, fill=FAINT)
                return
            y = draw_header(self.preview, w, self.px(240), h, s=max(0.72, w / 430.0))
            want = min(int(y + self.sp("s3")), self.px(116))
            if abs(int(self.preview.cget("height")) - want) > 1:
                self.preview.configure(height=want)
        finally:
            self._preview_busy = False

    def _refresh_header_ui(self):
        names = [h["name"] for h in self.headers]
        self.header_box.configure(values=names)
        h = self.active_header()
        if h:
            self.active_id = h["id"]
            self.header_box.set(h["name"])
        try:
            paint = getattr(self.header_switch, "_paint", None)
            if paint:
                paint()
        except Exception:
            pass
        self._draw_preview()
        if not h:
            self.header_note.configure(text="点“新建”录入机关标志、文号，一次录好长期复用。")
        else:
            bits = []
            won = header_wenhao(h)
            if won:
                bits.append(won)
            if (h.get("qfr") or "").strip():
                bits.append("签发人 " + h["qfr"].strip())
            if h.get("star"):
                bits.append("分隔线带五角星")
            if h.get("fenhao") or h.get("miji") or h.get("jinji"):
                bits.append("含份号/密级/紧急程度")
            self.header_note.configure(
                text=("版头：" + "，".join(bits) + " · 点预览图可修改") if bits
                else "版头仅有机关标志，未填文号 · 点预览图可修改")
        self._update_font_hint()

    def edit_header(self):
        h = self.active_header()
        if not h:
            self.new_header()
            return
        HeaderDialog(self, dict(h), is_new=False)

    def new_header(self):
        HeaderDialog(self, new_header("红头 %d" % (len(self.headers) + 1)), is_new=True)

    def open_templates(self):
        TemplateDialog(self)

    def save_header(self, data, is_new):
        if is_new:
            self.headers.append(data)
        else:
            for i, h in enumerate(self.headers):
                if h["id"] == data["id"]:
                    self.headers[i] = data
                    break
            else:
                self.headers.append(data)
        self.active_id = data["id"]
        self.header_on.set(bool((data.get("org") or "").strip()) or self.header_on.get())
        self._refresh_header_ui()
        self.save_settings()
        self._log("已保存红头：%s" % data["name"])

    def delete_header(self, hid):
        self.headers = [h for h in self.headers if h["id"] != hid]
        if not self.headers:
            self.headers = seed_headers()
        self.active_id = self.headers[0]["id"]
        self._refresh_header_ui()
        self.save_settings()
        self._log("已删除一个红头")

    def _dock_weight(self, on):
        """右栏第 4 行（列表）是否吃掉剩余高度。空态不吃，按钮就留在标题下面。"""
        box = getattr(self, "_dock_box", None)
        if box is None:
            return
        try:
            box.rowconfigure(4, weight=1 if on else 0)
        except Exception:
            pass

    # ---------------------------------------------------------------- 列表
    def _refresh_rows(self):
        for child in self.inner.winfo_children():
            child.destroy()

        self._sync_drop_box()
        if not self.files:
            self._empty_state()
            try:
                if self.recent:
                    self.shell.grid()
                    self._dock_weight(1)
                else:
                    self.shell.grid_remove()
                    # 列表藏起来后，把「添加文件 / 更多」收回到标题下面：
                    # 否则这一行会被那条撑满的空行推到窗口最底下，看着像另一个区的按钮
                    self._dock_weight(0)
            except Exception:
                pass
            # 空列表不写「待排文件 0」：这行字说明的是"没有东西"，
            # 它自己就是一句废话，还把唯一的入口往下压
            try:
                self.count_bar.grid_remove()
                self.bar_canvas.grid_remove()
            except Exception:
                pass
            self._refresh_status()
            self._refresh_actions()
            self._paint_drop()
            return

        # 有文件了：把空态挂上的「点哪都添加」摘掉，免得点列表空白处误开文件选择窗
        for w in (self.canvas, self.inner):
            try:
                w.unbind("<Button-1>")
                w.configure(cursor="")
            except Exception:
                pass
        try:
            self.shell.grid()
            self._dock_weight(1)
        except Exception:
            pass
        try:
            self.count_bar.grid()
            self.bar_canvas.grid()
        except Exception:
            pass
        self.count_label.configure(text=self._count_text())
        # 有文件后提示语让位，免得和计数挤在一行叠字
        self.hint_label.configure(text="")
        if getattr(self, "left_open", True) is False:
            try:
                self.left_btn.configure(text="文件 %d" % len(self.files))
            except Exception:
                pass
        for i, f in enumerate(self.files):
            self._row(i, f)
        self._refresh_status()
        # 行变了，动作条与拖放区跟着重算：守卫的结论只有一个出口
        self._refresh_actions()
        self._paint_drop()

    def _empty_state(self):
        # 空列表里不再画第二个虚线拖放框：左边那块已经写着「把文档拖进来」，
        # 右栏再画一遍就是同一件事的第三个入口（拖放区 / 这个框 / 添加文件）。
        wrap = tk.Frame(self.inner, bg=PANEL)
        wrap.pack(fill="both", expand=True)
        # 空态整块仍是可点的：点哪儿都打开文件选择。canvas 与 inner 是长命控件，
        # 一旦有文件就在 _refresh_rows 里解绑。
        for w in (wrap, self.canvas, self.inner):
            try:
                w.bind("<Button-1>", lambda e: self.add_files())
                w.configure(cursor="hand2")
            except Exception:
                pass
        self._recent_block(wrap)

    def _recent_block(self, parent):
        """空列表页的「最近」：点一条直接加回列表，× 从记录里删掉。
        文件已经不在的照样列出来、灰掉并标「已不在」——静悄悄消失比报错更让人困惑。"""
        if not self.recent:
            return
        head = tk.Frame(parent, bg=PANEL)
        head.pack(fill="x", padx=self.sp("s5"), pady=(self.sp("s4"), self.sp("s1")))
        tk.Label(head, text="最近", font=self.f_ui_xs, fg=FAINT, bg=PANEL).pack(side="left")
        for p in self.recent[:RECENT_MAX]:
            row = tk.Frame(parent, bg=PANEL)
            row.pack(fill="x", padx=self.sp("s5"), pady=self.px(1))
            gone = not os.path.exists(p)
            isdir = (not gone) and os.path.isdir(p)
            name = os.path.basename(p.rstrip("\\/")) or p
            txt = ("目录 · " if isdir else "") + name + ("（已不在）" if gone else "")
            b = self._button(row, "", lambda _p=p: self._open_recent(_p), level="text",
                             size="s", surface=PANEL)
            b.configure(anchor="w", justify="left", cursor="hand2")
            self.btn_text(b, elide(txt, self.tk_ui_s, self.px(198)))
            self.btn_color(b, FAINT if gone else MUTED)
            b.pack(side="left", fill="x", expand=True)
            Tooltip(b, p, self)
            x = self._button(row, "×", lambda _p=p: self._forget_recent(_p), level="text",
                             size="s", surface=PANEL)
            self.btn_color(x, FAINT)
            x.pack(side="right", padx=(self.sp("s1"), 0))

    def _open_recent(self, path):
        if not os.path.exists(path):
            self._log("找不到：%s" % path, "err")
            self._forget_recent(path)
            self._refresh_rows()
            return
        self.add_paths([path])

    def _forget_recent(self, path):
        key = os.path.normcase(os.path.abspath(path))
        self.recent = [p for p in self.recent
                       if os.path.normcase(os.path.abspath(p)) != key]
        self._refresh_rows()

    def _remember(self, path):
        """记一条「最近」：同一路径提到最前，最多留 RECENT_MAX 条"""
        try:
            full = os.path.abspath(path)
        except Exception:
            return
        self.recent = [p for p in self.recent
                       if os.path.normcase(os.path.abspath(p)) != os.path.normcase(full)]
        self.recent.insert(0, full)
        self.recent = self.recent[:RECENT_MAX]

    def _count_text(self):
        total = len(self.files)
        done = sum(1 for f in self.files if f["status"] == "已完成")
        bad = sum(1 for f in self.files if f["status"] == "失败")
        if done or bad:
            return "文件 %d · 已完成 %d%s" % (total, done, (" · 失败 %d" % bad) if bad else "")
        return "待排文件 %d" % total

    def _row_name_resize(self, lbl):
        """按标签真实宽度重折：两行放得下就两行，差一点就给三行，再放不下才省略"""
        try:
            w = lbl.winfo_width() - self.px(2)
            if w < self.px(40):
                return
            name = lbl._full_name
            txt = elide_lines(name, self.tk_song, w, 2)
            if "…" in txt:
                wide = elide_lines(name, self.tk_song, w, 3)
                if "…" not in wide:
                    txt = wide
            if txt != lbl._shown_name:
                lbl._shown_name = txt
                lbl.configure(text=txt)
        except Exception:
            pass

    def _row_wide(self, idx, f):
        """单栏列表行（v3.7）：一行说完「哪份、能不能排、现在什么状态」。

        v3.6 还是窄栏那套两行卡：一行名字被限在 196px 里，右边一大片空白，
        整行却占 84px 高——文件一多就像一串空盒子。这里按整宽重排：
        名字吃剩余宽度，状态与校验徽标靠右并排，行高 46，只留一条分隔线。
        """
        sel = idx == getattr(self, "sel_idx", -1)
        bg = DOCK if sel else PAPER
        row = tk.Frame(self.inner, bg=bg)
        row.pack(fill="x")
        line = tk.Frame(row, bg=bg, height=self.px(46))
        line.pack(fill="x")
        line.pack_propagate(False)

        bar = tk.Frame(line, bg=SEAL if sel else bg, width=self.px(3))
        bar.pack(side="left", fill="y")

        inner = tk.Frame(line, bg=bg)
        inner.pack(side="left", fill="both", expand=True,
                   padx=(self.sp("s3"), self.sp("s4")))

        close = tk.Label(inner, text="×", font=(self.ui_family, 11), fg=FAINT, bg=bg,
                         cursor="hand2")
        close.pack(side="right", padx=(self.sp("s3"), 0))

        rep = f.get("check")
        badge = None
        if rep is not None:
            errs, warns = rep.count(C.ERR), rep.count(C.WARN)
            if errs:
                txt, col = "待改 %d 处" % errs, SEAL
            elif warns:
                txt, col = "待确认 %d 处" % warns, WARN
            else:
                txt, col = "校验通过", OK_GREEN
            badge = tk.Label(inner, text=txt, font=self.f_ui_xs, fg=col, bg=bg,
                             cursor="hand2")
            badge.pack(side="right", padx=(0, self.sp("s4")))
            badge.bind("<Button-1>", lambda e, r=rep, p=f.get("out") or f["path"]:
                       CheckDialog(self, r, p))
        else:
            span = tk.Label(inner, text="", font=self.f_ui_xs, fg=FAINT, bg=bg, width=8)
            span.pack(side="right", padx=(0, self.sp("s4")))

        st_text = f.get("state") or f["status"]
        if f.get("state") and f.get("status") not in ("待排", "", None):
            st_text = "%s · %s" % (st_text, f["status"])
        if f.get("block") == "D" and f.get("note"):
            st_text = f["note"]
        st_fg = {"warn": WARN, "danger": SEAL}.get(f.get("tone"), MUTED)
        st = tk.Label(inner, text=st_text, font=self.f_ui_xs, fg=st_fg, bg=bg,
                      width=14, anchor="e")
        st.pack(side="right", padx=(0, self.sp("s4")))
        if f.get("err"):
            Tooltip(st, f["err"], self)

        # 名称与状态之间那条长长的白带（v3.7.1 截图红框）用两列常见元信息填上：
        # 「多大、什么时候改的」——文件管理器里就摆这两列，空着既没信息又像没画完。
        # pack 在 right 侧时后 pack 的靠左，所以先补大小、再补时间，屏幕上才是「大小 · 时间」。
        meta = []
        try:
            sz = os.path.getsize(f["path"])
            size_text = ("%.1f MB" % (sz / 1048576.0)) if sz >= 1048576 else (
                "%d KB" % max(1, int(round(sz / 1024.0))))
        except Exception:
            size_text = ""
        if size_text:
            lb = tk.Label(inner, text=size_text, font=self.f_ui_xs, fg=FAINT, bg=bg,
                          width=8, anchor="e")
            lb.pack(side="right", padx=(0, self.sp("s4")))
            meta.append(lb)
        try:
            mt_text = time.strftime("%m-%d %H:%M",
                                    time.localtime(os.path.getmtime(f["path"])))
        except Exception:
            mt_text = ""
        if mt_text:
            lb = tk.Label(inner, text=mt_text, font=self.f_ui_xs, fg=FAINT, bg=bg,
                          width=12, anchor="e")
            lb.pack(side="right", padx=(0, self.sp("s4")))
            meta.append(lb)

        dot = tk.Canvas(inner, width=self.px(8), height=self.px(8), bg=bg,
                        highlightthickness=0)
        dot.create_oval(0, 0, self.px(7), self.px(7), fill=f["color"], outline="")
        dot.pack(side="left", padx=(0, self.px(9)))

        nm = os.path.basename(f["path"])
        lbl = tk.Label(inner, text=elide(nm, self.tk_ui_s, self.px(420)), font=self.f_ui_s,
                       fg=INK, bg=bg, anchor="w")
        lbl.pack(side="left", fill="x", expand=True)
        lbl._full_name = nm
        lbl._shown_name = None
        lbl.bind("<Configure>", lambda e, w=lbl: self._row_wide_resize(w))
        Tooltip(lbl, nm, self)

        tk.Frame(row, bg=LINE, height=1).pack(fill="x")

        def open_it(_e=None):
            if f.get("out") and os.path.exists(f["out"]):
                self._safe_open(f["out"])
            else:
                self._safe_open(os.path.dirname(f["path"]))

        close.bind("<Button-1>", lambda e, i=idx: self._remove_one(i))

        widgets = [row, line, inner, lbl, st, dot] + meta
        for w in widgets:
            w.bind("<Button-1>", lambda e, i=idx: self.select_file(i))
            w.bind("<Double-Button-1>", open_it)
            # 右键菜单：打开成稿 / 打开原稿 / 打开所在文件夹 / 校验 / 移出列表
            w.bind("<Button-3>", lambda e, i=idx: self._row_menu(i, e))

        def tint(color):
            for w in tuple((inner, lbl, st, dot)) + tuple(meta):
                try:
                    w.configure(bg=color)
                except Exception:
                    pass

        for w in widgets + [close]:
            w.bind("<Enter>", lambda e: (tint(DOCK if not sel else HAIR),
                                         close.configure(fg=INK)), add="+")
            w.bind("<Leave>", lambda e: (tint(DOCK if sel else PAPER),
                                        close.configure(fg=FAINT)), add="+")

    def _row_wide_resize(self, lbl):
        try:
            w = lbl.winfo_width() - self.px(6)
            if w < self.px(60):
                return
            txt = elide(lbl._full_name, self.tk_ui_s, w)
            if txt != lbl._shown_name:
                lbl._shown_name = txt
                lbl.configure(text=txt)
        except Exception:
            pass

    def _row(self, idx, f):
        """窄栏里的文件行：第一行名字，第二行状态与校验结论，右侧一个 ×"""
        if getattr(self, "inline_list", False):
            self._row_wide(idx, f)
            return
        sel = idx == getattr(self, "sel_idx", -1)
        row = tk.Frame(self.inner, bg=PANEL)
        row.pack(fill="x")
        tk.Frame(row, bg=SEAL if sel else HAIR, height=1).pack(fill="x")

        line = tk.Frame(row, bg=PANEL)
        line.pack(fill="x")
        # 左侧竖条常在（3px），只是没选中时与底色同色：这样选中/取消不会让整行左右跳
        bar = tk.Frame(line, bg=SEAL if sel else PANEL, width=self.px(3))
        bar.pack(side="left", fill="y")

        body = tk.Frame(line, bg=DOCK if sel else PANEL)
        body.pack(side="left", fill="x", expand=True, padx=(self.sp("s3"), self.px(9)),
                  pady=self.sp("s2"))

        top = tk.Frame(body, bg=body["bg"])
        top.pack(fill="x")
        dot = tk.Canvas(top, width=self.sp("s2"), height=self.sp("s2"), bg=body["bg"],
                        highlightthickness=0)
        dot.create_oval(0, 0, self.px(7), self.px(7), fill=f["color"], outline="")
        dot.pack(side="left", anchor="n", padx=(0, self.px(7)), pady=(self.sp("s1"), 0))

        close = tk.Label(top, text="×", font=(self.ui_family, 11), fg=FAINT, bg=body["bg"],
                         cursor="hand2")
        close.pack(side="right", anchor="n")

        name = os.path.basename(f["path"])
        lbl = tk.Label(top, text=elide_lines(name, self.tk_song, self.px(196), 2),
                       font=self.f_song, fg=INK, bg=body["bg"], anchor="w", justify="left")
        lbl.pack(side="left", fill="x", expand=True)
        # 名字放不下就看悬停：卡片只有 250px，长标题（常见「1214-2027年…汇报」）靠 tooltip 补
        Tooltip(lbl, name, self)
        # 卡片实际可用宽度要等布局算完才知道，按真实宽度再折一次，窗口拖动也不跑版
        lbl._full_name = name
        lbl._shown_name = None
        lbl.bind("<Configure>", lambda e, w=lbl: self._row_name_resize(w))

        bottom = tk.Frame(body, bg=body["bg"])
        bottom.pack(fill="x", pady=(self.sp("s1"), 0))
        # 一行说清"这文件能干什么"：档位（可排版·可编辑）+ 现状（待排/已完成）
        st_text = f.get("state") or f["status"]
        if f.get("state") and f.get("status") not in ("待排", "", None):
            st_text = "%s · %s" % (st_text, f["status"])
        if f.get("block") == "D" and f.get("note"):
            st_text = f["note"]
        st_fg = {"warn": WARN, "danger": SEAL}.get(f.get("tone"), MUTED)
        st = tk.Label(bottom, text=st_text, font=self.f_ui_xs, fg=st_fg, bg=body["bg"])
        st.pack(side="left")
        if f.get("err"):
            Tooltip(st, f["err"], self)
        # 大小不进正文：它对公文员没有决策价值，挪进 tooltip。
        # 文件可以在加进来之后被移走/改名，读大小必须当成可能失败的事
        try:
            kb = max(1, os.path.getsize(f["path"]) // 1024)
            where = os.path.basename(os.path.dirname(f["path"])) or "本地"
            Tooltip(row, "%d KB · %s" % (kb, where), self)
        except Exception:
            Tooltip(row, "文件已不在原位置", self)

        rep = f.get("check")
        if rep is not None:
            errs, warns = rep.count(C.ERR), rep.count(C.WARN)
            if errs:
                txt, col = "待改 %d 处" % errs, SEAL
            elif warns:
                txt, col = "待确认 %d 处" % warns, WARN
            else:
                txt, col = "校验通过", OK_GREEN
            badge = tk.Label(bottom, text=txt, font=self.f_ui_xs, fg=col, bg=body["bg"],
                             cursor="hand2")
            badge.pack(side="right")
            badge.bind("<Button-1>", lambda e, r=rep, p=f.get("out") or f["path"]:
                       CheckDialog(self, r, p))

        def open_it(_e=None):
            self.select_file(idx)
            if f.get("out") and os.path.exists(f["out"]):
                self._safe_open(f["out"])
            else:
                self._safe_open(os.path.dirname(f["path"]))

        close.bind("<Button-1>", lambda e, i=idx: self._remove_one(i))

        widgets = [row, line, body, top, bottom, lbl, st, dot]
        for w in widgets:
            w.bind("<Button-1>", lambda e, i=idx: self.select_file(i))
            w.bind("<Double-Button-1>", open_it)
            w.bind("<Button-3>", lambda e, i=idx: self._row_menu(i))

        def tint(color):
            for w in (body, top, bottom, lbl, st, dot):
                try:
                    w.configure(bg=color)
                except Exception:
                    pass

        widgets_hover = widgets + [close]
        for w in widgets_hover:
            w.bind("<Enter>", lambda e: (tint(DOCK), close.configure(fg=INK),
                                         bar.configure(bg=SEAL if sel else HAIR)), add="+")
            w.bind("<Leave>", lambda e: (tint(DOCK if sel else PANEL), close.configure(fg=FAINT),
                                        bar.configure(bg=SEAL if sel else PANEL)), add="+")

    # ---------------------------------------------------------------- 任务
    def collect_cfg(self):
        base = E.PRESETS[self.preset_key]
        cfg = dict(base)
        cfg["margins_mm"] = {}
        for k, var in self.margin_vars.items():
            try:
                cfg["margins_mm"][k] = float(var.get())
            except ValueError:
                cfg["margins_mm"][k] = base["margins_mm"][k]
        cfg["line_mode"] = "multiple" if self.unit_box.get() == "倍" else "fixed"
        try:
            cfg["line_value"] = float(self.line_value.get())
        except ValueError:
            cfg["line_value"] = base["line_value"]
        try:
            cfg["indent_chars"] = float(self.indent_var.get())
        except ValueError:
            cfg["indent_chars"] = 2
        # 文字样式：正文 + 公文标题 + 各级标题统一从 style_store 写出
        # （含 font_body/size_body，控件上显示的可能是别的角色，不能直读）
        self._styles_to_cfg(cfg, base)
        cfg["page_numbers"] = self.add_pagenum.get()
        cfg["remove_blank"] = self.del_blank.get()
        cfg["page_pos"] = dict(POS_CHOICES).get(self.pos_box.get(), "odd_even")
        cfg["inline_h2"] = True          # 固定规则，界面不再提供开关
        cfg["header"] = self.header_cfg()
        # 版记：数值（字号/行距/线粗/段前/左右空）沿用该标准的默认值，
        # 界面只管四件事——开不开、抄送给谁、谁印发、哪天印发
        tail = dict(base.get("版记") or {})
        tail.update({"启用": bool(self.tail_on.get()),
                     "抄送": self.tail_cc.get().strip(),
                     "印发机关": self.tail_org.get().strip(),
                     "印发日期": self.tail_date.get().strip(),
                     "贴版心": bool(self.tail_pin.get())})
        cfg["版记"] = tail
        # 部件：只接管「开不开、位置、线粗、括号规范」，其余数值仍来自规则
        parts = dict(base.get("部件") or {})
        gut = dict(parts.get("装订线") or {})
        gut["启用"] = bool(self.gutter_on.get())
        try:
            gut["距左_mm"] = float(self.gutter_dist.get())
        except ValueError:
            pass
        try:
            gut["线粗_八分之一磅"] = float(self.gutter_w.get())
        except ValueError:
            pass
        parts["装订线"] = gut
        parts["六角括号"] = {"启用": bool(self.bracket_on.get())}
        cfg["部件"] = parts
        return cfg

    def header_cfg(self):
        if not self.header_on.get():
            return {"enabled": False}
        h = self.active_header()
        if not h:
            return {"enabled": False}
        d = dict(h)
        d["enabled"] = bool((d.get("org") or "").strip())
        return d

    def start(self):
        # 守卫：一份稿子都没有时，F5 / Ctrl+Enter / 按钮都不该能进来。
        # 之前只把菜单项置灰，键盘照样能把空批次"跑"一遍，然后什么也不发生。
        if not self.files:
            self._notify("先把稿子加进来")
            self._flash_add()
            return
        if not self.running and getattr(self, "wiz", None) is not None:
            # 菜单与 Ctrl+Enter 可以从任何页直呼排版：先把页位归到第二步，
            # 这一步不是"跳过守卫"，只是把入口对齐——守卫仍由 act("start") 判
            if self.wiz.step != WZ.STEP_STYLE:
                self.wiz.step = WZ.STEP_STYLE
                self.show_step(WZ.STEP_STYLE)
            if not self.wiz.busy:
                self.wiz.act("start")
        if self.running:
            self.stop_flag = True
            self._log("正在结束当前任务…", "err")
            return
        # 结果过期（改过配置）或不齐（回第一步清过结果）时，可排文件打回「待排」，
        # 否则 todo 恒空、重排永远跑不起来——迭代6「回退后下一步点不动」的另一半。
        if getattr(self, "wiz", None) is not None:
            need = self.wiz.stale or any(
                self.wiz.editable(i) and not self.wiz.result.get(i)
                for i in range(len(self.files)))
            if need:
                for i, f in enumerate(self.files):
                    if self.wiz.editable(i) and f.get("status") != "待排":
                        f.update(status="待排", color=MUTED, out="", err="")
                self._refresh_rows()
        todo = [i for i, f in enumerate(self.files) if f["status"] in ("待排", "失败")]
        if not todo:
            self._log("没有需要处理的文件。", "err")
            # 没活可干也要把 busy 归还，否则状态机永远停在「排版中」，
            # 「下一步」再点就是「已在排版」——界面看着死掉
            if getattr(self, "wiz", None) is not None and self.wiz.busy:
                self.wiz.act("cancel")
            self._refresh_actions()
            return
        cfg = self.collect_cfg()
        custom = (self.use_custom_dir.get() and self.out_dir) or ""
        to_pdf = self.to_pdf.get()
        if cfg["header"].get("enabled"):
            self._log("版头：%s" % cfg["header"].get("org", ""), "dim")
        if cfg["版记"].get("启用"):
            _t = cfg["版记"]
            if not any((_t.get("抄送"), _t.get("印发机关"), _t.get("印发日期"))):
                self._log("版记已勾选，但抄送、印发机关、印发日期都空着，本次不出版记", "err")
            else:
                self._log("版记：%s" % " / ".join(
                    x for x in (_t.get("抄送"), _t.get("印发机关"), _t.get("印发日期")) if x),
                    "dim")
                if _t.get("贴版心", True):
                    self._log("版记末条线将贴到版心下边缘（排版后借 Word 量一次，约多花 2 秒）",
                              "dim")
        gt = (cfg.get("部件") or {}).get("装订线") or {}
        if gt.get("启用"):
            self._log("装订线：距左边缘 %gmm，线粗 %g/8 磅"
                      % (gt.get("距左_mm", 10), gt.get("线粗_八分之一磅", 6)), "dim")
        # 批次清单：统一放数据目录 jobs，不再落进源文件目录（迭代17）
        self.journal_path = J.path_for(P.jobs_dir())
        self._log("批次清单：%s（中断后重开可接着排）" % self.journal_path, "dim")
        _last = J.summary(self.journal_path)
        if _last:
            self._log(_last, "dim")
        # 默认工作区：清掉本批不再使用的旧中间稿，重排不会堆出「(2)」副本；
        # 「指定目录」为用户明确指定的成品目录，不清
        if not custom:
            keep = [f.get("out") for f in self.files
                    if f.get("out") and f.get("status") == "已完成"]
            self._purge_work_drafts(keep)
        self.running = True
        self.stop_flag = False
        self.failures = []
        self._cta_state("停止", CHIP_BG)
        for i in todo:
            self.files[i].update(status="排队中", color=WARN)
        self._refresh_rows()
        self._refresh_status()
        self._paint_progress(0, len(todo))
        self._log("开始排版：%d 份。" % len(todo), "run")
        ov_all = {p: dict(v) for p, v in self.overrides.items() if v}
        threading.Thread(target=self._worker,
                         args=(todo, cfg, custom, to_pdf, bool(self.auto_check.get()), ov_all,
                               self.journal_path),
                         daemon=True).start()

    def _worker(self, todo, cfg, custom_out, to_pdf, auto_check=True, ov_all=None, journal=None):
        fonts = E.installed_fonts()
        ov_all = ov_all or {}
        done = 0
        for pos, i in enumerate(todo):
            if self.stop_flag:                 # 取消检查点：停在文件边界，不留半份产物
                if journal:
                    J.record(journal, self.files[i]["path"], "cancelled")
                self.q.put(("status", i, "已取消", FAINT))
                continue
            path = self.files[i]["path"]
            self.q.put(("status", i, "处理中", WARN))
            self.q.put(("log", "处理：%s" % os.path.basename(path), "run"))
            if journal:
                J.record(journal, path, "start")
            try:
                # 迭代17：中间稿落数据目录 temp/排版结果，不写进源文件目录
                out_dir = custom_out or P.work_dir()
                ov = ov_all.get(path)
                if ov:
                    self.q.put(("log", "  结构改判 %d 处按人工判法排" % len(ov), "dim"))
                dst, _pdf = E.process_file(
                    path, out_dir, cfg, fonts, to_pdf,
                    lambda m: self.q.put(("log", m.strip(), "dim")), overrides=ov)
                self.q.put(("done", i, "已完成", OK_GREEN, dst, ""))
                if journal:
                    J.record(journal, path, "done", dst=dst)
                done += 1
                self.q.put(("log", "  完成：" + os.path.basename(dst), "ok"))
                if auto_check:
                    try:
                        rep = C.check_docx(dst, cfg=cfg, preset_key=self.preset_key,
                                           pdf=_pdf or C.sibling_pdf(dst),
                                           log=lambda m: self.q.put(("log", "  " + m.strip(), "dim")))
                        self.q.put(("check", i, rep))
                    except Exception as exc:
                        self.q.put(("log", "  校验失败：%s" % exc, "dim"))
            except E.EngineError as exc:
                if journal:
                    J.record(journal, path, "fail", note=exc.message)
                self.q.put(("done", i, "失败", SEAL, "", str(exc)))
                self.q.put(("fail", i, exc.code, exc.message, exc.hint))
                self.q.put(("log", "  失败：%s" % exc.message, "err"))
            except Exception as exc:
                if journal:
                    J.record(journal, path, "fail", note=str(exc))
                self.q.put(("done", i, "失败", SEAL, "", str(exc)))
                self.q.put(("fail", i, "UNKNOWN", str(exc), ""))
                self.q.put(("log", "  失败：%s" % exc, "err"))
            self.q.put(("progress", done, len(todo)))
        self.q.put(("finish", done, len(todo)))

    def _paint_progress(self, done, total):
        """进度条：100ms 追上目标宽度。排版很快时看着是连续长上去，不是一格一格跳"""
        try:
            w = self.bar_canvas.winfo_width()
            if w < 2:
                w = self.px(560)
            frac = 0.0 if not total else float(done) / total
            target = int(w * frac)
            cur = self.bar_canvas.coords(self.bar_fill)
            start = int(cur[2]) if cur else 0
            h = self.px(3)
            if not hasattr(self, "_bar_tween"):
                self._bar_tween = MO.Tween(self.root)

            def step(p):
                self.bar_canvas.coords(self.bar_fill, 0, 0,
                                       int(round(start + (target - start) * p)), h)
            self._bar_tween.run(self.dur("fast"), step)
        except Exception:
            pass

    def _poll(self):
        try:
            while True:
                msg = self.q.get_nowait()
                kind = msg[0]
                if kind == "status":
                    i, txt, color = msg[1], msg[2], msg[3]
                    if i < len(self.files):
                        self.files[i].update(status=txt, color=color)
                        self._refresh_rows()
                elif kind == "done":
                    i, txt, color, out, err = msg[1], msg[2], msg[3], msg[4], msg[5]
                    if i < len(self.files):
                        # 重新排版会作废旧导出状态（迭代18：exported_path 只认最后一次导出）
                        self.files[i].update(status=txt, color=color, out=out, err=err,
                                             exported_path="")
                        self._refresh_rows()
                elif kind == "check":
                    i, rep = msg[1], msg[2]
                    if i < len(self.files):
                        self.files[i]["check"] = rep
                        self._refresh_rows()
                        tag = "ok" if not rep.count(C.ERR) else "err"
                        self.q.put(("log", "  校验：%s" % rep.verdict, tag))
                elif kind == "fail":
                    i, code, message, hint = msg[1], msg[2], msg[3], msg[4]
                    name = os.path.basename(self.files[i]["path"]) if i < len(self.files) else ""
                    self.failures.append({"name": name, "code": code,
                                          "message": message, "hint": hint})
                elif kind == "log":
                    self._log(msg[1], msg[2])
                elif kind == "progress":
                    self._paint_progress(msg[1], msg[2])
                else:
                    self.running = False
                    self._log("完成 %d / %d 个文件。" % (msg[1], msg[2]), "ok")
                    # 状态机收口：排版结束才允许进第三步。失败不进——留在第二步改配置
                    if getattr(self, "wiz", None) is not None:
                        if msg[1]:
                            self.wiz.act("done", pages=msg[1])
                            self.wiz.step = WZ.STEP_PREVIEW
                            self.show_step(WZ.STEP_PREVIEW)
                            self._refresh_struct()
                            self._refresh_verdict()
                        else:
                            self.wiz.act("fail", reason="没有文件排成功")
                    self._refresh_status()
                    if msg[1]:
                        self._out_ready = True
                        last = [i for i, f in enumerate(self.files)
                                if f.get("status") == "已完成"]
                        if last:
                            self.select_file(last[-1])
                    if self.open_after.get() and msg[1]:
                        self._open_out()
                    if self.failures:
                        self.root.after(160, self._report_failures)
        except queue.Empty:
            pass
        try:
            self._poll_id = self.root.after(120, self._poll)
        except Exception:
            pass

    def stop_polling(self):
        """窗口关掉前把定时器摘掉，免得退出时刷 invalid command name"""
        try:
            if getattr(self, "_poll_id", None):
                self.root.after_cancel(self._poll_id)
                self._poll_id = None
        except Exception:
            pass

    def _report_failures(self):
        """跑完把失败原因集中弹一次，按原因码给可操作的下一步"""
        items, seen = [], set()
        for f in self.failures:
            key = (f["code"], f["name"])
            if key in seen:
                continue
            seen.add(key)
            items.append(f)
        self.failures = []
        if not items:
            return
        lines = []
        for f in items[:8]:
            msg = f["message"]
            if f["name"] and msg.endswith(f["name"]):
                msg = msg[: -len(f["name"])].rstrip("：: ")
            lines.append("· %s\n   %s" % (f["name"], msg))
            hint = f.get("hint") or E.ERR_HINTS.get(f.get("code"), "")
            if hint:
                lines.append("   建议：%s" % hint)
        more = ""
        if len(items) > 8:
            more = "\n（另有 %d 个文件同类问题，详见下方日志）" % (len(items) - 8)
        title = "有 %d 个文件没能排版" % len(items)
        body = "\n".join(lines) + more
        self._notify("%s，详情见日志" % title, "err", detail=body)

    # ---------------------------------------------------------------- 杂项
    def btn_color(self, b, fg):
        """改文字入口的常驻颜色（语义色由调用方决定，状态机只管明暗）"""
        g = getattr(b, "_gw", None)
        if g:
            g["face"] = dict(g["face"], fg=fg)
            b.configure(fg=fg)
            self._btn_paint(b)
        return b

    def _notify(self, text, kind="info", detail=""):
        """轻提示：右下角弹一条，长内容同时写进日志——不打断手上的操作。
        需要人点「是/否」的确认仍走系统对话框（那类必须挡住人）。"""
        try:
            self.toast.show(text, kind)
        except Exception:
            pass
        if detail:
            self._log(detail, "err" if kind == "err" else None)

    # ---------------------------------------------------------------- 状态栏（唯一产出点）
    def _status_of(self):
        """一句话结论 + 一个可选入口。任何时间点只允许一个结论，禁止"通过 + N 项待确认"并存。"""
        files = getattr(self, "files", [])
        if getattr(self, "running", False):
            done = sum(1 for f in files if f["status"] == "已完成")
            return ("排版中 %d/%d" % (done, len(files)), None, MUTED)
        if not files:
            return ("未选择文件", None, FAINT)
        bad = sum(1 for f in files if f["status"] == "失败")
        if bad:
            return ("%d 份失败 →" % bad, "log", SEAL)
        err = warn = checked = styled = 0
        for f in files:
            if f.get("out"):
                styled += 1
            rep = f.get("check")
            if rep is None:
                continue
            checked += 1
            err += rep.count(C.ERR)
            warn += rep.count(C.WARN)
        if err:
            return ("%d 处需改 →" % err, "check", SEAL)
        if warn:
            return ("%d 处需确认 →" % warn, "check", WARN)
        if checked and checked >= max(1, styled):
            return ("校验通过", "check", OK_GREEN)
        if styled:
            return ("未校验", "check", MUTED)
        return ("未排版", None, MUTED)

    def _refresh_status(self):
        """状态行只有一个写者（动作条）。这里只是「有变化了，重算一遍」的入口。"""
        try:
            self._refresh_actions()
        except Exception:
            pass

    def _status_click(self, _e=None):
        """状态栏是可点的：结论后面那个箭头就是入口"""
        act = getattr(self, "_status_action", None)
        if act == "check":
            worst = None
            for f in getattr(self, "files", []):
                rep = f.get("check")
                if rep is None:
                    continue
                score = rep.count(C.ERR) * 10 + rep.count(C.WARN)
                if worst is None or score > worst[0]:
                    worst = (score, rep, f.get("out") or f["path"])
            if worst:
                CheckDialog(self, worst[1], worst[2])
                return
        self._toggle_log()

    def _log(self, text, tag=None):
        line = nice_log(text)
        stamp = datetime.datetime.now().strftime("%m-%d %H:%M:%S") + "  "
        self.log.configure(state="normal")
        self.log.insert("end", stamp, "ts")
        self.log.insert("end", line + "\n", tag or ())
        self.log.see("end")
        self.log.configure(state="disabled")
        # 状态栏不跟日志跑：它只显示「当前结论 + 一个入口」，由 _refresh_status 单点产出
        self._refresh_status()

    def _toggle_log(self):
        """日志抽屉：状态栏之上展开一条，160ms 高度过渡；减少动效时直接到位"""
        self._slide_log(not self.drawer_open)

    def _toggle_log_from_settings(self):
        """设置里的勾选框：与状态栏「日志」是同一个开关，两处永不打架"""
        want = False
        try:
            want = bool(self.log_chk_var.get())
        except Exception:
            want = not self.drawer_open
        if want != getattr(self, "drawer_open", False):
            self._slide_log(want)

    def _log_from_var(self):
        """勾选框变了才动抽屉；_slide_log 回写变量时带闸，不会打成一团。"""
        if getattr(self, "_log_syncing", False):
            return
        self._toggle_log_from_settings()

    def _slide_log(self, open_):
        """抽屉直接开合，不做高度补间。
        旧版靠 Tween 改 Text 的 height 再等它重排，某种主题/动效组合下补间没跑起来，
        结果点「日志」什么也看不到——按钮像是坏的。这里改成确定性的一套：
        pack 进去、按行数定高、抬到最前，开关各一步。
        """
        try:
            max_h = self._log_rows()
            if open_:
                self.drawer.pack(side="bottom", fill="x", padx=self.px(28),
                                 pady=(0, self.px(9)), before=self.foot)
                self.log.configure(height=max_h)
                self.drawer.lift()
                self.log_btn.configure(text="日志 ▾")
                self.drawer_open = True
                self.root.after(60, lambda: self.log.see("end"))
            else:
                self.log_btn.configure(text="日志 ▸")
                self.drawer_open = False
                self.drawer.pack_forget()
                self.log.configure(height=max_h)
        except Exception:
            pass
        # 设置窗还开着时，把勾选框跟抽屉实际状态对齐（带回写闸，避免自激）
        self._log_syncing = True
        try:
            if getattr(self, "log_chk_var", None) is not None:
                if bool(self.log_chk_var.get()) != bool(open_):
                    self.log_chk_var.set(bool(open_))
        except Exception:
            pass
        finally:
            self._log_syncing = False

    def _load_settings(self):
        if not os.path.exists(_settings_file()):
            return
        try:
            with open(_settings_file(), "r", encoding="utf-8") as f:
                s = json.load(f)
        except Exception:
            return
        try:
            if s.get("preset") in E.PRESETS:
                self.apply_preset(s["preset"], quiet=True)
            # 文字样式：优先读 styles 全槽位；老设置文件回落到 body/title 两个槽
            styles = s.get("styles") or {}
            if isinstance(styles, dict) and styles:
                for key, _label in STYLE_ROLES:
                    slot = styles.get(key)
                    if isinstance(slot, dict):
                        self.style_store[key] = {
                            "font": slot.get("font") or self.style_store.get(key, {}).get("font"),
                            "size": slot.get("size") or self.style_store.get(key, {}).get("size"),
                            "bold": bool(slot.get("bold", self.style_store.get(key, {}).get("bold"))),
                            "italic": bool(slot.get("italic", self.style_store.get(key, {}).get("italic"))),
                        }
            else:
                b = self.style_store.setdefault("body", {})
                b["font"] = s.get("font", b.get("font"))
                b["size"] = s.get("size", b.get("size"))
                b["bold"] = bool(s.get("body_bold", False))
                b["italic"] = bool(s.get("body_italic", False))
                t = self.style_store.setdefault("title", {})
                t["font"] = s.get("title_font", t.get("font"))
                t["size"] = s.get("title_size", t.get("size"))
                t["bold"] = bool(s.get("title_bold", False))
                t["italic"] = bool(s.get("title_italic", False))
            # 四级标题与正文共用 font_body：老设置里 h4 槽可能还是旧字体，统一跟着正文走
            if self.style_store.get("body", {}).get("font"):
                self.style_store.setdefault("h4", {})["font"] = self.style_store["body"]["font"]
            self._sync_style_ui()
            self.line_value.set(str(s.get("line", "29")))
            self.unit_box.set(s.get("unit", "磅"))
            self.indent_var.set(str(s.get("indent", "2")))
            for k, v in (s.get("margins") or {}).items():
                if k in self.margin_vars:
                    self.margin_vars[k].set(str(v))
            self.to_pdf.set(bool(s.get("pdf", False)))
            self.open_after.set(bool(s.get("open_after", False)))
            self.add_pagenum.set(bool(s.get("pagenum", True)))
            self.del_blank.set(bool(s.get("del_blank", True)))
            self.auto_check.set(bool(s.get("auto_check", True)))
            if s.get("theme") in dict(THEME_ORDER):
                self.theme_key = s["theme"]
            if "manual_show" in s:
                self.manual_show.set(bool(s["manual_show"]))
            # 迭代11：旧版 settings.json 里的 auto_update / update_interval /
            # update_urls / update_allow_local 不再读取，更新配置只认 gw_update_config。
            if s.get("motion") in ("auto", "on", "off"):
                self.motion_pref = s["motion"]
            self.pos_box.set(s.get("pos", POS_CHOICES[0][0]))
            bj = s.get("banji") or {}
            if isinstance(bj, dict):
                self.tail_on.set(bool(bj.get("on", False)))
                self.tail_cc.set(bj.get("cc", "") or "")
                self.tail_org.set(bj.get("org", "") or "")
                self.tail_date.set(bj.get("date", "") or "")
                self.tail_pin.set(bool(bj.get("pin", True)))
            pt = s.get("parts") or {}
            if isinstance(pt, dict):
                self.gutter_on.set(bool(pt.get("gutter_on", False)))
                if pt.get("gutter_dist"):
                    self.gutter_dist.set(str(pt["gutter_dist"]))
                if pt.get("gutter_w"):
                    self.gutter_w.set(str(pt["gutter_w"]))
                self.bracket_on.set(bool(pt.get("bracket_on", True)))
            if isinstance(s.get("recent"), list):
                seen = set()
                rec = []
                for p in s["recent"]:
                    if isinstance(p, str) and p and p not in seen:
                        seen.add(p)
                        rec.append(p)
                self.recent = rec[:RECENT_MAX]
            self.overrides = self._ov_from_save(s.get("overrides"))
            if s.get("out_dir") and os.path.isdir(s["out_dir"]):
                self.out_dir = s["out_dir"]
                self.use_custom_dir.set(bool(s.get("use_dir", False)))
                self._refresh_dir_label()
            if isinstance(s.get("headers"), list) and s["headers"]:
                self.headers = [dict(new_header(), **h) for h in s["headers"]]
            if s.get("active_header"):
                self.active_id = s["active_header"]
            self.header_on.set(bool(s.get("header_on", False)))
            if s.get("editor") and getattr(self, "editor_box", None) is not None:
                for label, key in self.editor_choices:
                    if key == s["editor"]:
                        self.editor_box.set(label)
                        break
            if "inline_h2" in s:
                self.inline_h2.set(bool(s["inline_h2"]))
            if s.get("preview_engine") in ("paint", "auto", "word", "wps") and \
                    (s["preview_engine"] != "paint" or s.get("preview_engine_user")):
                self.engine_pref = s["preview_engine"]
                self.engine_user = True
                PV.set_engine(self.engine_pref)
                if hasattr(self, "preview_box"):
                    for label, key in self.preview_choices:
                        if key == self.engine_pref:
                            self.preview_box.set(label)
                            break
                self._refresh_preview_hint()
            geom = s.get("geom")
            if geom:
                # 只还原「普通窗口」的几何：最大化/超出屏幕的旧值会把界面挤到屏幕外
                m = re.match(r"^(\d+)x(\d+)([+-]\d+)([+-]\d+)$", str(geom).strip())
                if m:
                    gw, gh = int(m.group(1)), int(m.group(2))
                    gh = min(gh, int(self._max_win_h() / max(UI_K, 0.5)))
                    gx, gy = int(m.group(3)), int(m.group(4))
                    sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
                    if (self.px(T.MINWIN["w"]) <= gw < sw - self.px(6)
                            and self.px(T.MINWIN["h"]) <= gh < sh - self.px(6)):
                        gx = max(0, min(gx, sw - gw))
                        gy = max(0, min(gy, sh - gh))
                        self._want = (gw, gh)
                        fit_size(self.root, gw, gh, gx, gy)
                elif re.match(r"^(\d+)x(\d+)", str(geom).strip()):
                    m2 = re.match(r"^(\d+)x(\d+)", str(geom).strip())
                    gw, gh = int(m2.group(1)), int(m2.group(2))
                    gh = min(gh, int(self._max_win_h() / max(UI_K, 0.5)))
                    sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
                    if (self.px(T.MINWIN["w"]) <= gw < sw - self.px(6)
                            and self.px(T.MINWIN["h"]) <= gh < sh - self.px(6)):
                        self._want = (gw, gh)
                        fit_size(self.root, gw, gh)
        except Exception:
            pass

    def _fit_window(self):
        """窗口高度不够装下所有控件时自动长高，免得底部按钮被切掉一截"""
        try:
            self.root.update_idletasks()
            need = self.root.winfo_reqheight()
            sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
            cur = int(self.root.winfo_height() / UI_K)
            limit = int(self._max_win_h() / max(UI_K, 0.5))
            if cur < need - 2 or cur > limit:
                h = limit if cur > limit else min(max(need, cur), limit)
                w = int(self.root.winfo_width() / UI_K)
                self._want = (w, h)
                fit_size(self.root, w, h)
        except Exception:
            pass

    # ---------------------------------------------------------------- 外观
    def _max_win_h(self):
        """窗口高度上限（物理像素）：工作区的 82%，且不低于内容能用的最小高度。

        迭代9 之前初始窗口会顶到工作区边缘（125% 缩放下 1072/1150），
        第一步空态上半屏全是留白；恢复旧几何、DPI 校准、_fit_window
        自动长高三条路都会把高度重新撑回去，所以上限只在这里定一次。
        """
        wa = self._work_area()
        avail = (wa[3] - wa[1]) if wa else (self.root.winfo_screenheight() - self.px(48))
        return max(int(avail * 0.82), int(self.px(560)))

    def _work_area(self):
        """当前显示器工作区（物理像素，已扣掉任务栏）。拿不到就退回屏幕高减 48。"""
        try:
            import ctypes
            from ctypes import wintypes
            rc = wintypes.RECT()
            if ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rc), 0):
                if rc.right - rc.left > 200 and rc.bottom - rc.top > 200:
                    return rc.left, rc.top, rc.right, rc.bottom
        except Exception:
            pass
        return None

    def _clamp_window(self):
        """把窗口夹进工作区。恢复旧尺寸、换显示器、换缩放之后，
        底栏和主按钮不能落到任务栏后面——v3.4.0 在 1920×1200 上就掉过一次。"""
        if getattr(self, "fs", False):
            return
        try:
            self.root.update_idletasks()
            ww, wh = self.root.winfo_width(), self.root.winfo_height()
            if ww < 200 or wh < 200:
                return
            wa = self._work_area()
            if wa:
                maxw, maxh = wa[2] - wa[0], wa[3] - wa[1]
            else:
                maxw = self.root.winfo_screenwidth()
                maxh = self.root.winfo_screenheight() - self.px(48)
            w, h = min(ww, maxw), min(wh, maxh, self._max_win_h())
            x, y = self.root.winfo_x(), self.root.winfo_y()
            x = max(0, min(x, maxw - w))
            y = max(0, min(y, maxh - h))
            if (w, h) != (ww, wh) or (x, y) != (self.root.winfo_x(), self.root.winfo_y()):
                self.root.geometry("%dx%d+%d+%d" % (w, h, x, y))
        except Exception:
            pass

    def _apply_geom(self, geom):
        """把重建前的几何原样贴回去，再夹一次工作区。"""
        try:
            self.root.geometry(geom)
            self.root.update_idletasks()
        except Exception:
            pass
        self._clamp_window()

    # 选主题的入口搬到右栏「设置」页的四宫格（`_build_settings`），头部胶囊点一下就跳过去。
    # 这里只留「切主题」本身，弹菜单与动效开关都不在头部了。
    def set_theme(self, key):
        if key == self.theme_key:
            return
        self.theme_key = key
        # 系统可能在这期间被切到高对比，换皮时顺手重读一次
        self.hc = apply_contrast(MO.system_high_contrast())
        apply_theme(key)
        self.save_settings()
        self._rebuild()
        try:
            self.root.after(60, self._tint_titlebar)
        except Exception:
            pass
        self._log("已切换为%s" % theme_name(key), "dim")

    def _rebuild(self):
        """换色后整套界面重画一遍（颜色都在建控件时读取，重建最省事也最不漏）"""
        keep = ""
        try:
            keep = self.log.get("1.0", "end-1c")
        except Exception:
            pass
        tab = getattr(self, "tab", "format")      # _build() 会把 tab 复位成「版式」，先记下来
        # 重建前后必须一致的三件事：当前在第几步、窗口多大、日志抽屉开没开。
        # v3.5.0 之前只记 tab，于是换主题后底栏停在第 3 步、内容区却退回第 1 步。
        step = getattr(getattr(self, "wiz", None), "step", 0)
        geom = ""
        try:
            geom = self.root.geometry()
        except Exception:
            pass
        drawer_open = bool(getattr(self, "drawer_open", False))
        rules_open = False
        for w in list(self.root.winfo_children()):
            if getattr(w, "_is_rules", False):
                rules_open = True
        set_win = getattr(self, "settings_win", None)
        settings_open = bool(set_win is not None
                             and (set_win.winfo_exists() if hasattr(set_win, "winfo_exists")
                                  else False))
        self.settings_win = None
        for w in list(self.root.winfo_children()):
            try:
                w.destroy()
            except Exception:
                pass
        self.root.configure(bg=PAPER)
        self._build()
        try:
            self.root.update_idletasks()
        except Exception:
            pass
        self._refresh_rows()
        self._refresh_header_ui()
        try:
            self.switch_tab(tab)
        except Exception:
            pass
        # 先把步进接回来，再谈别的：这一步不做，后面所有刷新都作用在第 1 步那个页面上。
        try:
            self.show_step(step)
        except Exception:
            pass
        if keep:
            try:
                self.log.configure(state="normal")
                self.log.delete("1.0", "end")
                self.log.insert("1.0", keep)
                self.log.configure(state="disabled")
                self.log.see("end")
            except Exception:
                pass
        # 尺寸不跟着新控件走：重建前多大，重建后还多大（超屏才夹）
        if geom:
            self.root.after(30, lambda g=geom: self._apply_geom(g))
        else:
            self.root.after(40, self._fit_window)
        self.root.after(60, self._apply_layout)
        if drawer_open:
            self.root.after(90, lambda: self._slide_log(True))
        if getattr(self, "sel_idx", -1) >= 0:
            # 换色重建后把刚才选中那份的预览接回来
            self.root.after(140, lambda: self.select_file(self.sel_idx))
        if rules_open:
            # 换色会把弹出的窗口一并销毁；规则窗是常看的，顺手开回来
            self.root.after(120, self.open_rules)
        if settings_open:
            # 在设置窗里点了另一套外观：重建后把这个二级窗开回来，挑完再关
            self.root.after(140, self.open_settings)

    def _geom_to_save(self):
        """记住窗口位置和大小；最大化（或已超出屏幕）时不记，免得下次启动界面被挤到屏幕外。
        存的是物理像素（winfo_*），恢复时再经 fit_size 换回 Tk 认的单位。"""
        try:
            gw = int(round(self.root.winfo_width() / UI_K))
            gh = int(round(self.root.winfo_height() / UI_K))
            gx = int(round(self.root.winfo_x() / UI_K))
            gy = int(round(self.root.winfo_y() / UI_K))
            sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
            if gw <= 1 or gh <= 1:
                return ""
            if gw >= sw - self.px(6) or gh >= sh - self.px(6):
                return ""
            if gw < self.px(T.MINWIN["w"]) or gh < self.px(T.MINWIN["h"]):
                return ""
            return "%dx%d+%d+%d" % (gw, gh, max(0, gx), max(0, gy))
        except Exception:
            return ""

    def _ov_to_save(self):
        """改判表跟文件走：连文件名一起记，再用「修改时间 + 大小」对指纹。

        稿子改了字，指纹就对不上，加载时这条改判自动作废——比记住段号却套在
        新内容上要安全。
        """
        out = {}
        for path, ov in (self.overrides or {}).items():
            clean = dict((str(i), k) for i, k in (ov or {}).items() if k)
            if not clean or not path or not os.path.exists(path):
                continue
            try:
                st = os.stat(path)
            except OSError:
                continue
            out[path] = {"mt": round(st.st_mtime, 1), "sz": st.st_size,
                         "ov": clean}
        return out

    def _ov_from_save(self, raw):
        """读回改判表；文件不在了、或被改过，这一份就不认"""
        out = {}
        if not isinstance(raw, dict):
            return out
        for path, rec in raw.items():
            if not isinstance(rec, dict) or not os.path.exists(path):
                continue
            try:
                st = os.stat(path)
            except OSError:
                continue
            if abs(round(st.st_mtime, 1) - float(rec.get("mt", -1))) > 0.5 \
                    or int(rec.get("sz", -1)) != st.st_size:
                continue
            ov = rec.get("ov") or {}
            got = {}
            for k, v in ov.items():
                try:
                    got[int(k)] = str(v)
                except (TypeError, ValueError):
                    continue
            if got:
                out[path] = got
        return out

    def save_settings(self):
        self._stash_style()
        body = self.style_store.get("body") or {}
        title = self.style_store.get("title") or {}
        s = {
            "preset": self.preset_key,
            # styles：6 个角色全量；下面 font/size/body_* 等是给老版本读的镜像
            "styles": {k: dict(v) for k, v in self.style_store.items()},
            "font": body.get("font", ""),
            "size": body.get("size", ""),
            "title_font": title.get("font", ""),
            "title_size": title.get("size", ""),
            "body_bold": bool(body.get("bold")),
            "body_italic": bool(body.get("italic")),
            "title_bold": bool(title.get("bold")),
            "title_italic": bool(title.get("italic")),
            "line": self.line_value.get(),
            "unit": self.unit_box.get(),
            "indent": self.indent_var.get(),
            "margins": {k: v.get() for k, v in self.margin_vars.items()},
            "pdf": self.to_pdf.get(),
            "open_after": self.open_after.get(),
            "pagenum": self.add_pagenum.get(),
            "del_blank": self.del_blank.get(),
            "auto_check": self.auto_check.get(),
            "pos": self.pos_box.get(),
            "out_dir": self.out_dir,
            "use_dir": self.use_custom_dir.get(),
            "header_on": self.header_on.get(),
            "active_header": self.active_id,
            "editor": self.editor_key(),
            "preview_engine": getattr(self, "engine_pref", "auto"),
            "preview_engine_user": bool(getattr(self, "engine_user", False)),
            "inline_h2": True,
            "theme": self.theme_key,
            "motion": getattr(self, "motion_pref", "auto"),
            "manual_show": bool(self.manual_show.get()),
            "headers": self.headers,
            "banji": {"on": self.tail_on.get(), "cc": self.tail_cc.get(),
                      "org": self.tail_org.get(), "date": self.tail_date.get(),
                      "pin": self.tail_pin.get()},
            "parts": {"gutter_on": self.gutter_on.get(),
                      "gutter_dist": self.gutter_dist.get(),
                      "gutter_w": self.gutter_w.get(),
                      "bracket_on": self.bracket_on.get()},
            "recent": self.recent[:RECENT_MAX],
            "overrides": self._ov_to_save(),
            "geom": self._geom_to_save(),
        }
        try:
            os.makedirs(_settings_dir(), exist_ok=True)
            with open(_settings_file(), "w", encoding="utf-8") as f:
                json.dump(s, f, ensure_ascii=False, indent=2)
        except Exception:
            pass


# 枚举型规则：内部值 → 界面中文。规则表里显示中文，点开给固定几项选，
# 不再是「让用户手打 odd_even」——填错的字面量会静默落到兜底值。
CHOICE_LABELS = {
    "odd_even": "奇偶页外侧", "center": "居中", "right": "靠右",
    "fixed": "固定值", "multiple": "倍数",
}
CHOICES_BY_PATH = {"page_pos": POS_CHOICES}


class RulesDialog(tk.Toplevel):
    """排版规则：只给业务口径的三列表（项目 / 当前值 / 国标值），改数值走单项弹窗。

    这一屏原来是把 rules.json 整篇摊出来给用户看——工程师自用工具的漏出。
    现在主表只读，危险动作（直接改 JSON）收成底部文字按钮并二次确认。
    """

    # 四列固定像素宽：项目 / 当前值 / 国标值 / 结论
    COL_W = (140, 150, 120, 60)
    COLS = ("项目", "当前值", "国标值", "结论")

    # 分组 / 名称 / 取值路径 / 单位 / 下限 / 上限 / 类型
    # 类型 font / choice 走下拉选择，不再让用户输入字体名或枚举字面量。
    GROUPS = [
        ("纸张与版心", [
            ("纸宽", "paper_w_mm", "mm", 100, 500, "num"),
            ("纸高", "paper_h_mm", "mm", 100, 500, "num"),
            ("上边距", "margins_mm.top", "mm", 5, 100, "num"),
            ("下边距", "margins_mm.bottom", "mm", 5, 100, "num"),
            ("左边距", "margins_mm.left", "mm", 5, 100, "num"),
            ("右边距", "margins_mm.right", "mm", 5, 100, "num"),
            ("版头上边距", "header_mm", "mm", 0, 60, "num"),
            ("版心下边距", "footer_mm", "mm", 0, 60, "num"),
        ]),
        ("字体与字号", [
            ("正文字体", "font_body.0", "", None, None, "font"),
            ("正文字号", "size_body", "磅", 5, 72, "num"),
            ("标题字体", "font_title.0", "", None, None, "font"),
            ("标题字号", "size_title", "磅", 5, 72, "num"),
            ("一级标题字体", "font_h1.0", "", None, None, "font"),
            ("表格字号", "size_table", "磅", 5, 72, "num"),
            ("页码字号", "size_pagenum", "磅", 5, 72, "num"),
        ]),
        ("行距与缩进", [
            ("行距", "line_value", "", 10, 60, "num"),
            ("首行缩进", "indent_chars", "字", 0, 8, "num"),
            ("每页行数", "grid_lines", "行", 10, 40, "num"),
            ("署名右空", "sign_right_chars", "字", 0, 10, "num"),
            ("日期右空", "date_right_chars", "字", 0, 10, "num"),
        ]),
        ("页码", [
            ("添加页码", "page_numbers", "", None, None, "bool"),
            ("页码位置", "page_pos", "", None, None, "choice"),
        ]),
        ("版记", [
            ("启用版记", "版记.启用", "", None, None, "bool"),
            ("版记贴版心", "版记.贴版心", "", None, None, "bool"),
        ]),
    ]

    def __init__(self, app):
        tk.Toplevel.__init__(self, app.root)
        self.app = app
        self._is_rules = True
        app._sheet_init(self, "排版规则", 820, 620, resizable=True, remember="rules")
        self.search_var = tk.StringVar()
        self._rows = []
        self._build()
        self._refresh()
        app._sheet_done(self)

    # ---------------------------------------------------------------- 取值
    @staticmethod
    def _get(data, path):
        cur = data
        for part in path.split("."):
            if part.isdigit():
                cur = cur[int(part)]
            else:
                cur = cur[part]
        return cur

    @staticmethod
    def _set(data, path, val):
        parts = path.split(".")
        cur = data
        for part in parts[:-1]:
            cur = cur[int(part)] if part.isdigit() else cur[part]
        last = parts[-1]
        if last.isdigit():
            cur[int(last)] = val
        else:
            cur[last] = val

    @staticmethod
    def _fmt(v, kind):
        if kind == "bool":
            return "开" if v else "关"
        if kind == "choice":
            return CHOICE_LABELS.get(str(v), str(v))
        if isinstance(v, float):
            return ("%g" % v)
        if isinstance(v, list):
            return str(v[0]) if v else ""
        return str(v)

    def _cw(self, i):
        return self.app.px(self.COL_W[i])

    def _fit(self, text, font, width):
        """按像素截断：f_ui_* 是 (family, size) 元组，不能直接 measure"""
        try:
            f = font if hasattr(font, "measure") else tkfont.Font(font=font)
        except Exception:
            return text
        return elide(text, f, max(20, width))

    def _build(self):
        p = self.app.px
        head = tk.Frame(self, bg=PAPER)
        head.pack(fill="x", padx=p(22), pady=(p(16), 0))
        # 标题栏已经写了「排版规则」，窗内不再写一遍；这里只放"我在看什么"
        self.state_lbl = tk.Label(head, text="", font=self.app.f_ui_s, fg=MUTED, bg=PAPER,
                                  anchor="w", justify="left")
        self.state_lbl.pack(side="left")

        sbar = tk.Frame(head, bg=PAPER)
        sbar.pack(side="right", padx=(p(16), 0))
        tk.Label(sbar, text="搜项目", font=self.app.f_ui_xs, fg=FAINT, bg=PAPER).pack(
            side="left", padx=(0, p(6)))
        self.search_entry = self.app._entry(sbar, self.search_var, 8)
        self.search_entry.pack(side="left")
        try:
            self.search_var.trace_add("write", lambda *a: self._refresh())
        except Exception:
            pass

        # 表头
        headrow = tk.Frame(self, bg=PAPER)
        headrow.pack(fill="x", padx=p(22), pady=(p(10), p(2)))
        # 列宽与 _row 共用一组数字，表头和数值才对得上
        tk.Frame(headrow, bg=PAPER, width=p(20)).pack(side="left")
        for i, text in enumerate(self.COLS):
            box = tk.Frame(headrow, bg=PAPER, width=self._cw(i), height=p(18))
            box.pack(side="left")
            box.pack_propagate(False)
            tk.Label(box, text=text, font=self.app.f_ui_xs, fg=FAINT, bg=PAPER,
                     anchor="w" if i in (0, 3) else "e").pack(
                fill="both", expand=True, padx=(p(6), 0) if i else 0)
        tk.Frame(headrow, bg=HAIR, height=1).pack(side="left", fill="x", expand=True,
                                                  pady=(p(8), 0))
        tk.Frame(self, bg=HAIR, height=1).pack(fill="x", padx=p(22))

        shell = tk.Frame(self, bg=PANEL)
        shell.pack(fill="both", expand=True, padx=p(22), pady=(p(2), 0))
        self.scroll = Scroll(shell, PANEL)
        self.scroll.pack(fill="both", expand=True)
        self.table = self.scroll.inner

        # 六个按钮压成三条出口：订正走行内「改」，其余收进「更多」
        self._more_menu = self.app._menu(self)
        self._more_menu.add_command(label="导入规则…", command=self._import)
        self._more_menu.add_command(label="导出规则…", command=self._export)
        self._more_menu.add_command(label="重新载入", command=self._reload)
        self._more_menu.add_separator()
        self._more_menu.add_command(label="打开配置文件…", command=self._open_file)
        self.app._sheet_foot(self, shell, ok_text="完成", on_ok=self.destroy,
                             cancel_text=None,
                             danger_text="恢复出厂", danger_cmd=self._reset,
                             actions=[("更多 ▾", None)])
        # 页脚里那颗「更多」就是菜单锚点（不再单独建一颗游离按钮）
        try:
            anchor = self._action_btns[0]
            anchor._gw["cmd"] = lambda: self._popup(self._more_menu, anchor)
        except Exception:
            pass

    def _popup(self, menu, anchor):
        try:
            menu.tk_popup(anchor.winfo_rootx(),
                          anchor.winfo_rooty() + anchor.winfo_height() + 2)
        finally:
            menu.grab_release()

    def _btn(self, parent, text, cmd, primary=False):
        if primary:
            return self.app._solid_button(parent, text, cmd)
        return self.app._ghost_button(parent, text, cmd, surface=PAPER)

    def _text_btn(self, parent, text, cmd):
        b = self.app._button(parent, text, cmd, level="text", size="s", surface=PAPER)
        return b

    def _refresh(self):
        st = R.state()
        if st.get("error"):
            msg, col = "规则文件有问题，已按出厂规则运行", SEAL
        elif st.get("custom"):
            try:
                stamp = datetime.datetime.fromtimestamp(st.get("mtime") or 0).strftime("%Y-%m-%d")
            except Exception:
                stamp = ""
            n = len(st.get("warnings") or [])
            msg = "当前使用自定义规则" + ("（%s 改）" % stamp if stamp else "") + \
                  ("，有 %d 条被跳过" % n if n else "")
            col = OK_GREEN
        else:
            msg = "当前使用国标出厂规则"
            col = MUTED
        self.state_lbl.configure(text=msg, fg=col)
        Tooltip(self.state_lbl, R.RULES_FILE, self.app)

        data = R.effective()
        base = R.defaults()
        pre = "标准.%s." % getattr(self.app, "preset_key", "gb9704")
        key = (self.search_var.get() or "").strip()
        for ch in self.table.winfo_children():
            ch.destroy()
        for group, fields in self.GROUPS:
            shown = [f for f in fields if not key or key in group or key in f[0]]
            if not shown:
                continue
            g = tk.Frame(self.table, bg=PANEL)
            g.pack(fill="x", padx=self.app.sp("s3"), pady=(self.app.sp("s3"), self.app.sp("s1")))
            tk.Label(g, text=group, font=self.app.f_ui_xs, fg=FAINT, bg=PANEL).pack(side="left")
            tk.Frame(g, bg=HAIR, height=1).pack(side="left", fill="x", expand=True,
                                                padx=(self.app.sp("s2"), 0))
            for f in shown:
                self._row(f, data, base, pre)

    def _row(self, spec, data, base, pre=""):
        """一行 = 一个可改项。整行双击即改，悬停才浮出「改」——不再一行一颗按钮。

        原来 22 行排 22 颗「改」，一列红字，是这一屏最刺眼的地方；
        交互不该做成按钮。差异行常驻一个 3px 圆点，其余行只在悬停时给提示。
        """
        p = self.app.px
        label, path, unit, lo, hi, kind = spec
        path = pre + path
        try:
            cur = self._get(data, path)
            std = self._get(base, path)
        except Exception:
            return
        same = (self._fmt(cur, kind) == self._fmt(std, kind))
        row = tk.Frame(self.table, bg=PANEL, cursor="hand2", takefocus=1)
        row.pack(fill="x", padx=p(12), pady=p(1))

        kids = []
        lead = tk.Frame(row, bg=PANEL, width=p(20))
        lead.pack(side="left", fill="y")
        lead.pack_propagate(False)
        dot = tk.Label(lead, text="●" if not same else " ", font=self.app.f_ui_xs,
                       fg=SEAL if not same else PANEL, bg=PANEL, anchor="w")
        dot.pack(side="left")
        kids += [lead, dot]
        # 列宽用像素，不用字符数：中文和「210 mm」不是等宽的，字符宽度排不齐
        for i, (txt, fg, fnt, anch) in enumerate((
                (label, INK, self.app.f_ui_s, "w"),
                (self._fmt(cur, kind) + (unit or ""),
                 INK if same else SEAL, self.app.f_ui_s, "e"),
                (self._fmt(std, kind), FAINT, self.app.f_ui_s, "e"),
                ("一致" if same else "差%s" % self._delta(cur, std, kind, unit),
                 FAINT if same else WARN, self.app.f_ui_xs, "w"))):
            box = tk.Frame(row, bg=PANEL, width=self._cw(i))
            box.pack(side="left", fill="y")
            box.pack_propagate(False)
            lb = tk.Label(box, text=self._fit(txt, fnt, self._cw(i) - p(10)),
                          font=fnt, fg=fg, bg=PANEL, anchor=anch)
            lb.pack(fill="both", expand=True, padx=(p(6), 0) if i else 0)
            if lb.cget("text") != txt:
                Tooltip(lb, txt, self)
            kids.append(lb)
        hint = tk.Label(row, text="", font=self.app.f_ui_xs, fg=SEAL, bg=PANEL,
                        anchor="e")
        hint.pack(side="right", padx=(0, p(6)))

        def go(_e=None):
            # 这里必须给带「标准.<preset>.」前缀的路径：GROUPS 里的 path 是相对
            # 「标准.<preset>」写的，直接丢给 _edit 会在 _get 处取不到值后静默
            # return——表现就是「点行没反应、规则改不了」。
            self._edit(spec[0], path, spec[2], spec[3], spec[4], spec[5])

        def enter(_e=None):
            for w in kids + [row]:
                try:
                    w.configure(bg=DOCK)
                except Exception:
                    pass
            hint.configure(bg=DOCK, text="改")

        def leave(_e=None):
            for w in kids + [row]:
                try:
                    w.configure(bg=PANEL)
                except Exception:
                    pass
            hint.configure(bg=PANEL, text="")

        # 单击就改：原来只绑了双击与中键，配 hand2 光标等于「点了没反应」。
        # 双击还会连开两次，这里用 300ms 去抖吃掉第二次。
        def go_once(_e=None):
            import time as _t
            now = _t.monotonic()
            if now - getattr(self, "_row_go_at", 0) < 0.3:
                return "break"
            self._row_go_at = now
            go()
            return "break"

        for w in kids + [row, hint]:
            w.bind("<Button-1>", go_once)
            w.bind("<Double-Button-1>", go_once)
            w.bind("<Button-2>", go_once)
            w.bind("<Enter>", enter)
            w.bind("<Leave>", leave)
        hint.bind("<Button-1>", go)
        row.bind("<Return>", go)
        row.bind("<FocusIn>", enter)
        row.bind("<FocusOut>", leave)
        self._rows.append(row)

    @staticmethod
    def _delta(cur, std, kind, unit):
        try:
            d = float(cur) - float(std)
        except Exception:
            return "—"
        if abs(d) < 1e-9:
            return "—"
        return ("%+g" % d) + (unit or "")

    # ---------------------------------------------------------------- 单项编辑
    def _edit(self, label, path, unit, lo, hi, kind):
        """三级小窗：400 定宽、居中于父窗、单位并进输入框、一颗主按钮 + 一条文字。

        旧版是 360 宽、单位飘在框外、保存/恢复国标/取消三颗平铺、
        标题写「改 正文首行缩进」——像 2005 年的工具。取消交给 Esc 与 ×。
        """
        p = self.app.px
        data, base = R.effective(), R.defaults()
        try:
            cur, std = self._get(data, path), self._get(base, path)
        except Exception:
            return
        dlg = self.app._sheet("改 · " + label, w=400)
        box = tk.Frame(dlg, bg=PAPER)
        box.pack(fill="both", expand=True, padx=p(22), pady=(p(24), 0))
        var = tk.StringVar(value=self._fmt(cur, kind))
        target = None
        if kind == "bool":
            # 原生 Checkbutton 的 cget("variable") 拿到的是变量名字符串，
            # bool(变量名) 恒为真——「添加页码/启用版记」关不掉。换成自绘复选，
            # 直接持有 BooleanVar，既修错又和设置窗一套外观（深色不发灰）。
            bvar = tk.BooleanVar(value=bool(cur))
            self.app._check(box, "启用", bvar, surface=PAPER).pack(anchor="w")
            getter = lambda: bool(bvar.get())
        elif kind == "font":
            # 字体给下拉：只列本机装了的中文字体，杜绝手打错名落到兜底字体。
            # 当前值即使本机没有也保留在列表首位，免得打开就变了值。
            fonts = list(E.cjk_font_list())
            shown = self._fmt(cur, kind)
            if shown and shown not in fonts:
                fonts.insert(0, shown)
            cb = self.app._combo(box, fonts, 14)
            cb.set(shown)
            cb.pack(anchor="w")
            target = cb
            getter = lambda: cb.get()
        elif kind == "choice":
            # 枚举给中文下拉，保存时反查回内部值（odd_even / center / right）
            pairs = CHOICES_BY_PATH.get(path.split(".")[-1]) or []
            labels = [lbl for lbl, _ in pairs]
            rev = {lbl: val for lbl, val in pairs}
            shown = self._fmt(cur, kind)
            cb = self.app._combo(box, labels or [shown], 12)
            cb.set(shown if shown in labels else (labels[0] if labels else shown))
            cb.pack(anchor="w")
            target = cb
            getter = lambda: rev.get(cb.get(), cb.get())
        else:
            field = self.app._numfield(box, var, 6, unit) if unit else None
            if field is None:
                e = self.app._entry(box, var, 14)
                e.pack(fill="x", ipady=p(4))
                target = e
            else:
                # 只有一个数字的框不该占满整行：像软件，不像表单
                field.pack(anchor="w")
                target = field.entry
            getter = lambda: var.get()
        hint = "国标 " + self._fmt(std, kind) + ((" " + unit) if unit else "")
        if kind == "num" and lo is not None:
            hint += " · 可填 %g–%g" % (lo, hi)
        tk.Label(box, text=hint, font=self.app.f_ui_xs, fg=FAINT, bg=PAPER,
                 anchor="w").pack(fill="x", pady=(p(6), 0))

        def save():
            raw = getter()
            if kind == "num":
                try:
                    v = float(str(raw).replace("mm", "").replace("磅", "").strip())
                except Exception:
                    self.app._notify("请填数字", "warn")
                    return
                if lo is not None and not (lo <= v <= hi):
                    self.app._notify("超出范围 %g–%g" % (lo, hi), "warn")
                    return
            elif kind == "bool":
                v = bool(raw)
            else:
                v = str(raw).strip()
            self._save_row(path, v)
            dlg.destroy()

        def to_std():
            self._save_row(path, std)
            dlg.destroy()

        self.app._sheet_foot(dlg, None, ok_text="保存", on_ok=save, cancel_text=None,
                             extra_text="恢复国标", extra_cmd=to_std)
        self.app._sheet_done(dlg, focus=target)
        if target is not None:
            try:
                target.focus_set()
                target.selection_range(0, "end")
                target.icursor("end")
            except Exception:
                pass

    def _save_row(self, path, value):
        data = R.effective()
        try:
            self._set(data, path, value)
        except Exception as ex:
            self.app._notify("这个值改不了：%s" % ex, "err")
            return
        try:
            # 改前备份：出问题能退回上一份
            if os.path.exists(R.RULES_FILE):
                bak = R.RULES_FILE + ".bak." + datetime.date.today().strftime("%Y%m%d")
                shutil.copy2(R.RULES_FILE, bak)
            with open(R.RULES_FILE, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except Exception as ex:
            self.app._notify("写不了规则文件：%s" % ex, "err")
            return
        ok, msg = R.load()
        self._after_change(msg if ok else "规则没载入：%s" % msg)

    # ---------------------------------------------------------------- 文件级动作
    def _open_file(self):
        self.app._confirm(
            "直接改配置文件",
            "改错会让排版出错。改之前会自动备份一份 rules.json.bak。",
            ok_text="继续",
            on_ok=self._edit_config_file)

    def _edit_config_file(self):
        try:
            R.ensure_file()
        except Exception:
            pass
        path = R.RULES_FILE
        if not os.path.exists(path):
            try:
                R.export(path)
            except Exception as ex:
                self.app._notify("写不了规则文件：%s" % ex, "err")
                return
        try:
            import subprocess
            subprocess.Popen(["notepad.exe", path])
        except Exception:
            try:
                os.startfile(path)
            except Exception as ex:
                self.app._notify("打不开规则文件：%s" % ex, "err")
        self._refresh()

    def _import(self):
        p = filedialog.askopenfilename(parent=self, title="选择规则文件",
                                       filetypes=[("规则文件", "*.json"), ("所有文件", "*.*")])
        if not p:
            return
        ok, msg = R.load(p)
        if not ok:
            errs = R.state().get("error") or msg
            self.app._notify("这份规则不能用，已按出厂规则运行（详情见日志）", "warn", detail=errs)
            self._refresh()
            return
        try:
            R.export(R.RULES_FILE)
        except Exception:
            pass
        self._after_change("已导入规则：%s" % os.path.basename(p))

    def _export(self):
        default = "排版规则_%s.json" % datetime.date.today().strftime("%Y%m%d")
        p = filedialog.asksaveasfilename(parent=self, title="导出当前规则",
                                          defaultextension=".json", initialfile=default,
                                          filetypes=[("规则文件", "*.json")])
        if not p:
            return
        try:
            R.export(p)
        except Exception as ex:
            self.app._notify("导出失败：%s" % ex, "err")
            return
        self.app._log("规则已导出：%s" % p, "ok")

    def _reload(self):
        ok, msg = R.load()
        if not ok:
            self.app._notify("规则没载入，已按出厂规则运行（详情见日志）", "warn", detail=msg)
        self._after_change(msg)

    def _reset(self):
        def go():
            ok, msg = R.reset()
            self._after_change(msg if ok else "恢复失败：%s" % msg)
        self.app._confirm(
            "恢复出厂",
            "自定义数值会全部丢掉，回到国标默认。",
            ok_text="恢复", danger=True, on_ok=go,
            note="规则文件会重建；已改过的数值不可撤销。")

    def _after_change(self, msg):
        try:
            self.app.apply_preset(self.app.preset_key, quiet=True)
        except Exception:
            pass
        self._refresh()
        self.app._log("规则：" + msg, "dim")


class HeaderDialog(tk.Toplevel):
    """红头编辑：左侧按真实比例预览，右侧录机关标志、文号、签发人等"""

    def __init__(self, app, data, is_new=False):
        tk.Toplevel.__init__(self, app.root)
        self.app, self.is_new = app, is_new
        self.data = dict(new_header(), **data)
        app._sheet_init(self, "新建红头" if is_new else "编辑红头", 760)
        self._vars = {}
        self._build()
        self._fill()
        app._sheet_done(self)

    def _build(self):
        px = self.app.px
        sp = self.app.sp
        # 标题栏已经写了「新建红头 / 编辑红头」，这里只留一句用途
        tk.Label(self, text="机关标志、文号、签发人录一次，以后点一下就能套用。",
                 font=self.app.f_ui_xs, fg=FAINT, bg=PAPER, anchor="w").pack(
            fill="x", padx=sp("s5"), pady=(sp("s4"), sp("s3")))

        body = tk.Frame(self, bg=PAPER)
        body.pack(fill="both", expand=True, padx=sp("s5"), pady=(0, 0))

        left = tk.Frame(body, bg=PAPER)
        left.pack(side="left", fill="y")
        card = tk.Frame(left, bg=LINE)
        card.pack()
        self.preview = tk.Canvas(card, width=px(280), height=px(180), bg=PANEL,
                                 highlightthickness=0, bd=0)
        self.preview.pack(padx=1, pady=1)
        tk.Label(left, text="预览按版心比例示意，实际以 Word 输出为准", font=self.app.f_ui_xs,
                 fg=FAINT, bg=PAPER, wraplength=px(298), justify="left").pack(
            anchor="w", pady=(px(6), 0))

        right = tk.Frame(body, bg=PAPER)
        right.pack(side="left", fill="both", expand=True, padx=(sp("s4"), 0))

        def field(label, key, width=18, row=None):
            r = row if row is not None else tk.Frame(right, bg=PAPER)
            if row is None:
                r.pack(fill="x", pady=(0, px(8)))
            tk.Label(r, text=label, font=self.app.f_ui_xs, fg=MUTED, bg=PAPER,
                     width=9, anchor="w").pack(side="left")
            var = tk.StringVar()
            self._vars[key] = var
            e = tk.Entry(r, textvariable=var, width=width, font=self.app.f_ui_s, fg=INK,
                         bg=FIELD, bd=0, highlightthickness=1, highlightbackground=LINE,
                         highlightcolor=SEAL, insertbackground=INK)
            e.pack(side="left", fill="x", expand=True, ipady=px(3))
            var.trace_add("write", lambda *a: self._redraw())
            return r

        field("名称", "name")
        field("机关标志", "org")
        field("文号代字", "zh")

        r = tk.Frame(right, bg=PAPER)
        r.pack(fill="x", pady=(0, px(8)))
        tk.Label(r, text="年份/序号", font=self.app.f_ui_xs, fg=MUTED, bg=PAPER,
                 width=9, anchor="w").pack(side="left")
        for key, wd in (("year", 6), ("num", 5)):
            var = tk.StringVar()
            self._vars[key] = var
            e = tk.Entry(r, textvariable=var, width=wd, font=self.app.f_ui_s, fg=INK, bg=FIELD,
                         bd=0, highlightthickness=1, highlightbackground=LINE,
                         highlightcolor=SEAL, insertbackground=INK, justify="center")
            e.pack(side="left", ipady=px(3))
            var.trace_add("write", lambda *a: self._redraw())
            if key == "year":
                tk.Label(r, text="年", font=self.app.f_ui_xs, fg=FAINT, bg=PAPER).pack(
                    side="left", padx=(px(3), sp("s3")))
        tk.Label(r, text="号", font=self.app.f_ui_xs, fg=FAINT, bg=PAPER).pack(side="left",
                                                                            padx=(px(3), 0))

        field("签发人", "qfr")
        row = tk.Frame(right, bg=PAPER)
        row.pack(fill="x", pady=(0, px(8)))
        tk.Label(row, text="字号", font=self.app.f_ui_xs, fg=MUTED, bg=PAPER, width=9,
                 anchor="w").pack(side="left")
        self.size_box = UI.GwCombo(row, [n for n, _ in ORG_SIZE_CHOICES], width_chars=12,
                                   pal=self.app._pal(), px=px, font=self.app.f_ui_s)
        self.size_box.pack(side="left")
        self.size_box.bind("<<ComboboxSelected>>", lambda e: self._redraw())
        tk.Label(row, text="字体", font=self.app.f_ui_xs, fg=MUTED, bg=PAPER).pack(
            side="left", padx=(sp("s3"), px(5)))
        self.font_box = UI.GwCombo(row, ["自动（小标宋）"] + E.cjk_font_list(), width_chars=11,
                                   pal=self.app._pal(), px=px, font=self.app.f_ui_s)
        self.font_box.pack(side="left")
        self.font_box.bind("<<ComboboxSelected>>", lambda e: self._redraw())

        field("份号", "fenhao")
        field("密级", "miji")
        field("紧急程度", "jinji")

        row = tk.Frame(right, bg=PAPER)
        row.pack(fill="x", pady=(px(2), 0))
        self.star_var = tk.BooleanVar(value=False)
        # 自绘复选：原生 Checkbutton 的方块在深色主题下发灰、选中底色取 PAPER
        # 也不对（深色应是 surface），与设置窗那批复选不是一套外观。
        star = self.app._check(row, "分隔线中间加五角星（上行文）", self.star_var, surface=PAPER)
        star.pack(side="left")
        self.star_var.trace_add("write", lambda *a: self._redraw())
        tk.Label(row, text="上留白", font=self.app.f_ui_xs, fg=MUTED, bg=PAPER).pack(
            side="left", padx=(sp("s3"), px(5)))
        self._vars["pad_top_mm"] = tk.StringVar()
        tk.Entry(row, textvariable=self._vars["pad_top_mm"], width=4, font=self.app.f_ui_s,
                 fg=INK, bg=PANEL, bd=0, highlightthickness=1, highlightbackground=LINE,
                 highlightcolor=SEAL, insertbackground=INK, justify="center").pack(side="left",
                                                                                  ipady=px(2))
        tk.Label(row, text="mm", font=self.app.f_ui_xs, fg=FAINT, bg=PAPER).pack(
            side="left", padx=(px(4), 0))
        self._vars["pad_top_mm"].trace_add("write", lambda *a: self._redraw())

        tk.Label(right, text="签发人填了按上行文排：文号居左空一字、签发人居右；"
                             "上留白下行文一般 35，上行文一般 80。",
                 font=self.app.f_ui_xs, fg=FAINT, bg=PAPER, anchor="w", justify="left",
                 wraplength=self.app.px(330)).pack(fill="x", pady=(px(8), 0))

        self.app._sheet_foot(self, body, ok_text="保存", on_ok=self._save,
                             cancel_text="取消",
                             danger_text=None if self.is_new else "删除这个红头",
                             danger_cmd=self._delete)

    def _fill(self):
        d = self.data
        for k, var in self._vars.items():
            if k == "pad_top_mm":
                var.set("%g" % float(d.get("pad_top_mm", 35) or 0))
            else:
                var.set(str(d.get(k, "") or ""))
        size = float(d.get("org_size") or 0)
        label = dict((v, n) for n, v in ORG_SIZE_CHOICES).get(int(size), "自动适配宽度")
        self.size_box.set(label)
        self.font_box.set((d.get("font") or "").strip() or "自动（小标宋）")
        self.star_var.set(bool(d.get("star")))
        self._redraw()

    def _current(self):
        d = dict(self.data)
        for k, var in self._vars.items():
            d[k] = var.get().strip()
        d["org_size"] = dict(ORG_SIZE_CHOICES).get(self.size_box.get(), 0)
        f = self.font_box.get()
        d["font"] = "" if f.startswith("自动") else f
        d["star"] = bool(self.star_var.get())
        try:
            d["pad_top_mm"] = float(d.get("pad_top_mm") or 35)
        except ValueError:
            d["pad_top_mm"] = 35
        return d

    def _redraw(self):
        w = self.preview.winfo_width()
        hgt = self.preview.winfo_height()
        if w < 10:
            w, hgt = self.app.px(300), self.app.px(180)
        draw_header(self.preview, w, hgt, self._current(), s=max(1.0, hgt / 160.0))

    def _save(self):
        d = self._current()
        if not d["name"]:
            d["name"] = "未命名红头"
        if not (d.get("org") or "").strip():
            self.bell()
            return
        self.app.save_header(d, self.is_new)
        self.destroy()

    def _delete(self):
        self.app.delete_header(self.data["id"])
        self.destroy()


class FontDialog(tk.Toplevel):
    """字体检查与安装：缺什么、缺了会替成什么、装完立刻复查"""

    def __init__(self, app):
        tk.Toplevel.__init__(self, app.root)
        self.app = app
        app._sheet_init(self, "字体", 700)
        self._build()
        self._refresh()
        app._sheet_done(self)

    def _build(self):
        px = self.app.px
        sp = self.app.sp
        self.table = tk.Frame(self, bg=PANEL, highlightthickness=1, highlightbackground=LINE)
        self.table.pack(fill="x", padx=sp("s5"))

        self.banner = tk.Label(self, text="", font=self.app.f_ui_s, fg=MUTED, bg=PAPER,
                               anchor="w", justify="left", wraplength=px(600))
        self.banner.pack(fill="x", padx=sp("s5"), pady=(sp("s3"), 0))

        # 装字体的进度行：下载在后台线程，这里只报「正在下哪一款 / 从哪个站」
        self.progress = tk.Label(self, text="", font=self.app.f_ui_xs, fg=MUTED, bg=PAPER,
                                 anchor="w", justify="left", wraplength=px(600))
        self.progress.pack(fill="x", padx=sp("s5"), pady=(px(2), 0))

        self.log = tk.Text(self, height=2, bg=PANEL, fg=MUTED, font=self.app.f_ui_xs, bd=0,
                           highlightthickness=1, highlightbackground=LINE, wrap="word",
                           padx=px(8), pady=px(6))
        self.log.pack(fill="x", padx=sp("s5"), pady=(px(8), px(2)))
        self.log.configure(state="disabled")
        self.log.pack_forget()          # 没有动作发生时不占位：一条空框比没有更吵

        # 页脚只留三样：选文件（次） / 关闭（文字） / 在线安装（主）。
        # 原来的「更多 ▾」里三项低频命令并进「选字体文件」的同一条路径（多选即整夹）
        # 不再放「关闭」文字按钮：标题栏有 ×、Esc 也关，页脚那颗只会被主按钮挤成半截
        foot = self.app._sheet_foot(self, None, ok_text="在线安装", on_ok=self._online_install,
                                   cancel_text="关闭",
                                   actions=[("选字体文件", self._pick_files)])
        try:
            self.bind("<Escape>", lambda e: self.destroy())
        except Exception:
            pass
        self.online_btn = self._ok_btn
        self.pick_btn = self._action_btns[0]
        self._more = None

    def _show(self, text, color):
        if not self.log.winfo_ismapped():
            self.log.pack(fill="x", padx=self.app.sp("s5"),
                          pady=(self.app.px(8), self.app.px(2)))
        self.log.configure(state="normal")
        self.log.insert("end", text + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")
        if color:
            self.log.tag_configure("c", foreground=color)
            self.log.tag_add("c", "end-2l", "end-1c")

    def _refresh(self):
        px = self.app.px
        sp = self.app.sp
        for w in self.table.winfo_children():
            w.destroy()
        rows = font_report(self.app.preset_key)
        # 表头说人话：用在哪 / 该用哪款 / 本机找到的 / 结果
        heads = ("用在哪", "该用哪款", "本机找到的", "结果")
        # 列宽按「权重」分，不按字符数钉死：钉死的老问题是最后那列「结果」
        # 在 640 宽的窗里永远被右边界切掉半个字。
        for c, wt in enumerate((0, 3, 3, 2)):
            self.table.grid_columnconfigure(c, weight=wt)
        for c, h in enumerate(heads):
            tk.Label(self.table, text=h, font=self.app.f_ui_xs, fg=FAINT, bg=PANEL,
                     anchor="w").grid(row=0, column=c, sticky="ew",
                                      padx=(sp("s3") if c == 0 else 0,
                                            sp("s3") if c == 3 else px(6)),
                                      pady=(px(8), px(6)))
        for i, r in enumerate(rows, start=1):
            tk.Label(self.table, text=r["label"], font=self.app.f_ui_s, fg=MUTED, bg=PANEL,
                     anchor="w").grid(row=i, column=0, sticky="ew",
                                      padx=(sp("s3"), px(6)), pady=px(3))
            tk.Label(self.table, text=r["want"], font=self.app.f_ui_s, fg=INK, bg=PANEL,
                     anchor="w").grid(row=i, column=1, sticky="ew", padx=(0, px(6)))
            tk.Label(self.table, text=r["got"], font=self.app.f_ui_s,
                     fg={"ok": INK, "near": WARN, "miss": SEAL,
                         "unknown": MUTED}.get(r["state"], MUTED), bg=PANEL,
                     anchor="w").grid(row=i, column=2, sticky="ew", padx=(0, px(6)))
            label, color, dot = {"ok": ("已安装", OK_GREEN, "●"),
                                 "near": ("用别的顶着", WARN, "●"),
                                 "miss": ("未安装", SEAL, "●"),
                                 "unknown": ("还没查", MUTED, "○")}.get(
                                     r["state"], ("还没查", MUTED, "○"))
            cell = tk.Frame(self.table, bg=PANEL)
            cell.grid(row=i, column=3, sticky="w", padx=(0, sp("s3")))
            tk.Label(cell, text=dot, font=self.app.f_ui_xs, fg=color, bg=PANEL).pack(side="left")
            tk.Label(cell, text=label, font=self.app.f_ui_s, fg=color, bg=PANEL).pack(
                side="left", padx=(px(3), 0))
        tk.Frame(self.table, bg=PANEL, height=px(8)).grid(row=len(rows) + 1, column=0)
        miss = [r for r in rows if r["state"] == "miss"]
        near = [r for r in rows if r["state"] == "near"]
        gap = [r for r in rows if r["state"] != "ok"]
        # 能在线装哪几款先说清楚：清单里没有的（单位自己换过字体名），点了也装不上
        srcs, _path = font_sources()
        online = [r for r in gap if r["want"] in srcs]
        self._online_targets = [r["want"] for r in online]
        try:
            if online:
                self.app.btn_text(self.online_btn, "在线安装 %d 款" % len(online))
                self.app.btn_enable(self.online_btn, True)
                if not self.online_btn.winfo_ismapped():
                    # 没得装就整颗撤掉，不摆一个按不动的灰按钮占位
                    self.online_btn.pack(side="right", padx=(0, sp("s3")), pady=px(2),
                                         before=self._cancel_btn)
            else:
                self.online_btn.pack_forget()
        except Exception:
            pass
        unknown = [r for r in rows if r["state"] == "unknown"]
        if (not miss and not near):
            # 字体齐全、或者本机根本查不了：都不是问题，不出字
            self.banner.configure(text="", fg=MUTED)
        elif miss:
            # 数字要对得上：「在线安装 N 款」和说明里的总数不能互相打架
            rest = len(gap) - len(online)
            tail = ("；%d 款可在线安装" % len(online)) if online else ""
            if rest > 0:
                tail += "，%d 款得你自己给字体文件" % rest
            self.banner.configure(
                text="缺 %d 款%s。" % (len(gap), tail), fg=SEAL)
        elif near:
            self.banner.configure(
                text="%s 用别的字顶着：字号对，字宽会差一点。"
                     % "、".join(r["want"] for r in near), fg=WARN)
        else:
            self.banner.configure(text="", fg=OK_GREEN)

    def _popup_more(self, anchor):
        try:
            self._more.tk_popup(anchor.winfo_rootx(), anchor.winfo_rooty()
                                + anchor.winfo_height())
        finally:
            self._more.grab_release()

    def _safe_open_dir(self):
        try:
            os.startfile(user_font_dir())
        except Exception:
            self.app._log("字体目录：%s" % user_font_dir(), "dim")

    def _do_install(self, paths):
        if not paths:
            return
        ok, fail = install_font_files(paths)
        for fam, dest in ok:
            self._show("已安装：%s" % fam, OK_GREEN)
        for name, why in fail:
            self._show("安装失败：%s（%s）" % (name, why), SEAL)
        self._refresh()
        self.app._update_font_hint()
        try:
            self.app.font_box.configure(values=E.cjk_font_list())
        except Exception:
            pass

    def _pick_files(self):
        paths = filedialog.askopenfilenames(
            parent=self, title="选择字体文件（可多选）",
            filetypes=[("字体文件", "*.ttf *.otf *.ttc"), ("所有文件", "*.*")])
        self._do_install(list(paths))

    def _pick_folder(self):
        d = filedialog.askdirectory(parent=self, title="选择字体所在文件夹")
        if d:
            self._do_install(scan_font_folder(d))

    # ------------------------------------------------------------ 装字体
    def _online_install(self):
        """按清单逐款下载并安装；下载放后台线程，界面照常能点（进度行跟着走）"""
        targets = list(getattr(self, "_online_targets", []))
        srcs, path = font_sources()
        if not targets:
            return
        if not path:
            self._show("没找到字体源清单（规则\\%s），只能自己给字体文件" % FONT_SOURCE_NAME, SEAL)
            return
        if getattr(self, "_downloading", False):
            return
        self._downloading = True
        self.app.btn_enable(self.online_btn, False)
        self.q = queue.Queue()
        self._show("开始装：%s" % "、".join(targets), MUTED)
        self.progress.configure(text="正在连接…")

        def work():
            done, failed = [], []
            for fam in targets:
                entry = srcs.get(fam)
                if not entry:
                    failed.append((fam, "清单里没有这一款"))
                    self.q.put(("log", "跳过 %s：清单里没有" % fam, SEAL))
                    continue
                self.q.put(("say", "正在下载 %s…" % fam))
                path_, site, errors = download_font(
                    fam, entry, log=lambda m: self.q.put(("log", m, MUTED)))
                if not path_:
                    failed.append((fam, "；".join(errors) or "全部地址失败"))
                    self.q.put(("log", "%s 下载失败：%s" % (fam, "；".join(errors)), SEAL))
                    continue
                ok, fail = install_font_files([path_])
                if ok:
                    done.append(fam)
                    self.q.put(("log", "已安装 %s（来自 %s）" % (fam, site), OK_GREEN))
                else:
                    failed.append((fam, fail[0][1] if fail else "安装失败"))
                    self.q.put(("log", "%s 安装失败：%s" % (fam, fail), SEAL))
            self.q.put(("done", done, failed))
        threading.Thread(target=work, daemon=True).start()
        self.after(120, self._poll_online)

    def _poll_online(self):
        """把线程里的进度搬到界面上；装完刷新表格与顶部黄条"""
        try:
            while True:
                item = self.q.get_nowait()
                kind = item[0]
                if kind == "say":
                    self.progress.configure(text=item[1], fg=MUTED)
                elif kind == "log":
                    self.progress.configure(text=item[1])
                    self._show(item[1], item[2])
                elif kind == "done":
                    done, failed = item[1], item[2]
                    self._downloading = False
                    if done:
                        self.progress.configure(
                            text="装好了 %d 款：%s" % (len(done), "、".join(done)),
                            fg=OK_GREEN)
                    if failed:
                        self.progress.configure(
                            text="%s 没装上，见下面的记录；也可手动指定字体文件" %
                                 "、".join(f for f, _ in failed), fg=SEAL)
                    self._refresh()
                    self.app._update_font_hint()
                    try:
                        self.app.font_box.configure(values=E.cjk_font_list())
                    except Exception:
                        pass
                    return
        except queue.Empty:
            pass
        self.after(150, self._poll_online)


class TemplateDialog(tk.Toplevel):
    """红头模板库：挑一个复制成自己的红头，再改单位名称和代字"""

    def __init__(self, app):
        tk.Toplevel.__init__(self, app.root)
        self.app = app
        app._sheet_init(self, "红头模板库", 760)
        self._sel = 0
        self._build()
        self._pick(0)
        app._sheet_done(self)

    def _build(self):
        px = self.app.px
        sp = self.app.sp
        # 标题栏写「红头模板库」，窗内只说怎么用
        tk.Label(self, text="选一个最接近的版头，套用后只改单位名和代字。",
                 font=self.app.f_ui_xs, fg=FAINT, bg=PAPER, anchor="w", justify="left",
                 wraplength=px(700)).pack(fill="x", padx=sp("s5"), pady=(sp("s4"), sp("s3")))

        body = tk.Frame(self, bg=PAPER)
        body.pack(fill="both", expand=True, padx=sp("s5"))

        # 左栏靠 elide 控宽：不再定死宽度，否则 pack_propagate 一关，12 行只剩 6 行高
        left = tk.Frame(body, bg=PANEL, highlightthickness=1, highlightbackground=LINE)
        left.pack(side="left", fill="y")
        fxs = tkfont.Font(font=self.app.f_ui_xs)
        self.rows = []
        for i, tpl in enumerate(HEADER_LIB):
            if i:
                tk.Frame(left, bg=HAIR, height=1).pack(fill="x")
            row = tk.Frame(left, bg=PANEL, cursor="hand2")
            row.pack(fill="x")
            # 选中态：左 2px 红条 + 浅底；hover 也给一次反馈（否则 12 行长得一模一样）
            mark = tk.Frame(row, bg=PANEL, width=self.app.px(2))
            mark.pack(side="left", fill="y")
            lbl = tk.Label(row, text=tpl[0], font=self.app.f_ui_s, fg=INK if i == 0 else MUTED,
                           bg=PANEL, anchor="w", width=13)
            lbl.pack(side="left", padx=(self.app.sp("s3"), self.app.px(6)),
                     pady=self.app.px(5))
            sub = tk.Label(row, text=elide(tpl[1], fxs, px(140)), font=self.app.f_ui_xs,
                           fg=FAINT, bg=PANEL, anchor="w")
            sub.pack(side="left")
            if sub.cget("text") != tpl[1]:
                Tooltip(sub, tpl[1], self)
            for w in (row, lbl, sub, mark):
                w.bind("<Button-1>", lambda e, k=i: self._pick(k))
                w.bind("<Enter>", lambda e, k=i: self._hover(k, True))
                w.bind("<Leave>", lambda e, k=i: self._hover(k, False))
            self.rows.append((row, lbl, sub, mark))

        right = tk.Frame(body, bg=PAPER)
        right.pack(side="left", fill="both", expand=True, padx=(sp("s4"), 0))
        card = tk.Frame(right, bg=LINE)
        card.pack(fill="x")
        self.preview = tk.Canvas(card, height=px(150), bg=PANEL, highlightthickness=0, bd=0)
        self.preview.pack(fill="x", padx=1, pady=1)
        self.preview.bind("<Configure>", lambda e: self._draw())
        self.note = tk.Label(right, text="", font=self.app.f_ui_xs, fg=FAINT, bg=PAPER,
                             anchor="w", justify="left", wraplength=px(320))
        self.note.pack(fill="x", pady=(px(8), 0))
        # 预览是替身字：不说清，用户会以为成品就长这样
        self.font_note = tk.Label(right, text="预览用示例字，成稿按你本机的字体排",
                                  font=self.app.f_ui_xs, fg=FAINT, bg=PAPER, anchor="w",
                                  justify="left", wraplength=px(320))
        self.font_note.pack(fill="x", pady=(px(4), 0))

        self.app._sheet_foot(self, body, ok_text="用这个模板", on_ok=self._use,
                             cancel_text="取消")

    def _paint_row(self, i, on, hover=False):
        row, lbl, sub, mark = self.rows[i]
        bg = SEL_BG if on else (DOCK if hover else PANEL)
        for w in (row, lbl, sub):
            w.configure(bg=bg)
        mark.configure(bg=SEAL if on else (LINE if hover else PANEL))
        lbl.configure(fg=INK if on else MUTED, font=self.app.f_ui_b if on else self.app.f_ui_s)
        sub.configure(fg=MUTED if on else FAINT)

    def _hover(self, idx, on):
        if idx == self._sel:
            return
        self._paint_row(idx, False, hover=on)

    def _pick(self, idx):
        self._sel = idx
        for i in range(len(self.rows)):
            self._paint_row(i, i == idx)
        name, org, zh, pad = HEADER_LIB[idx]
        # 占位符按真实写法给：〔年份〕+「序号号」是模板变量没替换的痕迹
        self.note.configure(text="机关标志：%s\n代字：%s〔%d〕1号%s"
                                % (org, zh, datetime.date.today().year,
                                   "\n含签发人、密级、紧急程度" if pad >= 60 else ""))
        self._draw()

    def _draw(self):
        tpl = HEADER_LIB[self._sel]
        h = header_from_template(tpl, 1)
        h["year"] = str(datetime.date.today().year)
        w = self.preview.winfo_width()
        if w < 20:
            w = self.app.px(250)
        draw_header(self.preview, w, self.app.px(150), h, s=max(0.7, w / 320.0))

    def _use(self):
        tpl = HEADER_LIB[self._sel]
        h = header_from_template(tpl, len(self.app.headers) + 1)
        base = tpl[0]
        used = set(x["name"] for x in self.app.headers)
        name = base
        i = 2
        while name in used:
            name = "%s %d" % (base, i)
            i += 1
        h["name"] = name
        self.app.headers.append(h)
        self.app.active_id = h["id"]
        self.app.header_on.set(True)
        self.app._refresh_header_ui()
        self.app.save_settings()
        self.app._log("已从模板新建红头：%s（改单位名和代字即可用）" % name, "ok")
        self.destroy()


class CheckDialog(tk.Toplevel):
    """格式校验清单：一条结论 + 一组胶囊（点哪个筛哪个）+ 能定位到段的卡片"""

    LEVEL_STYLE = {"err": ("SEAL", "不合规"), "warn": ("WARN", "提示"),
                   "ok": ("OK_GREEN", "通过"), "skip": ("FAINT", "未检查")}

    def __init__(self, app, rep, path):
        tk.Toplevel.__init__(self, app.root)
        self.app, self.rep, self.path = app, rep, path
        # 有问题时默认只看问题；没问题就全看
        self.filter = "problem" if (rep.count(C.ERR) or rep.count(C.WARN)) else "all"
        app._sheet_init(self, "格式校验", 760, 700, resizable=True, remember="check")
        self._build()
        self._fill()
        app._sheet_done(self)

    def _build(self):
        app, px = self.app, self.app.px
        sp = app.sp
        rep = self.rep
        head = tk.Frame(self, bg=PAPER)
        head.pack(fill="x", padx=sp("s5"), pady=(sp("s4"), 0))
        # 文件名是次级信息（12px 灰），不许用宋体大字抢走「结论」的层级
        tk.Label(head, text=os.path.basename(self.path), font=app.f_ui_xs, fg=MUTED,
                 bg=PAPER, anchor="w").pack(fill="x")

        line = tk.Frame(head, bg=PAPER)
        line.pack(fill="x", pady=(px(6), 0))
        col = (SEAL if rep.count(C.ERR) else (WARN if rep.count(C.WARN) else OK_GREEN))
        # 一句话结论：有必改项就不说通过，有提示项就不说全部通过
        tk.Label(line, text=rep.verdict, font=app.f_ui_b, fg=col, bg=PAPER).pack(side="left")
        tk.Label(line, text="%s" % (rep.cfg.get("name") or ""), font=app.f_ui_xs,
                 fg=FAINT, bg=PAPER).pack(side="right")

        # 字体：只报一句事实，不再给「仿宋→仿宋」式的同名映射
        try:
            plan = E.font_plan(rep.cfg)
        except Exception:
            plan = []
        gap = [r for r in plan if r["state"] != "ok"]
        if gap:
            tk.Label(head, text="缺 %d 款标准字体，只影响预览" % len(gap),
                     font=app.f_ui_xs, fg=WARN, bg=PAPER, anchor="w").pack(fill="x",
                                                                          pady=(px(5), 0))

        tk.Frame(self, bg=SEAL, height=px(2)).pack(fill="x", padx=sp("s5"), pady=(sp("s3"), 0))

        # 胶囊：一排数字，点哪个筛哪个（原来这里是「全部 20 / 只看问题 5」分段控件）
        bar = tk.Frame(self, bg=PAPER)
        bar.pack(fill="x", padx=sp("s5"), pady=(px(9), px(8)))
        self._chips = {}
        # 只有两个是真的可点筛选；其余四项是读数，做成一行小字，不再摆四颗假按钮
        for key, label, n in (("problem", "只看问题", rep.count(C.ERR) + rep.count(C.WARN)),
                              ("all", "全部", len(rep.items))):
            chip = tk.Label(bar, text="%s %d" % (label, n), font=app.f_ui_xs, fg=MUTED,
                            bg=PANEL, padx=px(9), pady=px(3), cursor="hand2",
                            highlightthickness=1, highlightbackground=LINE)
            chip._fg = MUTED
            chip.pack(side="left", padx=(0, px(6)))
            chip.bind("<Button-1>", lambda e, k=key: self._set_filter(k))
            self._chips[key] = chip

        stat = tk.Frame(bar, bg=PAPER)
        stat.pack(side="right", padx=(0, px(2)))
        for i, (label, n, color) in enumerate((("不合规", rep.count(C.ERR), SEAL),
                                               ("提示", rep.count(C.WARN), WARN),
                                               ("通过", rep.count(C.OK), OK_GREEN),
                                               ("未检", rep.count(C.SKIP), FAINT))):
            if i:
                tk.Label(stat, text="·", font=app.f_ui_xs, fg=LINE, bg=PAPER).pack(
                    side="left", padx=px(4))
            tk.Label(stat, text="%s %d" % (label, n), font=app.f_ui_xs, fg=color,
                     bg=PAPER).pack(side="left")

        shell = tk.Frame(self, bg=LINE)
        shell.pack(fill="both", expand=True, padx=sp("s5"))
        self.scroll = Scroll(shell, PANEL)
        # 底部留 16px 内边距：最后一卡不再被按钮栏切掉
        self.scroll.pack(fill="both", expand=True, padx=1, pady=(1, sp("s4")))

        # 五个出口压成三条：导出留一颗，复制/打开进「更多」，关闭是文字
        self._more = self.app._menu(self)
        self._more.add_command(label="复制报告", command=self._copy)
        self._more.add_command(label="打开这份文件", command=self._open)
        foot = self.app._sheet_foot(self, shell, ok_text="重新校验", on_ok=self._recheck,
                                   cancel_text="关闭",
                                   actions=[("导出报告", self._export)])
        more = self.app._button(foot, "更多 ▾", None, level="secondary", size="s",
                                surface=PAPER)
        more.pack(side="left", pady=px(4))
        more.bind("<Button-1>", lambda e: self._popup_more(more), add="+")
        more.configure(cursor="hand2")
        self._paint_chips()

    def _popup_more(self, anchor):
        try:
            self._more.tk_popup(anchor.winfo_rootx(),
                                anchor.winfo_rooty() + anchor.winfo_height() + 2)
        finally:
            self._more.grab_release()

    def _recheck(self):
        """按当前规则重算一遍，方便改完设置立刻复看"""
        try:
            rep = C.check_docx(self.path, cfg=self.app.collect_cfg(),
                               preset_key=self.app.preset_key,
                               pdf=C.sibling_pdf(self.path))
        except Exception as exc:
            self.app._log("校验失败：%s" % exc, "err")
            return
        self.rep = rep
        self.app._log("重新校验 %s：%s" % (os.path.basename(self.path), rep.verdict),
                      "ok" if not rep.count(C.ERR) else "err")
        for ch in self.winfo_children():
            ch.destroy()
        self._build()
        self._fill()
        self.app._refresh_status()

    def _btn(self, parent, text, cmd, primary=False):
        if primary:
            return self.app._solid_button(parent, text, cmd)
        return self.app._ghost_button(parent, text, cmd, surface=PAPER)

    def _set_filter(self, key):
        self.filter = key
        self._paint_chips()
        self._fill()

    def _paint_chips(self):
        for key, chip in getattr(self, "_chips", {}).items():
            on = (key == self.filter)
            chip.configure(bg=SEAL if on else PANEL,
                           fg=ON_ACCENT if on else chip._fg,
                           highlightbackground=SEAL if on else LINE)

    def _keep(self, it):
        if self.filter == "all":
            return True
        if self.filter == "problem":
            return it["level"] in (C.ERR, C.WARN)
        return it["level"] == self.filter

    def _fill(self):
        app, px = self.app, self.app.px
        sp = app.sp
        for ch in self.scroll.inner.winfo_children():
            ch.destroy()
        rows = [i for i in self.rep.items if self._keep(i)]
        if not rows:
            msg = "这一档没有条目。" if self.filter != "problem" else "没有需要处理的问题。"
            tk.Label(self.scroll.inner, text=msg, font=app.f_ui_s, fg=FAINT,
                     bg=PANEL).pack(pady=sp("s5"))
            return
        group = None
        for it in rows:
            if it["group"] != group:
                group = it["group"]
                g = tk.Frame(self.scroll.inner, bg=PANEL)
                g.pack(fill="x", padx=sp("s4"), pady=(sp("s3"), px(3)))
                tk.Label(g, text=group, font=app.f_ui_xs, fg=FAINT, bg=PANEL).pack(side="left")
                tk.Frame(g, bg=HAIR, height=1).pack(side="left", fill="x", expand=True,
                                                     padx=(px(8), 0))
            self._item(it)

    # ---------------------------------------------------------------- 人话化（只改界面，不动导出）
    @staticmethod
    def _human(it):
        """把文种判据的模型输出翻成人话：标题与说明换说法，置信度和候选进日志与导出。"""
        title, detail, fix = it["title"], it.get("detail") or "", it.get("fix") or ""
        if it["group"] == "文种" and "置信度" in title:
            names = re.findall(r"([^、：()（）]+)\(0?\.\d+\)", detail)
            names = [n.strip() for n in names if n.strip()]
            if len(names) >= 2:
                title = "像是“%s”，也可能是“%s”" % (names[0], names[1])
                detail = ""
                fix = "去改"
        return title, detail, fix

    def _item(self, it):
        app, px = self.app, self.app.px
        sp = app.sp
        color_name, label = self.LEVEL_STYLE.get(it["level"], ("FAINT", "—"))
        color = globals()[color_name]
        title, detail, fix = self._human(it)
        row = tk.Frame(self.scroll.inner, bg=PANEL)
        row.pack(fill="x", padx=sp("s4"), pady=(px(4), 0))
        tk.Frame(row, bg=color, width=px(3)).pack(side="left", fill="y")
        body = tk.Frame(row, bg=PANEL)
        body.pack(side="left", fill="x", expand=True, padx=(px(9), 0), pady=px(5))

        top = tk.Frame(body, bg=PANEL)
        top.pack(fill="x")
        tk.Label(top, text=label, font=app.f_ui_xs, fg=color, bg=PANEL).pack(side="left")
        tk.Label(top, text=title, font=app.f_ui_b, fg=INK, bg=PANEL,
                 anchor="w").pack(side="left", padx=(px(8), 0))
        if it.get("para") is not None:
            tk.Label(top, text="第 %d 段" % (it["para"] + 1), font=app.f_ui_xs, fg=FAINT,
                     bg=PANEL).pack(side="right")
        if detail:
            tk.Label(body, text=detail, font=app.f_ui_s, fg=MUTED, bg=PANEL, anchor="w",
                     justify="left", wraplength=px(590)).pack(fill="x", pady=(px(2), 0))
        if it.get("snippet"):
            tk.Label(body, text="“%s”" % it["snippet"], font=app.f_kai_s, fg=FAINT,
                     bg=PANEL, anchor="w", justify="left",
                     wraplength=px(600)).pack(fill="x", pady=(px(1), 0))
        if fix:
            tk.Label(body, text="→ " + fix, font=app.f_ui_xs, fg=FAINT, bg=PANEL,
                     anchor="w", justify="left", wraplength=px(580)).pack(fill="x",
                                                                         pady=(px(1), 0))

    def _export(self):
        self.app._export_report(self.rep, self.path)
        self.destroy()

    def _copy(self):
        try:
            self.clipboard_clear()
            self.clipboard_append(self.rep.to_markdown())
            self.app._log("校验报告已复制到剪贴板。", "ok")
        except Exception:
            pass

    def _open(self):
        self.app._safe_open(self.path)


def run_cli(argv):
    """无界面模式：--cli 文件.docx [--pdf] [-o 目录] [--preset gb9704] [--header 名称|--no-header]"""
    import tempfile
    log_path = os.path.join(P.logs_dir(), "gongwen_cli.log")
    try:
        logf = open(log_path, "w", encoding="utf-8")
    except Exception:
        logf = None

    def log(msg):
        line = nice_log(str(msg))
        if logf:
            logf.write(line + "\n")
            logf.flush()
        try:
            print(line, flush=True)
        except Exception:
            pass

    preset = "gb9704"
    to_pdf = "--pdf" in argv
    _ok, _msg = R.load()
    if not _ok:
        log("规则文件有问题，已按出厂规则运行：%s" % _msg)
    elif R.state().get("custom"):
        log("已载入自定义规则：%s" % R.RULES_FILE)
    out_dir = ""
    header_name = None
    files = []
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--rules" and i + 1 < len(argv):
            ok, msg = R.load(argv[i + 1])
            log("规则：%s（%s）" % (argv[i + 1], msg))
            i += 2
            continue
        if a == "--preset" and i + 1 < len(argv):
            preset = argv[i + 1]
            i += 2
            continue
        if a == "--header" and i + 1 < len(argv):
            header_name = argv[i + 1]
            i += 2
            continue
        if a == "--no-header":
            header_name = ""
            i += 1
            continue
        if a in ("-o", "--outdir") and i + 1 < len(argv):
            out_dir = argv[i + 1]
            i += 2
            continue
        if not a.startswith("--") and os.path.exists(a):
            files.append(a)
        i += 1
    if preset not in E.PRESETS:
        preset = "gb9704"
    log("文件 %d 个，标准 %s，输出目录 %s" % (len(files), preset, out_dir or "同原目录"))

    cfg = dict(E.PRESETS[preset])
    cfg["header"] = {"enabled": False}
    if header_name is not None:
        try:
            with open(_settings_file(), "r", encoding="utf-8") as f:
                hdrs = json.load(f).get("headers") or []
        except Exception:
            hdrs = []
        if not hdrs:
            hdrs = seed_headers()
        pick = None
        for h in hdrs:
            if h.get("name") == header_name:
                pick = h
                break
        if pick is None and header_name:
            try:
                idx = int(header_name)
                pick = hdrs[idx - 1] if idx >= 1 else None
            except Exception:
                pick = None
        if pick:
            cfg["header"] = dict(pick, enabled=True)
            log("版头：%s（%s）" % (pick.get("name", ""), pick.get("org", "")))
        else:
            log("没有找到名为「%s」的红头，按无版头处理。可用：%s"
                % (header_name, "、".join("%d %s" % (n + 1, h.get("name")) for n, h in enumerate(hdrs))))

    fonts = E.installed_fonts()
    fails = 0
    for f in files:
        target = out_dir or os.path.dirname(os.path.abspath(f))
        try:
            dst, _ = E.process_file(f, target, cfg, fonts, to_pdf, log)
            log("OK " + dst)
        except Exception as exc:
            log("FAIL %s %s" % (f, exc))
            fails += 1
    if not files:
        log("没有可处理的文件")
        fails = 1
        log("结束：成功 0，失败 1")  # R2-03：无文件时成功数不得为负（原 len(files)-fails = -1）
        if logf:
            logf.close()
        return 1
    log("结束：成功 %d，失败 %d" % (len(files) - fails, fails))
    if logf:
        logf.close()
    return 1 if fails else 0


def run_check(argv):
    """无界面校验：--check 文件.docx [--preset gb9704] [-o 报告.md] [--quiet]"""
    preset = "gb9704"
    out_md = None
    files = []
    quiet = "--quiet" in argv
    _ok, _msg = R.load()
    if not _ok:
        print("规则文件有问题，已按出厂规则运行：%s" % _msg)
    elif R.state().get("custom"):
        print("已载入自定义规则：%s" % R.RULES_FILE)
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--rules" and i + 1 < len(argv):
            ok, msg = R.load(argv[i + 1])
            print("规则：%s（%s）" % (argv[i + 1], msg))
            i += 2
            continue
        if a == "--preset" and i + 1 < len(argv):
            preset = argv[i + 1]
            i += 2
            continue
        if a in ("-o", "--out") and i + 1 < len(argv):
            out_md = argv[i + 1]
            i += 2
            continue
        if not a.startswith("--") and os.path.exists(a):
            files.append(a)
        i += 1
    if preset not in E.PRESETS:
        preset = "gb9704"
    if not files:
        print("没有可校验的文件")
        return 1
    fails = 0
    for f in files:
        try:
            rep, md, md_path = C.report_for(
                f, out_md if len(files) == 1 else None, preset_key=preset)
        except Exception as exc:
            print("FAIL %s %s" % (f, exc))
            fails += 1
            continue
        if not quiet:
            print(md)
        else:
            print("%s  %s" % (os.path.basename(f), rep.verdict))
        if md_path:
            print("报告：%s" % md_path)
        if rep.count(C.ERR):
            fails += 1
    print("结束：%d 份，%d 份有问题" % (len(files), fails))
    return 1 if fails else 0


def _install_crash_handler():
    """崩溃自动落盘：用户不用记得点「导出诊断包」，程序自己留一份。

    落盘位置与设置同目录（%APPDATA%\\GongwenStudio），文件名带时间；
    只写 Python 栈与线程栈，不碰文档内容，不联网。
    """
    import atexit
    import faulthandler
    import traceback
    try:
        os.makedirs(_settings_dir(), exist_ok=True)
    except Exception:
        return None
    stamp = time.strftime("%Y%m%d-%H%M%S")
    base = os.path.join(P.crash_dir(), "crash-%s" % stamp)

    def _dump(exc_type, exc, tb):
        try:
            with open(base + ".log", "w", encoding="utf-8") as f:
                f.write("文稿台 v%s  %s\n" % (VERSION, time.strftime("%Y-%m-%d %H:%M:%S")))
                f.write("python %s / %s\n\n" % (sys.version.split()[0], sys.platform))
                f.write("".join(traceback.format_exception(exc_type, exc, tb)))
                f.write("\n---- 线程栈 ----\n")
                faulthandler.dump_traceback(file=f, all_threads=True)
        except Exception:
            pass
        sys.__excepthook__(exc_type, exc, tb)

    sys.excepthook = _dump
    # 段错误/硬崩（Tk 底层 xcb 之类）不经过 excepthook，只能靠 faulthandler
    try:
        fh = open(base + ".fault", "w", encoding="utf-8")
        faulthandler.enable(file=fh, all_threads=True)
        atexit.register(lambda: (fh.flush(), fh.close()))
    except Exception:
        pass
    return base


def main():
    # DPI 感知必须在创建窗口之前设置，否则高分屏下界面文字偏小
    try:
        from ctypes import windll
        windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass

    _install_crash_handler()

    for name in ("stdout", "stderr"):
        if getattr(sys, name) is None:
            try:
                setattr(sys, name, open(os.devnull, "w"))
            except Exception:
                pass

    if "--diag" in sys.argv:
        import ctypes
        from ctypes import wintypes
        info = []
        try:
            h = ctypes.windll.kernel32.GetCurrentProcess()
            val = ctypes.c_int(-1)
            ctypes.windll.shcore.GetProcessDpiAwareness(wintypes.HANDLE(h), ctypes.byref(val))
            info.append("awareness=%d" % val.value)
        except Exception as exc:
            info.append("awareness=? %s" % exc)
        for name, fn in (("GetDpiForSystem", lambda: ctypes.windll.user32.GetDpiForSystem()),
                         ("screen_w", lambda: ctypes.windll.user32.GetSystemMetrics(0)),
                         ("screen_h", lambda: ctypes.windll.user32.GetSystemMetrics(1))):
            try:
                info.append("%s=%d" % (name, int(fn())))
            except Exception as exc:
                info.append("%s=? %s" % (name, exc))
        path = os.path.join(P.temp_dir(), "gongwen_diag.txt")
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(info))
        sys.exit(0)

    if "--ui-geometry" in sys.argv:
        # 界面几何回归：四套主题各扫一遍所有控件的位置尺寸。机器上没装 Python 也能跑，
        # 这是 REQ-21 要的「在打包 exe 上跑得起来」。
        try:
            import gw_geomui as GUI_GEO
        except Exception as exc:
            print("几何模块没带上：%s" % exc)
            sys.exit(2)
        sys.exit(GUI_GEO.run(sys.modules[__name__], sys.argv[1:]))

    if "--cli" in sys.argv:
        sys.exit(run_cli(sys.argv[1:]))

    if "--check" in sys.argv:
        sys.exit(run_check(sys.argv[1:]))

    if "--preview" in sys.argv:
        # 自检用：不弹界面，只验证「导 PDF → 出位图」这条链在成品里是通的
        args = [a for a in sys.argv[1:] if not a.startswith("--")]
        if not args:
            print("用法：公文排版工具 --preview <docx> [页码]")
            sys.exit(2)
        page = 1
        if len(args) > 1 and args[1].isdigit():
            page = int(args[1])
        try:
            img, total = PV.render_page(args[0], page, 520, 640)
            print("OK %dx%d 第 %d / %d 页" % (img.width, img.height, page, total))
            sys.exit(0)
        except PV.PreviewError as exc:
            print("FAIL [%s] %s" % (exc.code, exc.msg))
            sys.exit(1)

    try:
        from tkinterdnd2 import TkinterDnD
        root = TkinterDnD.Tk()
    except Exception:
        root = tk.Tk()

    # 规则文件：首次运行生成一份可改的，之后有就按它跑
    try:
        R.ensure_file()
    except Exception:
        pass
    R.load()

    # 拖放自检：发布版里 tkdnd 的 Tcl 二进制有没有真的打进去，只能从 exe 里问一句
    if "--dnd-check" in sys.argv:
        ok = False
        try:
            cv = tk.Canvas(root)
            cv.drop_target_register("DND_Files")
            ok = True
        except Exception as exc:
            print("DND NO: %s" % exc)
        if ok:
            print("DND OK tkdnd packed")
        # 窗口版 exe 没有控制台，stdout 看不见：同时落一份小票，供自检脚本回读
        try:
            with open(os.path.join(tempfile.gettempdir(), "gw_dnd_check.txt"), "w",
                      encoding="utf-8") as fh:
                fh.write("OK tkdnd packed\n" if ok else "NO %s\n" % "register failed")
        except Exception:
            pass
        root.destroy()
        sys.exit(0 if ok else 1)

    app = App(root)
    args = [a for a in sys.argv[1:] if os.path.exists(a)]
    if args:
        app.add_paths(args)

    def on_close():
        app.stop_polling()
        app.save_settings()
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", on_close)
    root.mainloop()


if __name__ == "__main__":
    main()
























