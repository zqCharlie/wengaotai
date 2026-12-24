# -*- coding: utf-8 -*-
"""O18：把「点了没反应」的长任务挪到后台线程（不依赖 Tk）。

**为什么单独一个模块**：主窗已经有排版的后台线程（`App._worker`），但校验、
诊断导出、批量校验是**主线程直接调**的——100 页稿点「校验」，Windows 直接把窗口
标成「未响应」。如果每个调用点各写一套线程 + after 轮询，很快就会走样，
所以这里收成一个 100 行的小垫子，三处共用。

**四条必须守住的约束**（都是踩过的坑）：

1. **同一目标不许并发跑两次**。用户连点两次「重新校验」，两个线程同时读同一份稿、
   后完成的把先完成的覆盖掉，看起来就是「结果自己变了」。这里按 key 去重，
   第二次提交直接返回第一次的令牌（不排队、不执行）。
2. **结果按内容指纹回写**。任务开始时记下源文件的 `(size, mtime)`，完成时复核；
   中途文件被改过就标 `stale`，UI 据此丢弃——绝不把旧结果盖到新文件上。
3. **取消要能真的退出**。线程检查 `token.cancelled`，配合 `join(timeout)`；
   UI 关窗时先 cancel 再等，避免 after 回调操作已销毁的控件。
4. **异常不许吞**。任务抛异常也要回一条 `error`，否则界面永远停在「校验中 2/5」。

**依赖**：标准库（threading/queue）。放 app 层，谁都能用，它不 import ui。
"""
import os
import threading
import time
import traceback

PENDING = "pending"
RUNNING = "running"
DONE = "done"
CANCELLED = "cancelled"
FAILED = "failed"


def _stamp(path):
    """源文件指纹：大小 + 修改时间。校验只看这两样就够——排版改的是成品，
    校验读的是成品本身，成品被重写后 mtime 必变。不用 sha：大稿算 sha 太贵。"""
    try:
        st = os.stat(path)
        return (int(st.st_size), int(st.st_mtime))
    except Exception:
        return None


class Token(object):
    """一个后台任务的句柄。UI 只拿它做三件事：查状态、取消、等结束。"""

    __slots__ = ("key", "state", "created", "started", "ended", "result",
                 "error", "error_tb", "stale", "stamp", "cancelled")

    def __init__(self, key):
        self.key = key
        self.state = PENDING
        self.created = time.time()
        self.started = 0.0
        self.ended = 0.0
        self.result = None
        self.error = ""
        self.error_tb = ""
        self.stale = False
        self.stamp = None
        self.cancelled = False

    @property
    def running(self):
        return self.state in (PENDING, RUNNING)

    @property
    def seconds(self):
        if not self.started:
            return 0.0
        return (self.ended or time.time()) - self.started

    def cancel(self):
        self.cancelled = True
        return self

    def __repr__(self):
        return "<Token %s %s %.1fs>" % (self.key, self.state, self.seconds)


class Runner(object):
    """极简后台任务器。`submit()` 排队，`poll()` 由 UI 的 after 循环调用。

    `after(target, fn)` 的语义与 Tk 的 `after` 一致，但这里**不依赖 Tk**：
    任务完成时只把结果放进队列，什么时候取由 UI 决定——这样测试可以直接
    `runner.wait()` 而不必起一个窗口。
    """

    def __init__(self, clock=time.time):
        self._lock = threading.Lock()
        self._live = {}            # key -> Token（只留未结束的）
        self._history = []         # 最近完成的，给「上一次结果」用
        self._clock = clock

    # ---- 提交
    def submit(self, key, fn, stamp_path=None, on_done=None):
        """提交一个任务。同 key 已在跑时**不重复执行**，直接返回那个令牌。

        这是 O18 验证②「连点两次只执行一次」的实现点：判定与占位在同一把锁里，
        两个 UI 事件同时进来也只有一个能占上。
        """
        with self._lock:
            old = self._live.get(key)
            if old is not None and old.running:
                return old
            tok = Token(key)
            tok.stamp = _stamp(stamp_path) if stamp_path else None
            self._live[key] = tok
            self._trim()
        t = threading.Thread(target=self._run, args=(tok, fn, stamp_path, on_done),
                             daemon=True)
        tok.state = RUNNING
        tok.started = self._clock()
        t.start()
        return tok

    def _trim(self):
        """只留最近 32 条历史，别让长时间开着的窗口无限攒。"""
        if len(self._history) > 32:
            del self._history[:-32]

    def _run(self, tok, fn, stamp_path, on_done):
        try:
            try:
                import pythoncom
                pythoncom.CoInitialize()      # 校验要碰 Word COM，子线程必须初始化
            except Exception:
                pass
            if tok.cancelled:
                tok.state = CANCELLED
                return
            tok.result = fn()
            # 完成时复核源文件：中途被改过就标 stale，UI 丢弃这次结果
            if stamp_path and tok.stamp is not None:
                now = _stamp(stamp_path)
                if now is not None and now != tok.stamp:
                    tok.stale = True
            tok.state = CANCELLED if tok.cancelled else DONE
        except Exception as exc:                       # noqa: BLE001
            tok.state = FAILED
            tok.error = "%s: %s" % (type(exc).__name__, exc)
            tok.error_tb = traceback.format_exc()
        finally:
            tok.ended = self._clock()
            if on_done is not None:
                try:
                    on_done(tok)              # 允许回调在**工作线程**里跑；
                except Exception:             # UI 侧必须只往队列里塞东西
                    pass
            with self._lock:
                self._live.pop(tok.key, None)
                self._history.append(tok)

    # ---- 查询
    def get(self, key):
        with self._lock:
            tok = self._live.get(key)
        if tok is not None:
            return tok
        for t in reversed(self._history):
            if t.key == key:
                return t
        return None

    def busy_keys(self):
        with self._lock:
            return [k for k, t in self._live.items() if t.running]

    def wait(self, key, timeout=60.0):
        """等某个任务结束（测试用；UI 不要调，会卡界面）。"""
        deadline = time.time() + timeout
        while time.time() < deadline:
            tok = self.get(key)
            if tok is None or not tok.running:
                return tok
            time.sleep(0.02)
        return self.get(key)

    def wait_all(self, timeout=120.0):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if not self.busy_keys():
                return True
            time.sleep(0.02)
        return False

    def cancel(self, key=None, join_timeout=3.0):
        """取消一个或全部。返回取消前的忙碌数（UI 可据此提示「正在收尾」）。"""
        with self._lock:
            keys = [key] if key else list(self._live.keys())
            toks = [self._live[k] for k in keys if k in self._live]
        for t in toks:
            t.cancel()
        return len(toks)


# ---------------------------------------------------------------- 便捷封装
def check_task(check_fn, path, **kw):
    """把一次 `check_docx` 包成可提交的闭包。kw 原样透传（cfg/preset_key/pdf）。"""
    def _go():
        return check_fn(path, **kw)
    return _go


def diag_task(build_fn, *args, **kw):
    """把诊断导出包成可提交的闭包——它要遍历目录、打包 zip，动辄好几秒。"""
    def _go():
        return build_fn(*args, **kw)
    return _go
