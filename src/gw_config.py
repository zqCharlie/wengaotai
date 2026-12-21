# -*- coding: utf-8 -*-
"""出厂规则的唯一来源。

规则数值不在代码里：全部从 `规则\\出厂规则.json` 读。这个模块只做三件事——
找到文件、读进来、做最低限度的结构检查，然后把三份东西交给上层：

    FACTORY   出厂快照（深拷贝，任何时候都不会被改）
    STANDARD  当前生效的「标准」（gw_rules.apply 会就地更新它，引擎读它）
    CHECK     当前生效的「校验」判据的副本

路径查找顺序（先找到先用）：
    1. 环境变量 GONGWEN_RULES_DIR 指向的目录
    2. PyInstaller 解包目录（sys._MEIPASS）\\规则
    3. 源码目录的上一级 \\规则（开发时）
    4. exe 所在目录 \\规则（打包后）
    5. 当前工作目录 \\规则
"""

import copy
import json
import os
import sys

FILE_NAME = "出厂规则.json"


def _candidates():
    here = os.path.dirname(os.path.abspath(__file__))
    root = os.path.dirname(here)
    out = []
    env = (os.environ.get("GONGWEN_RULES_DIR") or "").strip()
    if env:
        out.append(env)
    meipass = getattr(sys, "_MEIPASS", "")
    if meipass:
        out.append(os.path.join(meipass, "规则"))
    out.append(os.path.join(root, "规则"))
    if getattr(sys, "frozen", False):
        out.append(os.path.join(os.path.dirname(sys.executable), "规则"))
    out.append(os.path.join(os.getcwd(), "规则"))
    return out


def find_file():
    tried = []
    for d in _candidates():
        p = os.path.join(d, FILE_NAME)
        tried.append(p)
        if os.path.isfile(p):
            return p, tried
    raise RuntimeError(
        "找不到出厂规则文件 %s。\n找过这些位置：\n  %s\n"
        "解决：把「规则」文件夹放在程序（或源码目录的上一级）旁边；"
        "也可以设环境变量 GONGWEN_RULES_DIR 指到它所在的目录。" % (FILE_NAME, "\n  ".join(tried)))


def _load():
    path, _tried = find_file()
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = json.load(f)
    except Exception as ex:
        raise RuntimeError("出厂规则文件读不了：%s\n%s" % (path, ex))
    if not isinstance(raw, dict):
        raise RuntimeError("出厂规则文件最外层应该是一个 JSON 对象：%s" % path)
    std = raw.get("标准")
    if not isinstance(std, dict) or not std:
        raise RuntimeError("出厂规则缺少「标准」：%s" % path)
    for key, conf in std.items():
        if str(key).startswith("_"):
            continue
        if not isinstance(conf, dict):
            raise RuntimeError("出厂规则的「标准.%s」应该是一个对象：%s" % (key, path))
    chk = raw.get("校验")
    if not isinstance(chk, dict):
        raise RuntimeError("出厂规则缺少「校验」：%s" % path)
    ident = raw.get("识别")
    if not isinstance(ident, dict):
        raise RuntimeError("出厂规则缺少「识别」：%s" % path)
    return path, raw


PATH, _RAW = _load()

# 出厂快照：任何调用方都拿不到它的引用，只能拿深拷贝
FACTORY = copy.deepcopy(_RAW)

# 生效中的「标准」：gw_rules.apply() 会就地改它，引擎直接读这个对象
STANDARD = _RAW["标准"]

# 校验判据的初始值（gw_rules 会另存一份可变的 CHECK）
CHECK = copy.deepcopy(_RAW["校验"])

# 识别阈值：判断「这段是标题还是正文」的字数上限，gw_parse 每次现读
IDENT = _RAW["识别"]


def preset(key):
    """按标准名取出厂值（深拷贝，改它不影响任何人）"""
    return copy.deepcopy(STANDARD.get(key) or {})


def field(key, name, default=None):
    """取某条出厂字段，用于代码里不该出现字面量时的兜底"""
    return copy.deepcopy(STANDARD.get(key, {}).get(name, default))
