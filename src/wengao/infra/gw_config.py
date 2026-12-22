# -*- coding: utf-8 -*-
"""出厂规则的唯一来源。

规则数值不在代码里：全部从 `rules/出厂规则.json` 读。这个模块只做三件事——
找到文件、读进来、做最低限度的结构检查，然后把三份东西交给上层：

    FACTORY   出厂快照（深拷贝，任何时候都不会被改）
    STANDARD  当前生效的「标准」（gw_rules.apply 会就地更新它，引擎读它）
    CHECK     当前生效的「校验」判据的副本

路径查找顺序（先找到先用）：
    1. 环境变量 GONGWEN_RULES_DIR 指向的目录
    2. PyInstaller 解包目录（sys._MEIPASS）/rules
    3. 源码目录往上找到的第一个含 rules/ 的祖先目录（开发时）
    4. exe 所在目录/rules（打包后）
    5. 当前工作目录/rules
每个位置都会再试一次老名字 `规则/`，因为 v4.1.8 及更早的客户端 exe 旁边
留着的就是 `规则` 目录，升级后不能因为改名就找不到。
"""

import copy
import json
import os
import sys

FILE_NAME = "出厂规则.json"

# 新名字在前，老名字垫后：同一个父目录两种都试一遍。
DIR_NAMES = ("rules", "规则")


def _roots():
    """可能放着 rules/ 的父目录，按优先级排列。"""
    here = os.path.dirname(os.path.abspath(__file__))
    out = []
    meipass = getattr(sys, "_MEIPASS", "")
    if meipass:
        out.append(meipass)
    # 开发态：从本文件往上走，第一个含 rules/ 的祖先就是仓库根。
    # 不写死「上一级」是因为阶段 2 之后 src/ 会变成 src/wengao/，层级会多一层。
    cur = here
    for _ in range(4):
        if any(os.path.isdir(os.path.join(cur, n)) for n in DIR_NAMES):
            out.append(cur)
            break
        parent = os.path.dirname(cur)
        if parent == cur:
            break
        cur = parent
    if getattr(sys, "frozen", False):
        out.append(os.path.dirname(os.path.abspath(sys.executable)))
    out.append(os.getcwd())
    return out


def _candidates():
    out = []
    # GONGWEN_RULES_DIR 有两种用法：直接指到含出厂规则.json 的目录，或指到它的父目录。
    env = (os.environ.get("GONGWEN_RULES_DIR") or "").strip()
    if env:
        out.append(env)
        for name in DIR_NAMES:
            out.append(os.path.join(env, name))
    for root in _roots():
        for name in DIR_NAMES:
            p = os.path.join(root, name)
            if p not in out:
                out.append(p)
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
        "解决：把「rules」文件夹放在程序（或源码根目录）旁边；"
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
