# -*- coding: utf-8 -*-
"""规则库版本迁移：改口径必须走迁移，不许直接覆盖用户模板。

v2.30 那轮把"署名右空 4/2 两套"改成"盖章 4+半字 / 不盖章 2"，如果直接把新
`出厂规则.json` 盖到用户机器上，用户自己调过的边距、字号全丢，而且老稿重排会
悄悄变样——所以这里做三件事：

1. 文件里必须有 `schema_version`（缺就当地 1）；
2. 版本落后时按 MIGRATIONS 逐级升，只改该改的键，其余原样保留；
3. 改之前先备份 `出厂规则.json.bak.YYYYMMDD`，改完写 `_migrated_from` 溯源。
"""

import json
import os
import shutil
import time

SCHEMA = 3
BAK_FMT = "%Y%m%d"


def rule_hash(cfg):
    """规则指纹：迁移与基线都用它，避免"哪版规则生成的"说不清"""
    import hashlib
    raw = json.dumps(cfg, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha1(raw).hexdigest()[:12]


def _stds(conf):
    """老规则有两种形状：{"标准": {"默认": {...}}} 和扁平的 {...}（v2.30 之前的出厂文件）"""
    box = conf.get("标准")
    if isinstance(box, dict) and box and all(isinstance(v, dict) for v in box.values()):
        return [s for s in box.values()]
    if isinstance(box, dict) and box:
        return [box]                      # 标准 下面直接就是字段
    return [conf]                         # 完全扁平


def _m1_to_2(conf):
    """v1→v2：右空从单值改成"盖章/不盖章"两套口径（v2.30 整改）"""
    for std in _stds(conf):
        if "sign_right_chars" in std and "date_right_chars_seal" not in std:
            std.setdefault("seal_mark", False)
            std.setdefault("date_right_chars_seal", std.get("date_right_chars", 4))
            std.setdefault("sign_right_chars_seal", std.get("sign_right_chars", 4))
        std.setdefault("印章", {"启用": False, "图片": "", "直径_mm": 42,
                                "横向偏移_mm": 0, "纵向偏移_mm": 0})
    return conf


def _m2_to_3(conf):
    """v2→v3：新增文种表引用与判据注册表开关，老模板保持"全开" """
    for std in _stds(conf):
        std.setdefault("kind_detect", True)      # 文种自动识别
        std.setdefault("paginate", True)         # 分页自控（标题不孤悬/此页无正文）
        std.setdefault("judge_disabled", [])     # 关掉的判据 id 列表（空＝全开）
    return conf


def ensure(path, write=False, log=None):
    """打开规则文件时的入口：需要的迁移就迁，write=True 才落盘（先备份）"""
    conf = json.load(open(path, encoding="utf-8"))
    ver = int(conf.get("schema_version") or 1)
    if ver >= SCHEMA:
        return conf, []
    conf, notes = migrate(conf)
    if write:
        bak = "%s.bak.%s" % (path, time.strftime(BAK_FMT))
        if not os.path.exists(bak):
            shutil.copy2(path, bak)
            notes.append("已备份 → %s" % os.path.basename(bak))
        json.dump(conf, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        notes.append("已写回，schema v%d" % SCHEMA)
    for n in notes:
        (log or (lambda *_: None))(n)
    return conf, notes


MIGRATIONS = {1: _m1_to_2, 2: _m2_to_3}


def load_rules(path):
    """读规则并就地迁移；返回 (conf, 迁移日志)"""
    with open(path, encoding="utf-8") as f:
        conf = json.load(f)
    ver = int(conf.get("schema_version") or 1)
    log = []
    if ver >= SCHEMA:
        return conf, ["规则 schema v%d，已是最新" % ver]
    bak = "%s.bak.%s" % (path, time.strftime(BAK_FMT))
    if not os.path.exists(bak):
        shutil.copy2(path, bak)
        log.append("已备份 → %s" % os.path.basename(bak))
    while ver < SCHEMA:
        fn = MIGRATIONS.get(ver)
        if fn is None:
            raise RuntimeError("缺少 v%d→v%d 的迁移函数，拒绝降级/跳级" % (ver, ver + 1))
        conf = fn(conf)
        log.append("v%d → v%d：%s" % (ver, ver + 1, fn.__doc__.strip().splitlines()[0][:40]))
        ver += 1
    conf["schema_version"] = SCHEMA
    conf["_migrated_from"] = (conf.get("_migrated_from") or []) + [int(json.load(open(bak, encoding="utf-8")).get("schema_version") or 1)] if os.path.exists(bak) else conf.get("_migrated_from", [])
    conf["rule_hash"] = rule_hash({k: v for k, v in conf.items() if not k.startswith("_")})
    with open(path, "w", encoding="utf-8") as f:
        json.dump(conf, f, ensure_ascii=False, indent=1)
    log.append("已写回，schema v%d，指纹 %s" % (SCHEMA, conf["rule_hash"]))
    return conf, log


def migrate(conf):
    """对内存里的规则字典做同样迁移（不落盘）；返回 (新配置, 日志)

    与 load_rules 共用 MIGRATIONS 链，便于测试和「打开旧规则文件」时先看差异再决定写回。
    """
    ver = int(conf.get("schema_version") or 1)
    log = []
    if ver >= SCHEMA:
        return conf, []                     # 已是最新：静默，别再弹「无需迁移」
    while ver < SCHEMA:
        fn = MIGRATIONS.get(ver)
        if fn is None:
            raise RuntimeError("缺少 v%d→v%d 的迁移函数，拒绝降级/跳级" % (ver, ver + 1))
        conf = fn(conf)
        log.append("v%d → v%d" % (ver, ver + 1))
        ver += 1
    conf["schema_version"] = SCHEMA
    return conf, log
