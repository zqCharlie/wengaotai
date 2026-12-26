# -*- coding: utf-8 -*-
"""设置文件的读写服务：schema 版本、迁移、原子写、损坏恢复（O20）。

**为什么要有这个模块**
原来设置文件由 `main.py` 里散落的 `open(...)` 直接读写：
- 写入是 `open(path,"w")` 后 `json.dump`，中途断电/磁盘满/被强杀就留下**半截 JSON**，
  下次启动 `json.load` 抛错 → `except Exception: return` → **用户所有设置静默清零**；
- 保存外面套 `except Exception: pass`，写失败了用户完全不知道；
- 没有 `schema_version`，将来改设置结构时**没法判断文件是哪个年代写的**，
  只能靠「某个键在不在」猜，猜错就丢配置。

**本模块提供 4 件事**
1. `save()`：临时文件 + fsync + `os.replace` 原子替换，并留一份 `last-good`。
   失败**抛异常**（`SettingsError`），不再 `pass`，让调用方能提示用户。
2. `load()`：返回 `(data, info)`。`info` 说明这次读到的状态（正常 / 已迁移 /
   损坏已恢复 / 版本过高），调用方据此决定要不要给用户提示。
3. `migrate()`：按 `MIGRATIONS` 链把旧结构升到 `SCHEMA`。缺 `schema_version`
   视为 v0。升级前先备份 `settings.json.bak-v<旧版本>-<时间戳>`。
4. 损坏恢复：非 JSON / 截断 / 顶层不是对象 → 把原文件改名为
   `settings.json.corrupt-<时间戳>` 留存（**绝不删**，用户可能靠它自救），返回空配置。

**两条硬约束（不知道就会出事）**

① **路径一律由调用方传入，本模块不自己解析。**
   `gw_geomui.collect()` 靠 monkeypatch `main._settings_file` 把设置重定向到临时目录，
   如果这里内部去调 `gw_paths.settings_file()`，几何采集就会**写进用户的真实设置文件**。

② **只 import 标准库 + `gw_atomic`（同属 infra）。** 分层守卫要求 infra 不反向依赖业务模块。

**高版本文件不覆盖**：`schema_version > SCHEMA` 说明设置被更新版本的软件写过。
这时**照读已知键、绝不写回**——写回会用旧结构把新版本才有的键抹掉。
用户降级回老版本改一次设置，新版本的配置就全丢了。
"""

import json
import os
import shutil
import time

from wengao.infra import gw_atomic as A

# 当前设置结构版本。改动设置文件的结构（增删/改语义的键）才需要 +1，
# 单纯新增一个可选键不用——老版本读到不认识的键会自动保留。
#
# v1：引入 schema_version 与迁移链；平铺字号键降级为镜像，以 `styles` 为准。
# v2：补出 O19/O10 新增的 `perf_log` / `name_rule` 默认值；清掉 4 个已经
#     没有任何读取方的更新配置键（见 `_OBSOLETE_UPDATE_KEYS`）。
# v3：补出 U05 新增的 `task_history` 默认值（保留策略），见 `_v2_to_v3`。
SCHEMA = 3

LAST_GOOD_SUFFIX = ".last-good"

# 状态码：调用方据此决定要不要提示用户
OK = "ok"                    # 正常读到
MIGRATED = "migrated"        # 旧版本，已迁移（可能已写回）
TOO_NEW = "too_new"          # 版本比本程序高，只读不写
RECOVERED = "recovered"      # 文件损坏，已留存原文件并回默认值
ABSENT = "absent"            # 文件不存在（首次运行）


class SettingsError(Exception):
    """设置读写失败。`code` 供上层翻译，`hint` 是给用户看的处置建议。"""

    def __init__(self, code, message, hint=""):
        Exception.__init__(self, message)
        self.code = code
        self.message = message
        self.hint = hint

    def __str__(self):
        return self.message


# ---------------------------------------------------------------- 路径

def _bak_path(path, ver):
    return "%s.bak-v%d-%s" % (path, int(ver), time.strftime("%Y%m%d%H%M%S"))


def _corrupt_path(path):
    return "%s.corrupt-%s" % (path, time.strftime("%Y%m%d%H%M%S"))


def _last_good_path(path):
    return path + LAST_GOOD_SUFFIX


# ---------------------------------------------------------------- 迁移

def _v0_to_v1(conf):
    """v0 → v1：补齐 `schema_version`，并把「只有一个总字号」的老设置拆成全槽位。

    老设置文件（v0）只有 `font`/`size`/`title_font`/`title_size` 这几个平铺键，
    以及可能存在的 `styles`。v1 起以 `styles` 为准，平铺键降级为「给老版本读的镜像」。
    这里只做**补全**，不删除任何键：用户自己加的、或不认识的键一律原地保留。
    """
    if not isinstance(conf, dict):
        return {}
    # 只有平铺键、没有 styles 的：按「正文/标题」两个槽位补出 styles
    styles = conf.get("styles")
    if not isinstance(styles, dict) or not styles:
        body_font = conf.get("font") or ""
        body_size = conf.get("size") or ""
        title_font = conf.get("title_font") or body_font
        title_size = conf.get("title_size") or body_size
        if body_font or body_size or title_font or title_size:
            conf["styles"] = {
                "body": {"font": body_font, "size": body_size,
                         "bold": bool(conf.get("body_bold")),
                         "italic": bool(conf.get("body_italic"))},
                "title": {"font": title_font, "size": title_size,
                          "bold": bool(conf.get("title_bold")),
                          "italic": bool(conf.get("title_italic"))},
            }
    return conf


# 早期版本在设置里存过的更新配置。迭代11 起更新源/间隔/是否自动检查全部由
# `gw_update_config` 与管理员的更新清单决定，客户端不再从设置里读这些。
#
# **这四个键在代码里已经没有任何读取方**（2026-12-25 全库核对：
# 除下面 main.py 那条「不再读取」的注释外，零命中），是纯死数据。
# 留着它们有两个坏处：
# ① 用户手改设置文件时会被它们误导，以为改了有用（实际完全无效）；
# ② 将来排查「为什么更新源不对」时，会有人去翻这几个键——那是一条假线索。
# 所以 v2 清掉。清理只针对这四个明确废弃的键，其它不认识的键仍然一个不动。
_OBSOLETE_UPDATE_KEYS = ("auto_update", "update_interval",
                         "update_urls", "update_allow_local")


def _v1_to_v2(conf):
    """v1 → v2：给 O19/O10 新增的两个设置项补默认值，并清掉废弃的更新键。

    **为什么必须给这两个键补默认值**（O09–O19 整改记录明确要求
    「O20 做迁移链时要能认出这两个键」）：

    这两个键是 O19（慢操作日志）和 O10（命名模板）才加进去的。从旧版本升上来的
    设置文件里**根本没有它们**，代码靠 `s.get("perf_log", False)` 兜底——看起来没事，
    但两个问题一直在：
    ① **迁移后的文件自相矛盾**：明明已经标成「最新结构 v2」，里面却缺最新版本
       必有的字段。以后写迁移的人看到 v2 就假定各键齐备，一取就 KeyError。
    ② **回退老版本再升回来会丢状态**：老版本不认识这两个键，整体重写设置文件时
       不会带上它们；升回来又是「缺失 → 用默认值」，用户开过的慢日志开关、
       配过的命名模板就悄悄恢复成默认了。文件里把键显式写全，老版本照样会丢，
       但至少新版本之间的迁移是完整的、可核查的。

    ⚠ **键名以实际代码为准，不是以报告措辞为准。**
    报告里写的是「`perf_log` 与 `naming` 两个键」，实测核对：
    - `perf_log` 确实是顶层键，名字一致；
    - 命名模板在设置文件里的**实际键名是 `name_rule`**（`main.save_settings`
      写 `"name_rule"`、`_load_settings` 读 `s.get("name_rule")`）。
      报告里的 `naming` 是**引擎配置里的键**——`main.collect_cfg()` 写的是
      `cfg["naming"] = {"template": tpl}`，那份 cfg 传给排版引擎，**不落设置文件**。
    真实设置文件（`dist_v4.1.10/data/config/settings.json`，39 个顶层键）里
    也只有 `name_rule`、没有 `naming`。若照报告字面去补一个 `naming` 键，
    等于凭空造一个全程序不读的孤立字段——比不补更糟。

    **只补不删**（废弃键除外，理由见 `_OBSOLETE_UPDATE_KEYS`）：
    用户自己加的自定义键一律原样保留。
    """
    from wengao.infra import gw_naming as NAMING     # 同在 infra 层，不越界

    if not isinstance(conf, dict):
        return {}
    conf.setdefault("perf_log", False)
    conf.setdefault("name_rule", NAMING.DEFAULT)
    for k in _OBSOLETE_UPDATE_KEYS:
        conf.pop(k, None)
    return conf


# 任务历史保留策略（U05 ④）。**只是清理弹窗的默认选项 / 预览依据，绝不静默删**。
# 两个模式各自记住上次的数值，切模式不互相覆盖；范围校验见 `check_task_history`。
TASK_HISTORY_DEFAULT = {"mode": "count", "keep": 100, "days": 90}
_TASK_KEEP_MIN, _TASK_KEEP_MAX = 1, 500
_TASK_DAYS_MIN, _TASK_DAYS_MAX = 1, 3650


def _v2_to_v3(conf):
    """v2 → v3：补出 U05 新增的 `task_history` 默认值（保留策略）。

    为什么给它一条迁移、而不是像普通可选键那样靠读的时候兜底：
    与 `_v1_to_v2` 里补 `perf_log` / `name_rule` 同一个道理——迁移后标成
    「最新结构 v3」的文件里却缺 v3 必有的字段，下一个写迁移的人一取就 KeyError；
    而且降级回老版本再升回来，用户配过的保留策略会静默归零。
    """
    if not isinstance(conf, dict):
        return {}
    conf.setdefault("task_history", dict(TASK_HISTORY_DEFAULT))
    return conf


# 迁移链：v0 → v1 → v2 → v3。将来加 v4 就往这里加 3: _v3_to_v4。
MIGRATIONS = {0: _v0_to_v1, 1: _v1_to_v2, 2: _v2_to_v3}


def check_task_history(raw):
    """校验 `task_history`，返回 `(值, ok)`。非法回退默认并给出一条 warn 说明。

    - `mode` 只能是 `"count"` / `"days"`（缺省 `"count"`）；
    - `keep` 1–500 整数、`days` 1–3650 整数（bool 不算整数：JSON 里 `true` 常被
      误当成 1，判成合法就会让「保留 1 条」这种莫名其妙的值落进来）；
    - 两个数值**分别校验、分别回退**：用户只填坏了一个，不该把另一个也扔掉。
    返回的第二个元素 `warn` 是空串表示没问题，否则是一句给日志看的话。
    """
    out = dict(TASK_HISTORY_DEFAULT)
    warns = []
    if not isinstance(raw, dict):
        return out, ("task_history 不是对象，已回退默认值"
                     if raw is not None else "")
    mode = raw.get("mode")
    if mode in ("count", "days"):
        out["mode"] = mode
    elif mode is not None:
        warns.append("mode=%r 非法" % (mode,))
    for key, lo, hi in (("keep", _TASK_KEEP_MIN, _TASK_KEEP_MAX),
                        ("days", _TASK_DAYS_MIN, _TASK_DAYS_MAX)):
        v = raw.get(key)
        if v is None:
            continue
        bad = isinstance(v, bool) or not isinstance(v, int) or v < lo or v > hi
        if bad:
            warns.append("%s=%r 超出 %d–%d" % (key, v, lo, hi))
        else:
            out[key] = v
    return out, "；".join(warns)


def version_of(conf):
    """取配置里的 schema 版本；缺失或非法一律当 v0（最老的结构）。"""
    if not isinstance(conf, dict):
        return 0
    try:
        return int(conf.get("schema_version") or 0)
    except (TypeError, ValueError):
        return 0


def migrate(conf):
    """对内存里的配置做迁移，**不落盘**。返回 (新配置, 从版本, 迁移说明列表)。"""
    if not isinstance(conf, dict):
        conf = {}
    ver = version_of(conf)
    start = ver
    notes = []
    if ver > SCHEMA:
        # 高版本：一个键都不动，交给调用方决定「只读」
        return conf, start, ["设置文件版本 v%d 高于本程序支持的 v%d，只读不写" % (ver, SCHEMA)]
    while ver < SCHEMA:
        fn = MIGRATIONS.get(ver)
        if fn is None:
            # 缺迁移函数时**必须停手**：跳级或猜字段都会把用户配置改坏
            raise SettingsError(
                "MIGRATION_MISSING",
                "缺少设置文件 v%d → v%d 的迁移规则，已停止迁移" % (ver, ver + 1),
                "请升级到较新版本的程序；原设置文件没有被修改。")
        conf = fn(conf) or {}
        notes.append("设置 v%d → v%d" % (ver, ver + 1))
        ver += 1
    if SCHEMA != start and isinstance(conf, dict):
        conf["schema_version"] = SCHEMA
    return conf, start, notes


# ---------------------------------------------------------------- 读

def load(path, allow_migrate=True, write_back=None, recover=True):
    """读设置文件。返回 `(data, info)`，info 是：

        {"status": OK|MIGRATED|TOO_NEW|RECOVERED|ABSENT,
         "version": 读到的原版本, "notes": [...], "corrupt": 损坏文件留存路径}

    `write_back` 为 None 时：迁移过的文件**自动写回**（默认行为，与老版本一致）。
    传 False 则只迁移内存、不落盘（几何采集这类「只想看一眼」的场景用）。

    `recover=False` 时**连改名都不做**：读到损坏文件只报告状态，原文件一个字节不动。
    启动早期的「瞄一眼」必须用它——那时界面还没建，没有地方告诉用户「设置已被重置」，
    偷偷把文件改名搬走，用户就再也不知道自己那些设置去哪了。真正的恢复交给后面
    那次正经的 `load()`（`main._load_settings`）来做，那里有界面可以提示。
    """
    info = {"status": ABSENT, "version": 0, "notes": [], "corrupt": ""}
    if not os.path.isfile(path):
        return {}, info

    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = f.read()
    except OSError as exc:
        raise SettingsError("READ", "设置文件读不动：%s（%s）"
                            % (os.path.basename(path), exc),
                            "检查文件是否被其他程序占用、或所在磁盘是否可读。")

    # 空文件按「首次运行」处理，不当损坏：老版本可能先 touch 再写
    if not raw.strip():
        info["status"] = ABSENT
        return {}, info

    try:
        conf = json.loads(raw)
    except ValueError as exc:
        # 截断 / 非 JSON：留存原文件再回默认值，**绝不直接删**
        info["status"] = RECOVERED
        if not recover:
            info["notes"].append("设置文件损坏（%s），本次只报告、不动文件" % exc)
            return {}, info
        keep = _corrupt_path(path)
        try:
            shutil.move(path, keep)
            info["corrupt"] = keep
            info["notes"].append("设置文件损坏（%s），已留存为 %s"
                                 % (exc, os.path.basename(keep)))
        except OSError:
            info["notes"].append("设置文件损坏（%s），且留存失败" % exc)
        return {}, info

    if not isinstance(conf, dict):
        # 顶层是数组/字符串：同样算损坏（老版本写坏了才会这样）
        info["status"] = RECOVERED
        info["notes"].append("设置文件顶层不是对象，已按损坏处理")
        if not recover:
            return {}, info
        keep = _corrupt_path(path)
        try:
            shutil.move(path, keep)
            info["corrupt"] = keep
        except OSError:
            pass
        return {}, info

    ver = version_of(conf)
    info["version"] = ver

    if ver > SCHEMA:
        # 高版本：照读已知键，**绝不写回**
        info["status"] = TOO_NEW
        info["notes"].append("设置由 v%d 版本创建（本程序支持到 v%d），本次不修改该文件"
                             % (ver, SCHEMA))
        return conf, info

    if ver >= SCHEMA:
        info["status"] = OK
        return conf, info

    if not allow_migrate:
        info["status"] = MIGRATED
        info["notes"].append("设置版本 v%d 落后（当前 v%d），本次只读不迁移" % (ver, SCHEMA))
        return conf, info

    # 迁移：先备份，再改，最后按需写回
    migrated, start, notes = migrate(dict(conf))
    info["notes"].extend(notes)
    info["status"] = MIGRATED

    do_write = True if write_back is None else bool(write_back)
    if do_write:
        bak = _bak_path(path, start)
        try:
            if not os.path.exists(bak):
                shutil.copy2(path, bak)
                info["notes"].append("已备份 → %s" % os.path.basename(bak))
        except OSError as exc:
            # 备份失败就不写回：宁可不迁移，也不能在没有退路的情况下改用户文件
            info["notes"].append("备份失败（%s），本次不写回" % exc)
            return migrated, info
        try:
            save(path, migrated, keep_last_good=False)
            info["notes"].append("已写回，设置 v%d" % SCHEMA)
        except SettingsError as exc:
            info["notes"].append("写回失败（%s），本次仅在内存中使用迁移结果" % exc)
    return migrated, info


# ---------------------------------------------------------------- 写

def save(path, data, keep_last_good=True):
    """原子写设置文件。失败**抛 SettingsError**，绝不静默吞掉。

    三步（与 `gw_atomic` 一致）：同目录临时文件 → fsync → `os.replace`。
    额外多做一步：替换前把现有文件复制成 `settings.json.last-good`，
    这样下次读到损坏文件时，用户至少还能手工捞回上一份好的。
    """
    if not isinstance(data, dict):
        raise SettingsError("BAD_DATA", "设置内容不是对象，拒绝写入")
    payload = json.dumps(data, ensure_ascii=False, indent=2)
    folder = os.path.dirname(os.path.abspath(path))
    try:
        if folder:
            os.makedirs(folder, exist_ok=True)
    except OSError as exc:
        raise SettingsError("PERMISSION", "设置目录建不出来：%s（%s）" % (folder, exc),
                            "检查数据目录是否可写，或在设置里换一个数据目录。")

    # last-good：保留「上一次成功写入的完整内容」。放在替换前复制，
    # 这样若本次替换失败，last-good 仍是上一份可用的。
    if keep_last_good and os.path.isfile(path):
        try:
            shutil.copy2(path, _last_good_path(path))
        except OSError:
            pass                    # last-good 是加分项，失败不该拦住主写入

    try:
        A.write_text(path, payload, encoding="utf-8", kind=A.KIND_RAW)
    except A.AtomicError as exc:
        raise SettingsError(getattr(exc, "code", "WRITE"),
                            "设置保存失败：%s" % exc,
                            getattr(exc, "hint", "") or
                            "磁盘可能已满或数据目录只读，改动没有被保存。")
    except OSError as exc:
        raise SettingsError("WRITE", "设置保存失败：%s" % exc,
                            "磁盘可能已满或数据目录只读，改动没有被保存。")
    return os.path.abspath(path)


# ---------------------------------------------------------------- 便捷

def new_document():
    """一份全新的空设置（带 schema_version），首次运行与损坏恢复都用它。"""
    return {"schema_version": SCHEMA}


# ---------------------------------------------------------------- 未知键

def split_unknown(conf, known):
    """把 `conf` 里不在 `known` 中的键挑出来，原样返回。

    用途：`main.save_settings()` 是从界面状态**重建**一份新字典写入，只含它知道的键。
    这样写会把两类键抹掉：
    ① 用户手工加的自定义键；
    ② 更新版本才有的键（用户降级用一次，升回去发现新版配置全没了）。

    所以调用方在重建前先调这个，把 `conf` 里不认识的键捞出来，写完再 `setdefault` 回去。
    **`known` 由调用方给**，不从本模块猜——键清单属于业务侧知识。
    """
    if not isinstance(conf, dict):
        return {}
    known = set(known or ())
    return dict((k, v) for k, v in conf.items() if k not in known)
