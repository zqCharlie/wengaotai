# -*- coding: utf-8 -*-
"""U06 验收（Batch10 10G）：下载速度 / 剩余时间的纯逻辑。

对应报告 U06.2 / U06.3：
- `DownloadRate` 采样窗口 3s、最小跨度 0.35s、停滞判定 2.0s（时间可注入）；
- `speed_text(bps)` / `eta_text(seconds)` 的边界文案；
- 不碰 Tk，全用注入时间做确定性断言。

跑法：py -3.12 tests\\test_download_rate.py
"""
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "src"))

from wengao.infra import gw_update as U       # noqa: E402

FAILS = []
OKS = 0


def ok(name, cond, detail=""):
    global OKS
    if cond:
        OKS += 1
        print("  ok   %s" % name)
    else:
        FAILS.append(name)
        print("  FAIL %s  %s" % (name, detail))


def eq(name, got, want):
    ok(name, got == want, "got=%r want=%r" % (got, want))


def near(name, got, want, tol=1e-6):
    ok(name, got is not None and abs(got - want) <= tol,
       "got=%r want=%r tol=%r" % (got, want, tol))


# ---------------------------------------------------------------- 文案纯函数
def test_speed_text():
    print("[1] speed_text 边界")
    eq("None → 空", U.speed_text(None), "")
    eq("0 → 0 KB/s", U.speed_text(0), "0 KB/s")
    eq("负数 → 0 KB/s", U.speed_text(-5), "0 KB/s")
    eq("512 B → 512 B/s", U.speed_text(512), "512 B/s")
    eq("1024 → 1 KB/s（进位到 KB）", U.speed_text(1024), "1 KB/s")
    eq("320 KB", U.speed_text(320 * 1024), "320 KB/s")
    eq("2.1 MB（1 位小数）", U.speed_text(2.1 * 1024 * 1024), "2.1 MB/s")
    eq("垃圾值 → 空", U.speed_text("abc"), "")


def test_eta_text():
    print("[2] eta_text 边界")
    eq("None → 空", U.eta_text(None), "")
    eq("0 → 不到 1 秒", U.eta_text(0), "不到 1 秒")
    eq("1 → 约 1 秒", U.eta_text(1), "约 1 秒")
    eq("59 → 约 59 秒", U.eta_text(59), "约 59 秒")
    eq("60 → 约 1 分 0 秒", U.eta_text(60), "约 1 分 0 秒")
    eq("61 → 约 1 分 1 秒", U.eta_text(61), "约 1 分 1 秒")
    eq("3599 → 约 59 分 59 秒", U.eta_text(3599), "约 59 分 59 秒")
    eq("3600 → 约 1 小时 0 分", U.eta_text(3600), "约 1 小时 0 分")
    eq("3661 → 约 1 小时 1 分", U.eta_text(3661), "约 1 小时 1 分")
    eq("负数按 0 处理", U.eta_text(-3), "不到 1 秒")


def test_pct_rate_text():
    print("[3] pct_text / rate_text 组合文案")
    eq("pct total>0", U.pct_text(14400 * 1024, 32 * 1024 * 1024),
       "43% · 14.1 MB / 32.0 MB")
    eq("pct done>=total → 只有总量", U.pct_text(32 * 1024 * 1024, 32 * 1024 * 1024),
       "100% · 32.0 MB")
    eq("pct total=0 → 只显示已下载", U.pct_text(14 * 1024 * 1024, 0),
       "已下载 14.0 MB")
    eq("pct 0/0", U.pct_text(0, 0), "已下载 0 B")
    # rate_text
    eq("rate None → 计算中", U.rate_text(None), U.RATE_CALC_TEXT)
    eq("rate 样本不足 → 计算中", U.rate_text({"speed_bps": None, "eta_s": None,
                                              "stalled": False, "total": 0,
                                              "done": 0}), U.RATE_CALC_TEXT)
    eq("rate 停滞", U.rate_text({"speed_bps": 0.0, "eta_s": None, "stalled": True,
                                 "total": 0, "done": 0}),
       "速度 0 KB/s · 正在等待网络响应")
    eq("rate 有速度有总数", U.rate_text({"speed_bps": 2.1 * 1024 * 1024, "eta_s": 8,
                                         "stalled": False,
                                         "total": 32 * 1024 * 1024,
                                         "done": 14 * 1024 * 1024}),
       "速度 2.1 MB/s · 剩余约 8 秒")
    eq("rate 无总数 → 只显示速度", U.rate_text({"speed_bps": 2.1 * 1024 * 1024,
                                                "eta_s": None, "stalled": False,
                                                "total": 0, "done": 1024}),
       "速度 2.1 MB/s")
    eq("rate 已下完不显示剩余", U.rate_text({"speed_bps": 2.1 * 1024 * 1024,
                                             "eta_s": 0, "stalled": False,
                                             "total": 1024, "done": 1024}),
       "速度 2.1 MB/s")
    eq("rate eta=0 但未下完 → 剩余不到 1 秒",
       U.rate_text({"speed_bps": 1024.0, "eta_s": 0, "stalled": False,
                    "total": 1024 * 1024, "done": 1024}),
       "速度 1 KB/s · 剩余不到 1 秒")


# ---------------------------------------------------------------- DownloadRate
def test_rate_basic():
    print("[4] DownloadRate 基本采样")
    r = U.DownloadRate()
    s = r.update(0, 32 * 1024 * 1024, now=0.0)
    eq("首样本速度未知", s["speed_bps"], None)
    eq("首样本 eta=None", s["eta_s"], None)
    eq("首样本不 stalled", s["stalled"], False)
    eq("快照带 total/done", (s["total"], s["done"]), (32 * 1024 * 1024, 0))

    s = r.update(1024 * 1024, 32 * 1024 * 1024, now=1.0)
    near("1s 下 1MB → 1 MB/s", s["speed_bps"], 1024 * 1024, tol=1.0)
    eq("eta ≈ 31 秒", s["eta_s"], 31)
    eq("未停滞", s["stalled"], False)


def test_rate_min_span():
    print("[5] 样本跨度 < 0.35s → speed=None")
    r = U.DownloadRate()
    r.update(0, 1024 * 1024, now=0.0)
    s = r.update(300000, 1024 * 1024, now=0.34)
    eq("0.34s 不够 → speed=None", s["speed_bps"], None)
    eq("eta=None", s["eta_s"], None)
    s = r.update(600000, 1024 * 1024, now=0.4)
    ok("0.4s 够 → 出速度", s["speed_bps"] is not None, s)


def test_rate_stall():
    print("[6] 停滞判定与恢复")
    r = U.DownloadRate()
    total = 8 * 1024 * 1024
    r.update(0, total, now=0.0)
    r.update(1024 * 1024, total, now=1.0)
    # 之后 2.5s 字节不动
    s = r.update(1024 * 1024, total, now=3.5)
    eq("2.5s 无增长 → stalled", s["stalled"], True)
    eq("停滞 speed=0", s["speed_bps"], 0.0)
    eq("停滞 eta=None", s["eta_s"], None)
    # 收到新字节立即恢复
    s = r.update(2 * 1024 * 1024, total, now=4.0)
    eq("收到新字节恢复", s["stalled"], False)
    ok("恢复后有速度", s["speed_bps"] is not None and s["speed_bps"] > 0, s)
    ok("恢复后有 eta", s["eta_s"] is not None and s["eta_s"] > 0, s)


def test_rate_total_zero():
    print("[7] total=0 / 完成 / 回退")
    r = U.DownloadRate()
    s = r.update(0, 0, now=0.0)
    r.update(1024 * 1024, 0, now=1.0)
    s = r.update(2 * 1024 * 1024, 0, now=2.0)
    ok("total=0 有速度", s["speed_bps"] and s["speed_bps"] > 0, s)
    eq("total=0 eta=None", s["eta_s"], None)
    eq("total=0 stalled=False", s["stalled"], False)

    # 完成
    r2 = U.DownloadRate()
    r2.update(0, 4 * 1024 * 1024, now=0.0)
    r2.update(4 * 1024 * 1024, 4 * 1024 * 1024, now=1.0)
    s = r2.update(4 * 1024 * 1024, 4 * 1024 * 1024, now=2.0)
    eq("完成 eta=0", s["eta_s"], 0)
    eq("完成不 stalled", s["stalled"], False)

    # done 回退
    r3 = U.DownloadRate()
    r3.update(0, 4 * 1024 * 1024, now=0.0)
    r3.update(2 * 1024 * 1024, 4 * 1024 * 1024, now=1.0)
    s = r3.update(1 * 1024 * 1024, 4 * 1024 * 1024, now=2.0)
    eq("回退 → speed=None", s["speed_bps"], None)
    eq("回退 → eta=None", s["eta_s"], None)
    ok("回退不抛异常且不出现负速度", s["speed_bps"] is None, s)


def test_rate_misc():
    print("[8] 重置 / 边界 / 不抛异常")
    r = U.DownloadRate()
    r.update(0, 1024, now=0.0)
    r.update(1024, 1024, now=1.0)
    r.reset()
    s = r.update(0, 1024, now=100.0)
    eq("reset 后当首样本", s["speed_bps"], None)
    eq("reset 后 eta=None", s["eta_s"], None)

    r2 = U.DownloadRate()
    r2.update(0, 0, now=0.0)
    s = r2.update(10, 0, now=1.0)
    ok("total=0 不除零", s["eta_s"] is None and not math.isnan(s["speed_bps"] or 0), s)

    # 异常入参不抛
    try:
        rr = U.DownloadRate()
        rr.update("x", "y", now=0.0)
        rr.update(None, None, now=1.0)
        ok("垃圾入参不抛", True)
    except Exception as ex:
        ok("垃圾入参不抛", False, repr(ex))


def test_rate_window():
    print("[9] 窗口滑动（3s）")
    r = U.DownloadRate(window=3.0)
    for t in range(0, 10):
        r.update(t * 1024 * 1024, 100 * 1024 * 1024, now=float(t))
    s = r.update(10 * 1024 * 1024, 100 * 1024 * 1024, now=10.0)
    # 窗口内首尾最多跨 3s → 速度约 1 MB/s（每 1s 增 1MB）
    near("窗口首尾速度 ≈ 1 MB/s", s["speed_bps"], 1024 * 1024, tol=1024 * 64)
    ok("窗口裁剪后至少留 2 个样本", len(r._samples) >= 2, r._samples)


def main():
    test_speed_text()
    test_eta_text()
    test_pct_rate_text()
    test_rate_basic()
    test_rate_min_span()
    test_rate_stall()
    test_rate_total_zero()
    test_rate_misc()
    test_rate_window()
    print()
    if FAILS:
        print("结果：失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        return 1
    print("全部通过（%d 项）" % OKS)
    return 0


if __name__ == "__main__":
    sys.exit(main())
