# -*- coding: utf-8 -*-
"""格转缓存：`.doc/.rtf` 转出的 docx 按「路径 + mtime + 大小」缓存。

**为什么从引擎搬出来**：引擎的行数护栏（`test_layers` 的 520 行）不是洁癖，
是「引擎只管编排」这条边界的度量。O17 给缓存加上限与 TTL 之后，这段涨到近百行
（淘汰、连同临时目录回收、统计出口），继续留在引擎里会把编排逻辑挤到别处去。

**为什么缓存要连带目录**：每个缓存条目背后是一个 `gw-conv-` 临时目录，
只清字典不清目录等于只治理了内存、把磁盘漏了。所以淘汰、清空、TTL 到期
三条路径都必须走 `_drop_dir`。

**为什么要有 TTL**：跨天再开软件，上次的临时目录可能已被系统清理，
条目还留着就会命中一个不存在的路径。`ensure_docx` 里 `os.path.exists(got)`
已经兜住了功能，但条目本身也该走——否则上限名额被死条目占着。

依赖：`gw_docx`（转换实现）与 `gw_paths`（临时目录）。同层与 infra，符合分层。
"""

import os
import shutil
import tempfile
import time

from wengao.infra import gw_paths as P
from wengao.doc.gw_docx import convert_to_docx

NATIVE_EXTS = (".docx",)

# 上限 32 条；TTL 24 小时。两个都要，理由不同（见模块头）
CACHE_MAX = 32
CACHE_TTL = 24 * 3600

_cache = {}          # (绝对路径, mtime, size) -> 转好的 docx 路径
_order = []          # 插入顺序，淘汰最旧
_evictions = 0
_hits = 0
_misses = 0


def stats():
    """给诊断包与设置页看：条目数、命中、淘汰。不含任何文稿内容。"""
    return {"条目": len(_cache), "上限": CACHE_MAX, "TTL小时": CACHE_TTL // 3600,
            "命中": _hits, "未命中": _misses, "淘汰次数": _evictions}


def _drop_dir(path):
    """删掉某个转换结果所在的临时目录（它一定是 gw-conv- 独占目录）。

    只认自己建的两个前缀：万一路径被写坏成用户目录，这里绝不跟着删。
    """
    if not path:
        return
    try:
        d = os.path.dirname(os.path.abspath(path))
        name = os.path.basename(d)
        if name.startswith("gw-conv-") or name.startswith("gwconv_"):
            shutil.rmtree(d, ignore_errors=True)
    except Exception:
        pass


def _evict(now=None):
    """按 TTL 与上限淘汰。返回淘汰条数。"""
    global _evictions
    now = time.time() if now is None else now
    gone = 0
    for key in list(_order):
        try:
            _p, mtime, _size = key
        except Exception:
            _order.remove(key)
            continue
        if now - float(mtime or 0) > CACHE_TTL:
            _order.remove(key)
            _drop_dir(_cache.pop(key, None))
            gone += 1
    while len(_order) > CACHE_MAX:
        key = _order.pop(0)
        _drop_dir(_cache.pop(key, None))
        gone += 1
    if gone:
        _evictions += gone
    return gone


def clear(remove_dirs=True):
    """清空缓存。`remove_dirs` 时连临时目录一起删（O15 的清理也调它）。"""
    global _evictions
    n = len(_cache)
    for path in list(_cache.values()):
        if remove_dirs:
            _drop_dir(path)
    _cache.clear()
    del _order[:]
    if n:
        _evictions += 1
    return n


def ensure(src, log=print):
    """拿到 docx 路径：原生 docx 原样返回，其余转换后缓存。

    按「路径 + 修改时间 + 大小」判新旧，改一个字就重转；同一份稿子反复点结构页
    不会每次都开一遍 Word。
    """
    global _hits, _misses
    if os.path.splitext(src)[1].lower() in NATIVE_EXTS:
        return src
    try:
        key = (os.path.abspath(src), os.path.getmtime(src), os.path.getsize(src))
    except OSError:
        return src
    got = _cache.get(key)
    if got and os.path.exists(got):
        _hits += 1
        return got
    if got:                                    # 条目在但文件没了：删条目重来
        _cache.pop(key, None)
        try:
            _order.remove(key)
        except ValueError:
            pass
    _misses += 1
    _evict()
    tmp = tempfile.mkdtemp(prefix="gw-conv-", dir=P.temp_dir())
    got = convert_to_docx(src, tmp, log)
    _cache[key] = got
    _order.append(key)
    _evict()
    return got
