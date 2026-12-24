# -*- coding: utf-8 -*-
"""原子落盘：成品要么是完整的，要么根本没出现过。

**为什么需要这件事**：原来是 `doc.save(dst)` 直接写目标文件。磁盘满、断电、
任务管理器强杀、Office 导出中途崩，都会在目标位置留下半截 docx。Word 打开
半截包会报「内容有问题，是否恢复」，用户第一反应是「这软件排坏了」；更糟的是
原来那份同名成品已被截断覆盖，等于新旧的都没了。PDF 同理。

**做法三步，缺一不可**：
1. 写在目标**同目录**的 `.名字.gwpart-<pid>-<随机>.<ext>`。必须同目录，`os.replace`
   才能一步换名；跨盘换名在 Python 里退化成「复制 + 删除」，那就不是原子的了。
2. `flush()` + `os.fsync()` 落盘，再按类型自检：docx 必须是 zip 且含
   `word/document.xml`（`testzip()` 还要能过），PDF 看头 `%PDF-` 与尾 `%%EOF`。
   自检不通过就当没写过。
3. `os.replace()` 换上去。这一步在 Windows 上走 `MoveFileEx` +
   `REPLACE_EXISTING`，是原子的：换名之前目标始终是旧内容，换名之后始终是新内容，
   不存在「一半新一半旧」的可见状态。

替换前任何一步失败，只删临时文件，目标原样不动。

**临时文件保留扩展名**：Word 打开没有扩展名的文件会先弹「格式不匹配」的确认框，
所以 part 文件名是 `.报告_排版.gwpart-9012-1a2b.docx` 而不是 `.报告_排版.gwpart`。

**目标被占用**：Word/WPS 正开着同名成品时 `os.replace` 会 `PermissionError`。
这里翻成 `LOCKED`，由上层（gw_docx / 引擎）说成人话「先关掉这个文件」。

**为什么不顺便备份**：排版成品目录是用户自己的地盘，每次替换都塞一份 `.bak`
会让人以为多了文件。`backup=True` 留给配置类调用方（规则、设置）显式要求。

**依赖**：只 import 标准库。本模块属 infra 层，不许反向依赖任何业务模块。
"""

import contextlib
import os
import random
import shutil
import time
import zipfile

# 临时文件标记。带前导点：资源管理器里不显眼，也不会被「_排版 结尾」之类
# 的成品规则误认（O11 的目录递归会跳过它）。
PART_TAG = ".gwpart-"

KIND_RAW = "raw"
KIND_DOCX = "docx"
KIND_PDF = "pdf"

# 陈旧临时文件保留时长：24 小时。低于这个值可能还有别的进程在写。
STALE_HOURS = 24


class AtomicError(Exception):
    """落盘失败：`code` 与引擎的错误码一致，供上层翻成人话。"""

    def __init__(self, code, message, hint=""):
        Exception.__init__(self, message)
        self.code = code
        self.message = message
        self.hint = hint

    def __str__(self):
        return self.message


# ---------------------------------------------------------------- 路径

def part_path(dst):
    """给目标算出同目录的临时文件名（带原扩展名）。"""
    full = os.path.abspath(dst)
    folder = os.path.dirname(full) or "."
    stem, ext = os.path.splitext(os.path.basename(full))
    tag = "%s%d-%04x" % (PART_TAG, os.getpid(), random.getrandbits(16))
    return os.path.join(folder, "." + stem + tag + ext)


def is_part(name):
    """文件名/路径是否是本模块的临时产物（展示与清理要跳过它）。"""
    return PART_TAG in os.path.basename(str(name or ""))


def kind_of(path):
    ext = os.path.splitext(str(path or ""))[1].lower()
    if ext in (".docx", ".dotx", ".docm"):
        return KIND_DOCX
    if ext == ".pdf":
        return KIND_PDF
    return KIND_RAW


# ---------------------------------------------------------------- 自检

def verify(path, kind=None):
    """按类型检查临时文件是否「像一份完整成品」。不通过抛 AtomicError。"""
    kind = kind or kind_of(path)
    base = os.path.basename(str(path))
    if not os.path.isfile(path):
        raise AtomicError("VERIFY", "临时文件没写出来：%s" % base,
                          "磁盘可能满了，或输出目录没有写权限。")
    size = 0
    try:
        size = os.path.getsize(path)
    except OSError:
        pass

    if kind == KIND_DOCX:
        if size <= 0:
            raise AtomicError("VERIFY", "写出来的 docx 是空文件：%s" % base,
                              "磁盘可能满了。")
        try:
            if not zipfile.is_zipfile(path):
                raise AtomicError("VERIFY", "写出来的 docx 不是有效的压缩包：%s" % base,
                                  "磁盘写入可能被中断，请重试一次。")
            with zipfile.ZipFile(path) as z:
                names = z.namelist()
                if "word/document.xml" not in names:
                    raise AtomicError("VERIFY", "写出来的 docx 缺正文部件：%s" % base)
                bad = z.testzip()
                if bad:
                    raise AtomicError("VERIFY", "写出来的 docx 有损坏条目（%s）：%s"
                                      % (bad, base))
        except zipfile.BadZipFile:
            raise AtomicError("VERIFY", "写出来的 docx 不是有效的压缩包：%s" % base)
        return True

    if kind == KIND_PDF:
        if size < 64:
            raise AtomicError("VERIFY", "写出来的 PDF 太小，不像完整文件：%s" % base)
        try:
            with open(path, "rb") as f:
                head = f.read(8)
                f.seek(max(0, size - 2048))
                tail = f.read()
        except OSError as exc:
            raise AtomicError("VERIFY", "读不回写出来的 PDF：%s（%s）" % (base, exc))
        if not head.startswith(b"%PDF-"):
            raise AtomicError("VERIFY", "写出来的 PDF 没有 PDF 头：%s" % base)
        if b"%%EOF" not in tail:
            raise AtomicError("VERIFY", "写出来的 PDF 没有结束标记，可能是半截：%s" % base)
        return True

    if size <= 0:
        raise AtomicError("VERIFY", "写出来的文件是空的：%s" % base)
    return True


# ---------------------------------------------------------------- 替换

def replace_file(tmp, dst, backup=False):
    """把临时文件换到目标位置。调用前应已 verify 过。"""
    dst_abs = os.path.abspath(dst)
    parent = os.path.dirname(dst_abs)
    try:
        if parent:
            os.makedirs(parent, exist_ok=True)
        if backup and os.path.exists(dst_abs):
            try:
                shutil.copy2(dst_abs, dst_abs + ".bak")
            except OSError:
                pass                      # 备份失败不拦住主写入，配置类调用方自己再报
        os.replace(tmp, dst_abs)
    except PermissionError:
        raise AtomicError(
            "LOCKED", "输出文件正被占用：%s" % os.path.basename(dst_abs),
            "先关掉已经打开的这个文件（Word / WPS / 预览器），或让它自动另存一份。")
    except OSError as exc:
        raise AtomicError(
            "PERMISSION", "写入失败：%s（%s）" % (os.path.basename(dst_abs), exc),
            "输出目录可能只读或被占用，换一个目录试试。")
    return dst_abs


@contextlib.contextmanager
def atomic_output(dst, kind=None, backup=False):
    """上下文管理器：`with atomic_output(dst, "docx") as tmp: 往 tmp 里写`。

    正常退出 → 自检 → 原子替换；中途抛异常 → 删临时文件，目标不动。
    所以「目标文件存在」就等价于「这份成品是完整的」。
    """
    kind = kind or kind_of(dst)
    tmp = part_path(dst)
    _silent_remove(tmp)
    try:
        yield tmp
        verify(tmp, kind)
        replace_file(tmp, dst, backup=backup)
    finally:
        _silent_remove(tmp)           # 成功后 tmp 已被换走，这里删不到东西；失败时清场


def write_bytes(path, data, kind=KIND_RAW, backup=False):
    """原子写二进制内容（配置、JSON、清单一律走这里）。"""
    with atomic_output(path, kind, backup=backup) as tmp:
        with open(tmp, "wb") as f:
            f.write(data if data is not None else b"")
            f.flush()
            os.fsync(f.fileno())
    return os.path.abspath(path)


def write_text(path, text, encoding="utf-8", kind=KIND_RAW, backup=False):
    return write_bytes(path, (text or "").encode(encoding), kind, backup=backup)


# ---------------------------------------------------------------- 清理

def _silent_remove(path):
    try:
        if path and os.path.exists(path):
            os.remove(path)
    except OSError:
        pass


def cleanup_parts(dirs, hours=STALE_HOURS):
    """清掉超过 `hours` 小时的陈旧临时文件。返回被删掉的路径列表。

    启动时与「一键清理缓存」时各调一次。正在写的临时文件 mtime 是当下，
    不会被误删；被别的进程霸占删不掉的记进返回值之外，不抛异常。
    """
    cutoff = time.time() - max(0, hours) * 3600
    gone = []
    for d in dirs or ():
        if not d:
            continue
        try:
            names = os.listdir(d)
        except OSError:
            continue
        for name in names:
            if not is_part(name):
                continue
            p = os.path.join(d, name)
            try:
                if os.path.isfile(p) and os.path.getmtime(p) < cutoff:
                    os.remove(p)
                    gone.append(p)
            except OSError:
                continue
    return gone


def sweep(dirs, days=1):
    """按「天」清理，与 `gw_paths` 解耦：目录由调用方传进来，
    infra 层不反向依赖（分层守卫要的就是这条）。
    """
    return cleanup_parts(dirs, hours=max(0, days) * 24)
