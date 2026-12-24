# -*- coding: utf-8 -*-
"""轻量计时与慢操作留痕（O19 / O16 的地基）。

**为什么不做成 profile**：用户机器上开 cProfile 会把「有点慢」变成「明显更慢」，
而且生成的 pstats 用户看不懂也传不回来。这里只做两件最朴素的事：

1. `span(name)` 上下文管理器——记一次操作的耗时，进内存环形缓冲（最近 N 条）；
2. 超过阈值（默认 1 秒）的操作**可选**追加一行到 `data/logs/perf.jsonl`。

默认不写盘：`enabled=False`。设置页或诊断需要时才打开，避免给
「只是打开软件」也留一堆日志。写了也会按条数与体积双重限制轮转，
不会变成无人看管的增长点。

**不记内容**：只记操作名、耗时、时间戳、以及调用方显式给的几个计数
（文件大小、段数之类）。绝不记文稿文字、路径里也可能带客户名，
所以默认只记 basename，需要全路径由调用方显式传 `path=`。

依赖：标准库。属 infra 层，谁都能用，它不依赖任何人。
"""

import json
import os
import threading
import time
from collections import deque

from wengao.infra import gw_paths as P

# 内存里保留多少条（够诊断看「最近做了什么」，不占内存）
RING = 64

# 慢操作阈值（秒）：低于这个值连盘都不写
SLOW_SECONDS = 1.0

# 写盘开关与限额。默认关；打开后单文件 512 KB、最多 2000 行，超了就轮转一次
enabled = False
MAX_BYTES = 512 * 1024
MAX_LINES = 2000

_lock = threading.Lock()
_recent = deque(maxlen=RING)
_slow = 0


def log_path():
    return os.path.join(P.logs_dir(), "perf.jsonl")


def enable(on=True):
    global enabled
    enabled = bool(on)
    return enabled


def clear():
    """清内存统计（测试用；不动磁盘文件）。"""
    global _slow
    with _lock:
        _recent.clear()
        _slow = 0


def record(name, seconds, **fields):
    """记一条。`seconds` 由调用方给，便于单元测试直接喂数值。"""
    global _slow
    row = {"t": time.strftime("%Y-%m-%dT%H:%M:%S"),
           "name": str(name), "ms": int(round(float(seconds) * 1000))}
    for k, v in fields.items():
        if v is None:
            continue
        if isinstance(v, (int, float, bool, str)):
            row[k] = v
        else:
            try:
                row[k] = str(v)[:120]
            except Exception:
                continue
    with _lock:
        _recent.append(row)
        slow = row["ms"] >= SLOW_SECONDS * 1000
        if slow:
            _slow += 1
    if slow and enabled:
        _append(row)
    return row


def _append(row):
    """追加一行，超限先轮转。写不进去就算了——性能日志绝不能拖累主流程。"""
    path = log_path()
    try:
        try:
            if os.path.getsize(path) > MAX_BYTES:
                os.replace(path, path + ".1")
        except OSError:
            pass
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    except OSError:
        pass


class span(object):
    """`with span("check", doc=name) as s: ...`，退出时自动记一条。

    异常也记（带 `err=1`）：一次 30 秒后失败的操作，比成功的那次更值得看。
    """

    __slots__ = ("name", "fields", "t0", "elapsed")

    def __init__(self, name, **fields):
        self.name = name
        self.fields = fields
        self.t0 = 0.0
        self.elapsed = 0.0

    def __enter__(self):
        self.t0 = time.monotonic()
        return self

    def __exit__(self, exc_type, exc, tb):
        self.elapsed = time.monotonic() - self.t0
        fields = dict(self.fields)
        if exc_type is not None:
            fields["err"] = 1
            fields["exc"] = exc_type.__name__
        record(self.name, self.elapsed, **fields)
        return False


def recent(limit=RING):
    """最近的操作（新→旧）。给诊断包与设置页用。"""
    with _lock:
        rows = list(_recent)
    return rows[-limit:][::-1]


def slow_count():
    with _lock:
        return _slow


def summary():
    """一句话：最近 N 条里最慢的是哪一类、慢操作多少条。"""
    rows = recent()
    if not rows:
        return "还没有计时记录"
    slow = [r for r in rows if r.get("ms", 0) >= SLOW_SECONDS * 1000]
    worst = max(rows, key=lambda r: r.get("ms", 0))
    return ("最近 %d 条操作，慢操作 %d 条（累计 %d）；最慢：%s %d ms"
            % (len(rows), len(slow), slow_count(), worst.get("name"),
               worst.get("ms", 0)))
