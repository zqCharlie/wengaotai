# -*- coding: utf-8 -*-
"""应用数据目录统一入口（迭代5：配置/缓存不再散落在 %TEMP% / %APPDATA%）。

默认规则：
    数据根目录 = <EXE 同目录>/data
    其下按类型分：config（配置）/ cache（缓存）/ temp（临时）/ logs（日志）/ jobs（作业）/ crash（崩溃转储）

用户改目录：把新路径写进 <EXE 同目录>/文稿台数据目录.txt（一行绝对路径），
下次启动或本进程内立刻生效。设置页「存储」可改路径并一键迁移历史数据。

为什么不用 %TEMP%：机房/内网机器常有还原卡或定期清空 TEMP，
排版缓存、作业清单、日志被清掉以后「断点续跑」和「诊断包」就废了。
放在 EXE 旁边，用户看得见、备份得了、换机器拷得走。
"""

import os
import shutil
import sys

APP_NAME = "文稿台"
_OVERRIDE_NAME = "文稿台数据目录.txt"
_SUBS = ("config", "cache", "temp", "logs", "jobs", "crash")


_ROOT_MARKERS = ("rules", "规则", "requirements.txt")


def app_dir():
    """EXE 所在目录（打包后）或源码根目录（开发态）。

    开发态不写死「上一级」：阶段 2 之后 src/ 可能再套一层包（src/wengao/），
    靠 markers 往上找仓库根，层级怎么变都不会指错。
    """
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    here = os.path.dirname(os.path.abspath(__file__))
    cur = here
    for _ in range(4):
        if any(os.path.exists(os.path.join(cur, m)) for m in _ROOT_MARKERS):
            return cur
        parent = os.path.dirname(cur)
        if parent == cur:
            break
        cur = parent
    return os.path.dirname(here)


def override_file():
    return os.path.join(app_dir(), _OVERRIDE_NAME)


def _read_override():
    try:
        p = override_file()
        if os.path.isfile(p):
            with open(p, "r", encoding="utf-8") as f:
                line = (f.read() or "").strip()
            if line:
                return os.path.abspath(os.path.expandvars(os.path.expanduser(line)))
    except Exception:
        pass
    return None


def data_root():
    """数据根目录：优先覆盖文件，否则 <app_dir>/data。不创建目录。"""
    return _read_override() or os.path.join(app_dir(), "data")


def _sub(name, create=True):
    p = os.path.join(data_root(), name)
    if create:
        try:
            os.makedirs(p, exist_ok=True)
        except Exception:
            pass
    return p


def config_dir():
    return _sub("config")


def cache_dir():
    return _sub("cache")


def temp_dir():
    return _sub("temp")


def work_dir():
    """排版中间稿目录：<data>/temp/排版结果（迭代17：不再写进源文件目录）。

    排版时生成的 `原名_排版.docx` / PDF 暂存在这里，预览、校验都读它；
    源文件目录保持干净，最终成品由「导出」另存到用户选定的位置。
    """
    d = os.path.join(temp_dir(), "排版结果")
    try:
        os.makedirs(d, exist_ok=True)
    except Exception:
        pass
    return d


def logs_dir():
    return _sub("logs")


def jobs_dir():
    return _sub("jobs")


def crash_dir():
    return _sub("crash")


def settings_file():
    return os.path.join(config_dir(), "settings.json")


def rules_file():
    return os.path.join(config_dir(), "rules.json")


def judge_file():
    return os.path.join(config_dir(), "判据表.json")


def ensure():
    """建齐全部子目录；返回 data_root。任一失败不抛，靠后续写入方自行兜底。"""
    root = data_root()
    try:
        os.makedirs(root, exist_ok=True)
        for s in _SUBS:
            os.makedirs(os.path.join(root, s), exist_ok=True)
    except Exception:
        pass
    return root


def _dir_size(path):
    total = 0
    try:
        for dp, _dns, fns in os.walk(path):
            for fn in fns:
                try:
                    total += os.path.getsize(os.path.join(dp, fn))
                except Exception:
                    pass
    except Exception:
        pass
    return total


def legacy_roots():
    """历史版本写过的位置（迁移源）。顺序即优先级。"""
    out = []
    appdata = os.environ.get("APPDATA") or os.path.expanduser("~")
    local = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    home = os.path.expanduser("~")
    out.append(("v3-config", os.path.join(appdata, "GongwenStudio")))          # settings/rules/判据
    out.append(("v3-home", os.path.join(home, ".gongwenstudio")))               # logs/jobs
    out.append(("v3-preview", os.path.join(local, "GongwenStudio", "preview")))
    out.append(("v3-preview2", os.path.join(local, "GongwenStudio")))
    return out


# 历史位置 → 新位置的文件名映射（只搬这些文件名，不整树覆盖）
_LEGACY_FILE_MAP = {
    "settings.json": ("config", "settings.json"),
    "rules.json": ("config", "rules.json"),
    "判据表.json": ("config", "判据表.json"),
}


def migrate_from_legacy(dry_run=False):
    """把历史目录里的配置/日志/作业/预览缓存搬到当前 data_root。

    只复制、不删除源（回滚安全）。已存在且非空的目标文件不覆盖。
    返回 [(src, dst, "copied"|"skip"|"missing"), ...]
    """
    ensure()
    root = data_root()
    report = []
    for _tag, src_root in legacy_roots():
        if not os.path.isdir(src_root):
            continue
        # 1) 顶层配置文件
        for fn, (sub, dst_name) in _LEGACY_FILE_MAP.items():
            src = os.path.join(src_root, fn)
            dst = os.path.join(root, sub, dst_name)
            if not os.path.isfile(src):
                continue
            if os.path.isfile(dst) and os.path.getsize(dst) > 0:
                report.append((src, dst, "skip"))
                continue
            if not dry_run:
                try:
                    os.makedirs(os.path.dirname(dst), exist_ok=True)
                    shutil.copy2(src, dst)
                    report.append((src, dst, "copied"))
                except Exception as ex:
                    report.append((src, dst, "error:%s" % ex))
            else:
                report.append((src, dst, "copied"))
        # 2) logs / jobs 子树
        for sub_name in ("logs", "jobs"):
            src = os.path.join(src_root, sub_name)
            if not os.path.isdir(src):
                # 旧 ~/.gongwenstudio/logs 这种
                continue
            dst = os.path.join(root, sub_name)
            if not dry_run:
                try:
                    os.makedirs(dst, exist_ok=True)
                    for fn in os.listdir(src):
                        s = os.path.join(src, fn)
                        d = os.path.join(dst, fn)
                        if os.path.isfile(s) and not os.path.exists(d):
                            shutil.copy2(s, d)
                            report.append((s, d, "copied"))
                except Exception as ex:
                    report.append((src, dst, "error:%s" % ex))
        # 3) 预览缓存（文件散在目录里，直接合入 cache/preview）
        if os.path.basename(src_root) == "preview" and os.path.isdir(src_root):
            dst = os.path.join(root, "cache", "preview")
            if not dry_run:
                try:
                    os.makedirs(dst, exist_ok=True)
                    for fn in os.listdir(src_root):
                        s = os.path.join(src_root, fn)
                        d = os.path.join(dst, fn)
                        if os.path.isfile(s) and not os.path.exists(d):
                            shutil.copy2(s, d)
                            report.append((s, d, "copied"))
                except Exception as ex:
                    report.append((src_root, dst, "error:%s" % ex))
    return report


def set_data_root(new_root, migrate=True):
    """改数据根目录：写覆盖文件，可选把旧根里的东西搬过去。

    new_root 会被规整成绝对路径；migrate=True 时把**当前** data_root 内容
    拷到新目录，再把历史遗留一并搬过去。
    """
    new_root = os.path.abspath(os.path.expandvars(os.path.expanduser(new_root or "")))
    if not new_root:
        raise ValueError("数据目录不能为空")
    old_root = data_root()
    # 写覆盖文件（放在 EXE 旁，和数据根解耦，避免「搬完就找不到自己」）
    with open(override_file(), "w", encoding="utf-8") as f:
        f.write(new_root + "\n")
    if migrate and old_root != new_root and os.path.isdir(old_root):
        try:
            os.makedirs(new_root, exist_ok=True)
            for sub in _SUBS:
                s = os.path.join(old_root, sub)
                d = os.path.join(new_root, sub)
                if not os.path.isdir(s):
                    continue
                os.makedirs(d, exist_ok=True)
                for fn in os.listdir(s):
                    sp = os.path.join(s, fn)
                    dp = os.path.join(d, fn)
                    if os.path.isfile(sp) and not os.path.exists(dp):
                        shutil.copy2(sp, dp)
        except Exception:
            pass
    if migrate:
        migrate_from_legacy()
    ensure()
    return new_root


def reset_data_root():
    """删掉覆盖文件，回到默认 <app_dir>/data（不删任何数据）。"""
    try:
        p = override_file()
        if os.path.isfile(p):
            os.remove(p)
    except Exception:
        pass
    return data_root()


def describe():
    """给设置页展示：根目录、各子目录与占用。"""
    root = data_root()
    rows = [("数据根目录", root)]
    for s in _SUBS:
        p = os.path.join(root, s)
        rows.append((s, "%s  ·  %s" % (p, _fmt_size(_dir_size(p)))))
    rows.append(("覆盖文件", override_file() if os.path.isfile(override_file()) else "（未设置，用默认）"))
    return rows


def _fmt_size(n):
    if n < 1024:
        return "%d B" % n
    if n < 1024 * 1024:
        return "%.1f KB" % (n / 1024.0)
    return "%.1f MB" % (n / (1024.0 * 1024.0))


# ---------------------------------------------------------------- 缓存清理（迭代8）
# 只清这两类：预览 PDF/图片、改判试排稿、Word/WPS 转换中间目录、临时目录。
# config（设置/规则/判据）、jobs（排版历史/断点续跑）、logs、crash 一律不动。
_CLEAN_SUBS = ("cache", "temp")


def _count_files(path):
    n = 0
    try:
        for _dp, _dns, fns in os.walk(path):
            n += len(fns)
    except Exception:
        pass
    return n


def cache_usage():
    """缓存/临时目录占用：(字节数, 文件数)。给设置页显示、清理前后对比。"""
    total, count = 0, 0
    for s in _CLEAN_SUBS:
        p = os.path.join(data_root(), s)
        total += _dir_size(p)
        count += _count_files(p)
    return total, count


def cleanup_cache():
    """清空 cache/ 与 temp/ 的**内容**，目录本身留着。

    安全护栏：目标必须落在当前 data_root 下、且目录名恰是 cache / temp；
    任何一项不符就跳过并记进 errors，不会碰到配置、作业历史、日志或用户文件。
    正在被占用的文件删除失败会记录但不抛，剩余内容下次再清。
    返回 {"files", "dirs", "bytes", "errors"}。
    """
    root = os.path.abspath(data_root())
    stat = {"files": 0, "dirs": 0, "bytes": 0, "errors": []}
    for s in _CLEAN_SUBS:
        d = os.path.join(root, s)
        try:
            guarded = (os.path.commonpath([os.path.abspath(d), root]) == root
                       and os.path.basename(os.path.abspath(d)) == s)
        except Exception:
            guarded = False
        if not guarded:
            stat["errors"].append("跳过可疑路径：%s" % d)
            continue
        if not os.path.isdir(d):
            continue
        try:
            names = os.listdir(d)
        except Exception as ex:
            stat["errors"].append("%s: %s" % (s, ex))
            continue
        for name in names:
            p = os.path.join(d, name)
            try:
                if os.path.isdir(p) and not os.path.islink(p):
                    stat["bytes"] += _dir_size(p)
                    stat["files"] += _count_files(p)
                    shutil.rmtree(p)
                    stat["dirs"] += 1
                else:
                    try:
                        stat["bytes"] += os.path.getsize(p)
                    except Exception:
                        pass
                    os.remove(p)
                    stat["files"] += 1
            except Exception as ex:
                stat["errors"].append("%s: %s" % (name, ex))
    # 保证下一次调用方仍可直接往里写
    for s in _CLEAN_SUBS:
        try:
            os.makedirs(os.path.join(root, s), exist_ok=True)
        except Exception:
            pass
    return stat


def cleanup_crash(min_age_days=7):
    """启动时清掉过期的空崩溃转储（质检 Q8）。

    只动 `crash/` 下「空文件 + `.fault` 后缀 + mtime 早于 min_age_days 天」的项；
    非空转储（真有栈/内存摘要）一律保留。返回 {"removed", "errors"}。
    """
    import time as _time
    removed, errors = 0, []
    d = os.path.join(os.path.abspath(data_root()), "crash")
    root = os.path.abspath(data_root())
    try:
        guarded = (os.path.commonpath([d, root]) == root
                   and os.path.basename(d) == "crash")
    except Exception:
        guarded = False
    if not guarded or not os.path.isdir(d):
        return {"removed": 0, "errors": ["跳过可疑路径：%s" % d] if not guarded else []}
    cutoff = _time.time() - min_age_days * 86400
    try:
        names = os.listdir(d)
    except Exception as ex:
        return {"removed": 0, "errors": [str(ex)]}
    for name in names:
        if not name.endswith(".fault"):
            continue
        p = os.path.join(d, name)
        try:
            st = os.stat(p)
            if st.st_size == 0 and st.st_mtime < cutoff:
                os.remove(p)
                removed += 1
        except Exception as ex:
            errors.append("%s: %s" % (name, ex))
    return {"removed": removed, "errors": errors}
