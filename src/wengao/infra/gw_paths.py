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
import time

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


def _copy_tree_keep(srcdir, dstdir, report, dry_run=False):
    """递归复制 srcdir 到 dstdir，已存在的目标文件一律跳过（不覆盖用户数据）。

    R07：原来只 `os.listdir` 拷顶层文件，`temp/排版结果/keep.docx`、
    `cache/preview/xx/yy.png` 这类嵌套内容整棵丢在原地，迁完就像「数据没了」。
    这里按 os.walk 逐层建目录，并把每一项的结局记进 report，失败不再静默。
    返回 (复制数, 跳过数, 失败数)。
    """
    copied = skipped = failed = 0
    if not os.path.isdir(srcdir):
        return copied, skipped, failed
    for cur, dirs, files in os.walk(srcdir):
        rel = os.path.relpath(cur, srcdir)
        target_dir = dstdir if rel == "." else os.path.join(dstdir, rel)
        if not dry_run:
            try:
                os.makedirs(target_dir, exist_ok=True)
            except OSError as ex:
                for fn in files:
                    report.append((os.path.join(cur, fn),
                                   os.path.join(target_dir, fn), "error:%s" % ex))
                failed += len(files)
                continue
        for fn in files:
            s = os.path.join(cur, fn)
            d = os.path.join(target_dir, fn)
            if os.path.exists(d):
                report.append((s, d, "skip"))
                skipped += 1
                continue
            if dry_run:
                report.append((s, d, "copied"))
                copied += 1
                continue
            try:
                shutil.copy2(s, d)
                report.append((s, d, "copied"))
                copied += 1
            except (OSError, shutil.Error) as ex:
                report.append((s, d, "error:%s" % ex))
                failed += 1
    return copied, skipped, failed


def migrate_from_legacy(dry_run=False):
    """把历史目录里的配置/日志/作业/预览缓存搬到当前 data_root。

    只复制、不删除源（回滚安全）。已存在且非空的目标文件不覆盖。
    返回 [(src, dst, "copied"|"skip"|"error:..."), ...]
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
        # 2) logs / jobs 子树：递归（R07），嵌套目录不再丢
        for sub_name in ("logs", "jobs"):
            src = os.path.join(src_root, sub_name)
            if not os.path.isdir(src):
                continue
            _copy_tree_keep(src, os.path.join(root, sub_name), report, dry_run)
        # 3) 预览缓存（文件散在目录里，直接合入 cache/preview）；可能是嵌套结构
        if os.path.basename(src_root) == "preview" and os.path.isdir(src_root):
            _copy_tree_keep(src_root, os.path.join(root, "cache", "preview"), report, dry_run)
    return report


def set_data_root(new_root, migrate=True):
    """改数据根目录：写覆盖文件，可选把旧根里的东西搬过去。

    new_root 会被规整成绝对路径；migrate=True 时把**当前** data_root 内容
    递归拷到新目录，再把历史遗留一并搬过去。返回新根路径。

    R07：原先只搬各子目录的顶层文件，且 `except: pass` 把失败全吃掉——
    用户点了「迁移」看到成功提示，实际上 `temp/排版结果/` 里的稿子没动。
    现在递归复制、逐项记报告，失败会抛给界面（由 `_change_data_root` 提示）。
    """
    new_root = os.path.abspath(os.path.expandvars(os.path.expanduser(new_root or "")))
    if not new_root:
        raise ValueError("数据目录不能为空")
    old_root = data_root()
    if migrate and old_root != new_root and os.path.isdir(old_root):
        # 先试一把能不能写，写不了就别急着改覆盖文件（否则「搬完找不到自己」）
        try:
            os.makedirs(new_root, exist_ok=True)
            probe = os.path.join(new_root, ".gw_write_probe")
            with open(probe, "w", encoding="utf-8") as f:
                f.write("ok")
            os.remove(probe)
        except OSError as ex:
            raise OSError("新数据目录不可写：%s" % ex) from ex

    # 写覆盖文件（放在 EXE 旁，和数据根解耦，避免「搬完就找不到自己」）
    with open(override_file(), "w", encoding="utf-8") as f:
        f.write(new_root + "\n")

    if migrate and old_root != new_root and os.path.isdir(old_root):
        report = []
        for sub in _SUBS:
            _copy_tree_keep(os.path.join(old_root, sub),
                            os.path.join(new_root, sub), report)
        failed = [r for r in report if str(r[2]).startswith("error")]
        if failed:
            # 不再静默：把失败条数与第一条原因带出去，界面会提示「迁移不完整」
            raise OSError("有 %d 项没能迁移，第一条原因：%s（%s）"
                          % (len(failed), failed[0][2], failed[0][0]))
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


# ---------------------------------------------------------------- 临时目录登记（O15）
# 历史上三套前缀各写各的：`gwfmt_`（process_file 的转换工作目录）、
# `gwconv_`（ensure_docx 的格式转换缓存）、`gongwen-`（gw_job 想清却清不到，
# 因为前两个根本没进它的匹配规则）。结果是「临时目录越跑越多，清理功能形同虚设」。
#
# 现在统一成 `gw-<kind>-`：`gw-fmt-`（排版工作目录）、`gw-conv-`（转换缓存）、
# `gw-prev-`（预览临时件）、`gw-geo-`（几何回归临时盒）。老前缀继续认，
# 免得用户机器上历史遗留的那批永远清不掉。
TEMP_PREFIX = "gw-"
LEGACY_TEMP_PREFIXES = ("gwfmt_", "gwconv_", "gongwen-", "gwgeo_", "gwjob_")
# 本进程当前仍在使用中的临时目录：清理时一律跳过，绝不删活人正在写的目录
_ACTIVE_TEMP = set()


def make_temp(kind="tmp"):
    """建一个可识别的临时目录并登记为本进程活动目录。"""
    import tempfile
    d = tempfile.mkdtemp(prefix="%s%s-" % (TEMP_PREFIX, kind), dir=temp_dir())
    _ACTIVE_TEMP.add(os.path.abspath(d))
    return d


def release_temp(path, remove=True):
    """用完了：注销登记，可选删除。"""
    ap = os.path.abspath(path or "")
    _ACTIVE_TEMP.discard(ap)
    if remove and ap:
        shutil.rmtree(ap, ignore_errors=True)


def active_temp():
    """当前进程还活着的临时目录（快照，调用方别改它）。"""
    return set(_ACTIVE_TEMP)


def is_temp_name(name):
    """目录名是否像本程序留下的临时目录（新旧前缀都算）。"""
    n = str(name or "")
    return n.startswith(TEMP_PREFIX) or any(n.startswith(p) for p in LEGACY_TEMP_PREFIXES)


def cleanup_stale_temp(min_age_hours=24):
    """启动清理：删掉陈旧临时目录，正在用的（本进程登记）一律跳过。

    只扫 `<data>/temp` 一层与本进程登记的父目录，不递归别人的目录树；
    超过 `min_age_hours`（默认 24 小时）才动，防止误删另一个实例正在写的稿子。
    返回 {"removed": [...], "kept": [...]}：removed 是真删掉的目录名，
    kept 是本程序前缀但被跳过（活动目录 / 还没到阈值）的目录名。
    不是本程序前缀的目录既不算 removed 也不算 kept，直接不碰。
    """
    root = os.path.abspath(temp_dir())
    cutoff = time.time() - max(0, min_age_hours) * 3600
    removed, kept = [], []
    if not os.path.isdir(root):
        return {"removed": removed, "kept": kept}
    active = active_temp()
    try:
        names = os.listdir(root)
    except OSError:
        return {"removed": removed, "kept": kept}
    for name in names:
        p = os.path.abspath(os.path.join(root, name))
        if not is_temp_name(name) or not os.path.isdir(p) or os.path.islink(p):
            continue
        if p in active:
            kept.append(name)
            continue
        try:
            if os.path.getmtime(p) >= cutoff:
                kept.append(name)
                continue
        except OSError:
            continue
        # 只删本程序前缀命名的目录，其余（含「排版结果」这类业务子目录）不动
        shutil.rmtree(p, ignore_errors=True)
        if not os.path.exists(p):
            removed.append(name)
        else:
            kept.append(name)
    return {"removed": removed, "kept": kept}


def temp_usage():
    """临时目录占用：(字节, 文件数, 目录数)，给 O19 诊断与设置页用。"""
    root = os.path.abspath(temp_dir())
    total = files = dirs = 0
    try:
        for dp, dns, fns in os.walk(root):
            dirs += len(dns)
            files += len(fns)
            for fn in fns:
                try:
                    total += os.path.getsize(os.path.join(dp, fn))
                except OSError:
                    pass
    except OSError:
        pass
    return total, files, dirs
