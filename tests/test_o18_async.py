# -*- coding: utf-8 -*-
"""O18 专项：长任务挪到后台、同一目标不重复跑、旧结果不覆盖新文件。

报告 9.6 O18 的验证要求是四条，这里逐条钉死：
① 校验多文件时界面仍能响应（用「提交后主线程立刻返回」来量化，
   不需要真起窗口——真起窗口的开发机验证放在第⑦节，有 Tk 就跑）；
② 连点两次只执行一次；
③ 校验期间文件被改，旧结果不覆盖（按指纹判 stale）；
④ 取消后线程退出，不会留回调去操作已销毁的控件。

跑法：cd tests && python test_o18_async.py
"""
import os
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))

from wengao.app import gw_taskrun as R       # noqa: E402

FAILS = []


def eq(name, got, want):
    ok = got == want
    print("  %s %s：%r" % ("✓" if ok else "✗", name, got))
    if not ok:
        FAILS.append("%s（得到 %r，应为 %r）" % (name, got, want))


def true(name, ok, extra=""):
    print("  %s %s%s" % ("✓" if ok else "✗", name, ("：" + extra) if extra else ""))
    if not ok:
        FAILS.append(name + (("（%s）" % extra) if extra else ""))


def tmpfile(text="x"):
    fd, p = tempfile.mkstemp(suffix=".txt")
    os.close(fd)
    with open(p, "w", encoding="utf-8") as f:
        f.write(text)
    return p


def main():
    print("一、主线程不被卡住：提交立刻返回，活儿在后台")
    r = R.Runner()
    t0 = time.time()
    tok = r.submit("slow", lambda: (time.sleep(0.4), "done")[1])
    submit_cost = time.time() - t0
    true("submit 立刻返回（<100ms，活儿没在主线程跑）", submit_cost < 0.1,
         "%.3fs" % submit_cost)
    eq("刚提交时状态是 running", tok.state, R.RUNNING)
    eq("此刻还在忙", r.busy_keys(), ["slow"])
    got = r.wait("slow", 10)
    eq("跑完了", got.state, R.DONE)
    eq("结果拿得到", got.result, "done")
    true("总耗时至少是一次任务的量", got.seconds >= 0.35, "%.2fs" % got.seconds)

    print("\n二、连点两次只执行一次（O18 验证②）")
    r = R.Runner()
    hits = {"n": 0}

    def job():
        hits["n"] += 1
        time.sleep(0.2)
        return hits["n"]
    a = r.submit("same", job)
    b = r.submit("same", job)
    c = r.submit("same", job)
    true("三次提交拿到同一个令牌", a is b is c)
    r.wait("same", 10)
    eq("实际只跑了 1 次", hits["n"], 1)
    # 跑完之后可以再提交（不是永久锁死）
    d = r.submit("same", job)
    true("上一轮结束后允许再跑", d is not a)
    r.wait("same", 10)
    eq("第二轮又跑了一次", hits["n"], 2)

    print("\n三、结果按文件指纹防旧盖新（O18 验证③）")
    r = R.Runner()
    p = tmpfile("第一版")
    stamp_seen = {"v": None}

    def slow_read():
        with open(p, "r", encoding="utf-8") as f:
            stamp_seen["v"] = f.read()
        time.sleep(0.3)                 # 模拟「读的时候用户把文件改了」
        return "旧内容的结果"
    tok = r.submit("doc", slow_read, stamp_path=p)
    time.sleep(0.15)
    with open(p, "w", encoding="utf-8") as f:
        f.write("第二版，改过了")        # 改文件 → size/mtime 都变
    got = r.wait("doc", 10)
    eq("任务本身跑完了", got.state, R.DONE)
    eq("但结果被标成 stale", got.stale, True)
    eq("读到的确实是旧内容", stamp_seen["v"], "第一版")

    # 没改文件时不该误判
    r2 = R.Runner()
    p2 = tmpfile("稳如泰山")
    tok2 = r2.submit("doc2", lambda: "ok", stamp_path=p2)
    got2 = r2.wait("doc2", 10)
    eq("文件没动时不算 stale", got2.stale, False)

    print("\n四、异常不许吞（否则界面永远停在「校验中 2/5」）")
    r = R.Runner()

    def boom():
        raise ValueError("故意炸")
    tok = r.submit("bad", boom)
    got = r.wait("bad", 10)
    eq("状态是 failed", got.state, R.FAILED)
    true("错误信息带异常类型", "ValueError" in got.error, got.error)
    true("留了 traceback 供排查", "Traceback" in (got.error_tb or ""))
    eq("失败后不再算忙", r.busy_keys(), [])

    print("\n五、取消：线程退出，句柄可查（O18 验证④）")
    r = R.Runner()
    stop = threading.Event()

    def long_job():
        for _ in range(100):
            if stop.is_set():
                return "被打断"
            time.sleep(0.02)
        return "跑完了"
    tok = r.submit("long", long_job)
    time.sleep(0.1)
    n = r.cancel("long")
    eq("取消了一个在跑的任务", n, 1)
    stop.set()
    got = r.wait("long", 10)
    true("最终状态是 cancelled 或 done（都不算崩）",
         got.state in (R.CANCELLED, R.DONE), got.state)
    true("线程已退出（不再算忙）", "long" not in r.busy_keys())
    true("取消标记留在令牌上", got.cancelled is True)

    # 取消全部
    r = R.Runner()
    ev = threading.Event()
    for i in range(3):
        r.submit("k%d" % i, lambda: (ev.wait(2), "x")[1])
    time.sleep(0.1)
    eq("取消全部返回在跑的数量", r.cancel(), 3)
    ev.set()
    true("三个都能收住", r.wait_all(10))

    print("\n六、on_done 回调在工作线程里跑，不许抛进主流程")
    r = R.Runner()
    seen = {}

    def cb(tok):
        seen["state"] = tok.state
        seen["result"] = tok.result
        raise RuntimeError("回调自己炸了也不该影响任务")   # 故意
    tok = r.submit("cb", lambda: 42, on_done=cb)
    got = r.wait("cb", 10)
    eq("任务本身照样算成功", got.state, R.DONE)
    eq("回调确实被调到了", seen.get("result"), 42)

    print("\n七、真窗口：校验时界面还能动（有 Tk 才跑）")
    try:
        import tkinter as tk
        got_tk = True
    except Exception as exc:
        got_tk = False
        print("  · 本机没有 tkinter，跳过：%s" % exc)
    if got_tk:
        r = R.Runner()
        root = tk.Tk()
        root.withdraw()
        ticks = {"n": 0}

        def tick():
            ticks["n"] += 1
            if ticks["n"] < 40:
                root.after(10, tick)
        tok = r.submit("ui", lambda: (time.sleep(0.3), "ok")[1])
        root.after(10, tick)
        # 一边等后台任务，一边让 Tk 主循环跑：这就是「界面没冻住」的实证
        deadline = time.time() + 3
        while time.time() < deadline and (r.busy_keys() or ticks["n"] < 20):
            root.update()
            time.sleep(0.005)
        true("后台跑任务期间 Tk 主循环仍在转（没冻住）", ticks["n"] >= 20,
             "转 tick 了 %d 次" % ticks["n"])
        eq("任务同时完成了", r.wait("ui", 5).state, R.DONE)
        root.destroy()

    print("\n八、界面接线检查：校验入口不再在主线程直接读文档")
    src = open(os.path.join(ROOT, "src", "main.py"), encoding="utf-8").read()
    true("_check_one 走后台任务器", "self.tasks.submit(" in src)
    true("有 check 的轮询收尾", "_poll_check" in src and "def _poll_check" in src)
    true("批量校验也走后台", "def _poll_pick" in src)
    true("重复点击有提示", "正在校验" in src or "还在校验" in src)
    # 硬约束：_check_one 函数体里不许再出现同步调用
    i = src.find("def _check_one(")
    j = src.find("\n    def ", i + 10)
    body = src[i:j] if i >= 0 and j > i else ""
    true("_check_one 里没有裸的 C.check_docx(...) 同步调用",
         "C.check_docx(target, cfg=cfg" not in body.replace("lambda: C.check_docx", ""),
         body.count("C.check_docx") and "lambda 内联" or "")

    print("\n" + ("结果：全部通过" if not FAILS else "结果：失败 %d 项：" % len(FAILS)))
    for x in FAILS:
        print("  ✗ " + x)
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
