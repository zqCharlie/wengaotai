# -*- coding: utf-8 -*-
"""O16 专项：性能基线文件与预算判定本身必须可信。

基准脚本最怕「跑起来很漂亮但结论没意义」，所以这里不量真实耗时（真实耗时由
`bench_core.py` 采集、写进 `report_perf.json`），只钉死四件容易腐坏的事：

1. 预算/基线文件在仓库里，schema 能被脚本读，且**基线里不许手写数字**；
2. 判定逻辑：+15% 不响、+25% 警告、+35% 阻断（报告 9.6 的 20%/30% 口径）；
3. 环境不一致时一律弃权——绝不拿别人机器的绝对值卡人；
4. 超线性判据按段数归一化，不按页数（页数会随规则变化，不是工作量口径）。

第 5 节真跑一次「注入 0.5s 睡眠」的画面：把基准函数换成慢版本，
看它是不是真被标红——报告 9.6 验证②要求的就是这个。

跑法：cd tests && python test_o16_perf.py
"""
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import bench_core as B       # noqa: E402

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


def row(median, name="x", **kw):
    d = {"name": name, "median": median, "p95": median}
    d.update(kw)
    return d


def rep_keys_of(path):
    """读报告，返回 (有交代的 case key 集合, 原样 cases 字典)；读不到返回 (None, {})。

    「有交代」= 采到了，或明确记了 skipped。冷启动不在 cases 里，单独算一项。
    """
    empty = (None, {})
    if not os.path.isfile(path):
        return empty
    try:
        with open(path, "r", encoding="utf-8") as f:
            rep = json.load(f)
    except Exception:
        return empty
    cases = rep.get("cases") or {}
    got = set(cases.keys())
    if rep.get("cold_start_to_window"):
        got.add("cold_start_to_window")
    return got, cases


def main():
    print("一、预算文件在仓库里，且能被脚本读懂")
    true("perf_budget.json 存在", os.path.isfile(B.BUDGET_FILE))
    doc = B.load_budget()
    bud = doc.get("budget") or {}
    eq("有 warn_ratio", bud.get("warn_ratio"), 1.20)
    eq("有 block_ratio", bud.get("block_ratio"), 1.30)
    eq("有噪声阈值", bud.get("noise_ratio"), 1.10)
    eq("有超线性上限", bud.get("scaling_max_ratio"), 1.35)
    keys = [c["key"] for c in doc.get("cases", [])]
    for want in ("cold_start_to_window", "open_dialog", "check_small", "check_200p",
                 "format_small", "format_200p", "preview_first_page", "export_pdf"):
        true("覆盖报告要求的场景 %s" % want, want in keys)
    eq("场景不重复", len(keys), len(set(keys)))

    print("\n一之二、登记过的场景必须在报告里有着落（采到了，或明写跳过原因）")
    # 上一版的真事：`open_dialog` 在 perf_budget.json 里登记着，build_bench 却
    # 压根没实现。上面那条断言查的是**预算文件的 keys**，于是照样全绿——
    # 报告里永远少一项，谁也没发现。断言查错了对象，比没断言更糟：
    # 它给了一种"已经覆盖了"的错觉。
    reported, rep_cases = rep_keys_of(B.REPORT_FILE)
    if reported is None:
        print("  · 没有 report_perf.json，本节跳过")
    else:
        missing = [k for k in keys if k not in reported]
        eq("报告里每一项登记过的场景都有交代（采到 / 跳过都算）", missing, [])
        # 跳过的必须写清为什么，不许只写 skipped=True
        for k, v in rep_cases.items():
            if v.get("skipped"):
                true("%s 跳过时写了原因" % k, bool(v.get("skip_reason")), str(v))

    print("\n二、基线是「采集出来的」，不是手写的")
    base = doc.get("baseline") or {}
    cases = base.get("cases") or {}
    if not cases:
        print("  · 基线还没采集（先跑 bench_core.py --force-baseline），本节跳过")
    else:
        true("基线带创建时间", bool(base.get("created")), str(base.get("created")))
        true("基线带机器指纹（否则跨机比毫无意义）", bool(base.get("machine")))
        true("机器指纹里有字体环境", "字体环境" in (base.get("machine") or {}))
        eq("基线项数 = report_perf 的 case 数（不许多也不许少）",
           sorted(cases.keys()), sorted(c["key"] for c in doc["cases"]
                                        if c["key"] in cases))
        bad = [k for k, v in cases.items()
               if not isinstance(v.get("median"), (int, float)) or v.get("median") <= 0]
        eq("每项都有正的实测中位数", bad, [])
        true("说明段写清「禁止手改」", "禁止手改" in (base.get("_说明") or ""))

    print("\n三、判定口径：20% 警告、30% 阻断（报告 9.6 建议值）")
    baseline = {"cases": {"k": {"median": 1.0, "p95": 1.0, "min": 1.0}}}
    for mult, want in ((1.00, "ok"), (1.15, "ok"), (1.19, "ok"),
                       (1.21, "warn"), (1.29, "warn"), (1.31, "block"), (2.0, "block")):
        got = B.compare_to_baseline({"k": row(round(1.0 * mult, 4))}, baseline, bud)
        eq("基线 1.0s、本次 %.2fs" % mult, got[0][2], want)
    true("默认按中位数判", "按中位数判" in got[0][3], got[0][3])

    print("\n三·补、抗噪：波动大的项退化到最小值判")
    # 中位数回退 23%（本该 warn），但最小值没变——那是外部干扰，不该报警
    noisy = {"k": row(1.23, noisy=True, min=1.00)}
    got = B.compare_to_baseline(noisy, baseline, bud)
    eq("中位涨 23% 但最小值持平 → 不报警", got[0][2], "ok")
    true("说明里讲清是按最小值判的", "按最小值判" in got[0][3], got[0][3])
    # 最小值真的涨了 35%，那才是真回退
    real = {"k": row(1.30, noisy=True, min=1.35)}
    got = B.compare_to_baseline(real, baseline, bud)
    eq("最小值涨 35% → 阻断（不被「波动」挡掉）", got[0][2], "block")
    # 波动不大时仍走中位数，不被最小值放宽
    calm = {"k": row(1.40, noisy=False, min=1.00)}
    eq("波动不大时按中位数判（涨 40% → block）",
       B.compare_to_baseline(calm, baseline, bud)[0][2], "block")
    eq("基线没有 min 时退回中位数",
       B.compare_to_baseline({"k": row(1.40, noisy=True, min=1.00)},
                             {"cases": {"k": {"median": 1.0}}}, bud)[0][2], "block")

    print("\n三·再补、微小耗时看绝对差，不看倍数")
    # 0.051s → 0.129s 是 ×2.53，但只多了 78ms，谁都没感觉，不许阻断
    tiny = {"cases": {"k": {"median": 0.051, "min": 0.051}}}
    got = B.compare_to_baseline({"k": row(0.129, min=0.129)}, tiny, bud)
    eq("51ms → 129ms（+78ms）不阻断", got[0][2], "ok")
    true("说明里给出绝对差", "+0.078s" in got[0][3], got[0][3])
    # 但 51ms → 300ms（+249ms）就该阻断
    got = B.compare_to_baseline({"k": row(0.300, min=0.300)}, tiny, bud)
    eq("51ms → 300ms（+249ms）判阻断", got[0][2], "block")
    # 大耗时项仍按倍数：绝对差再大也不该因为「+0.5s」放过 20% 回退
    big_base = {"cases": {"k": {"median": 10.0, "min": 10.0}}}
    got = B.compare_to_baseline({"k": row(13.0, min=13.0)}, big_base, bud)
    eq("10s → 13s 按倍数判 block（绝对差 3s 不参与）", got[0][2], "block")
    true("大耗时项的说明里没有绝对差", "+3.000s" not in got[0][3], got[0][3])

    print("\n四、环境不一致 / 缺基线 / 跳过项的处理")
    got = B.compare_to_baseline({"nope": row(9.9)}, {"cases": {}}, bud)
    eq("基线里没有的项判 no_base（而不是通过）", got[0][2], "no_base")
    got = B.compare_to_baseline(
        {"k": {"name": "k", "skipped": True, "skip_reason": "无 Word"}}, baseline, bud)
    eq("跳过项判 skip（不算失败也不算通过）", got[0][2], "skip")
    true("跳过原因原样带出", got[0][3] == "无 Word", got[0][3])

    print("\n五、注入回退：真被标红（报告 9.6 验证②）")
    # 不碰真实基线：造一份假基线，把「慢 0.5 秒」的采集结果塞进去比。
    fake_base = {"cases": {"format_small": {"median": 0.60, "p95": 0.62}}}
    slow = {"format_small": row(1.10)}          # 0.60 → 1.10，回退 83%
    got = B.compare_to_baseline(slow, fake_base, bud)
    eq("回退 83% 判 block", got[0][2], "block")
    true("说明里写明倍数与两端数值",
         "×1.83" in got[0][3] and "0.600s" in got[0][3] and "1.100s" in got[0][3],
         got[0][3])
    # 同一个采集结果，基线换成 1.05 时只算轻微波动，不该红
    near = {"cases": {"format_small": {"median": 1.05, "p95": 1.08}}}
    eq("只慢 4.8% 判 ok", B.compare_to_baseline(slow, near, bud)[0][2], "ok")

    print("\n六、超线性判据按字数归一化（不是页数、也不是段数）")
    cur = {
        "format_small": {"name": "小", "median": 0.6, "meta": {"chars": 462}},
        "format_200p": {"name": "大", "median": 4.8, "meta": {"chars": 71741}},
    }
    scal = B.check_scaling(cur, bud)
    # 字数 ×155，耗时 ×8 → 归一化 0.05，线性以内（小稿的固定开销占大头）
    eq("耗时增幅远小于字数增幅 → 线性以内", scal["verdict"], "ok")
    eq("耗时比算对", scal["耗时比"], 8.0)
    true("归一化 = 耗时比 ÷ 字数比", abs(scal["归一化后"] - 8.0 / (71741 / 462.0)) < 1e-3,
         str(scal["归一化后"]))
    true("说明里写的是字数不是段数", "字数" in scal["说明"], scal["说明"])

    cur_slow = {
        "format_small": {"name": "小", "median": 0.6, "meta": {"chars": 100}},
        "format_200p": {"name": "大", "median": 9.0, "meta": {"chars": 1000}},
    }
    scal = B.check_scaling(cur_slow, bud)
    # 字数 ×10，耗时 ×15 → 归一化 1.5 > 1.35，判超线性
    eq("字数 ×10 而耗时 ×15 判超线性", scal["verdict"], "block")
    true("超线性说明给出口径", "归一化后" in scal["说明"], scal["说明"])

    cur_ok = {
        "format_small": {"name": "小", "median": 0.6, "meta": {"chars": 100}},
        "format_200p": {"name": "大", "median": 7.2, "meta": {"chars": 1000}},
    }
    eq("字数 ×10 而耗时 ×12 仍在线性内（1.2 ≤ 1.35）",
       B.check_scaling(cur_ok, bud)["verdict"], "ok")

    eq("缺一项时不判（返回 None，不能靠猜）",
       B.check_scaling({"format_small": cur["format_small"]}, bud), None)

    print("\n七、热身：首次的冷缓存不许污染中位数")
    calls = {"n": 0}

    def fake():
        calls["n"] += 1
        return 5.0 if calls["n"] == 1 else 1.0     # 第一次 5s，之后 1s
    rows, errs, warm = B.sample(fake, 3, warmup=True)
    eq("热身那一次单独返回", warm, 5.0)
    eq("计时样本只有 3 次", len(rows), 3)
    eq("中位数不受冷缓存影响", round(B._pct(rows, 0.5), 3), 1.0)
    calls["n"] = 0
    rows2, _, warm2 = B.sample(fake, 3, warmup=False)
    eq("关掉热身时冷的那次会混进样本", round(B._pct(rows2, 0.5), 3), 1.0)
    eq("关掉热身时没有单独的热身值", warm2, None)
    true("5 次里有 1 次是冷的（说明热身确实起作用）", 5.0 in (warm,) and 5.0 not in rows)

    print("\n七、报告结构（report_perf.json 是发布证据，字段必须齐）")
    if not os.path.isfile(B.REPORT_FILE):
        print("  · 还没跑过 bench_core.py，本节跳过")
    else:
        with open(B.REPORT_FILE, "r", encoding="utf-8") as f:
            rep = json.load(f)
        eq("schema 标识", rep.get("schema"), "gw_perf_v1")
        for k in ("created", "machine", "budget", "cases", "compare", "verdict",
                  "peak_mem_mb", "total_seconds", "same_env_as_baseline",
                  "free_mem_mb_min", "mem_floor_mb"):
            true("报告有 %s" % k, k in rep)
        # 峰值内存以前在这台机器上恒为 None：ctypes 按 int 收 HANDLE 被截断，
        # API 静默返回 0。环境读数错了不会让门禁变红，只会让所有结论失去前提。
        true("peak_mem_mb 真的读到了数（不是 None）",
             isinstance(rep.get("peak_mem_mb"), (int, float)),
             repr(rep.get("peak_mem_mb")))
        true("mem_floor_mb 与实际预算一致",
             rep.get("mem_floor_mb") == rep.get("budget", {}).get("mem_floor_mb"),
             "%r vs %r" % (rep.get("mem_floor_mb"),
                           rep.get("budget", {}).get("mem_floor_mb")))
        true("verdict 是三个合法值之一",
             rep.get("verdict") in ("pass", "warn", "fail"), rep.get("verdict"))
        m = rep.get("machine") or {}
        for k in ("平台", "核数", "Python", "字体环境", "Office"):
            true("机器段有 %s" % k, k in m)
        true("机器段不带明文主机名",
             all(k != "主机名" for k in m), str(list(m.keys())))
        cases = rep.get("cases") or {}
        for key, v in cases.items():
            if v.get("skipped"):
                true("%s 跳过时写了原因" % key, bool(v.get("skip_reason")))
                continue
            true("%s 有中位数与 P95" % key,
                 isinstance(v.get("median"), (int, float)) and "p95" in v)
            true("%s 留了原始样本（能复核）" % key, bool(v.get("samples")))

    print("\n七之二、冒烟跑不许覆盖发布证据（跑一次回归就把证据弄没了）")
    # 真事：`跑回归.ps1` 里的冒烟是 `--quick --only check_small,format_small
    # --no-startup`，只跑 2 项、每项 1 次。原来它也写 report_perf.json，
    # 于是「验一次性能」= 把 8 项的完整证据覆盖成 2 行的残报告，还没人看得出来。
    eq("全量跑 → 写发布证据", B.report_path("", False), B.REPORT_FILE)
    smoke = B.report_path("", True)
    true("局部跑 → 另存，不碰发布证据", smoke != B.REPORT_FILE, smoke)
    true("另存的名字能看出是冒烟", "smoke" in os.path.basename(smoke), smoke)
    eq("显式 --json 永远优先", B.report_path("X:/tmp/a.json", True), "X:/tmp/a.json")
    eq("显式 --json 在全量跑时也优先", B.report_path("X:/tmp/b.json", False),
       "X:/tmp/b.json")
    # 防止有人改回「一条路径写到底」：真跑一次冒烟，看发布证据的指纹变没变
    st0 = os.stat(B.REPORT_FILE).st_mtime if os.path.isfile(B.REPORT_FILE) else None
    if st0 is not None:
        print("  · 发布证据当前 mtime=%s，本轮断言只做路径判定，不真跑冒烟"
              % int(st0))

    print("\n八、不采信波动：同环境连跑两次差太远的项要标记")
    # 这条不需要真跑：直接看 sample() 的波动标记口径是否可达
    src = open(os.path.join(HERE, "bench_core.py"), encoding="utf-8").read()
    true("采集处比对了最大/最小差值", "noise_ratio" in src and "noisy" in src)

    print("\n九、机器负载校准：整机忙的时候不许把小稿判成回退")
    # 校准探针本身：连跑两次应该落在同一量级（不是硬要求 5% 内，别把噪声当契约）
    p1 = B._calibrate(3)
    p2 = B._calibrate(3)
    true("探针耗时在几十~几百毫秒量级（短了被抖动吃掉，长了一轮太慢）",
         0.02 < p1 < 2.0, "%.4fs / %.4fs" % (p1, p2))
    true("探针两次相差不到 3 倍（否则它自己就不稳定，没法当尺子）",
         max(p1, p2) / max(min(p1, p2), 1e-9) < 3.0,
         "%.4fs / %.4fs" % (p1, p2))

    # 折算逻辑：本轮机器忙 1.5 倍，所有项实测都慢 1.5 倍 → 折算后应当全部持平
    base_with_calib = {"cases": {"k": {"median": 1.0, "min": 1.0}},
                       "calib": {"seconds": 0.10}}
    loaded = {"_calib": 1.5, "k": row(1.5, min=1.5)}     # 实测慢了 50%
    got = B.compare_to_baseline(loaded, base_with_calib, bud)
    eq("机器忙 1.5 倍、耗时也慢 1.5 倍 → 判 ok 而非回退", got[0][2], "ok")
    true("说明里标明已折算", "已按机器负载" in got[0][3], got[0][3])
    # 机器忙 1.5 倍，但只慢了 1.5 倍以外的部分才是真回退
    real_bad = {"_calib": 1.5, "k": row(2.4, min=2.4)}   # 2.4/1.5 = 1.6 倍真实回退
    got = B.compare_to_baseline(real_bad, base_with_calib, bud)
    eq("折算后仍慢 60% → block（真回退不会被折算掩盖）", got[0][2], "block")
    # 老基线没记探针时不许折算，退回原口径
    old_base = {"cases": {"k": {"median": 1.0, "min": 1.0}}}
    got = B.compare_to_baseline({"_calib": 1.5, "k": row(1.5, min=1.5)}, old_base, bud)
    eq("基线无探针时不做折算（慢 50% 就该 block）", got[0][2], "block")
    eq("_calib 这种下划线键不进对比结果",
       [x[0] for x in B.compare_to_baseline({"_calib": 1.0}, old_base, bud)], [])

    # ---- 探针只往「变慢」方向折，不往「变快」方向折
    # 真事：某轮探针 0.0614s、基线 0.1292s，倍数 ×0.47。原来照着 ÷0.47 放大，
    # 把实测 3.89s 的 200 页校验算成 8.19s，判成三处 ×1.4~1.6 回退并打了红叉，
    # 而代码一行没改、真实耗时比基线还快。Windows 的 CPU 频率会跳档，
    # 探针量的是「此刻主频」，拿来放大就是凭空造回退。
    fast = {"_calib": 0.47, "k": row(0.89, min=0.89)}   # 机器快了近一倍
    got = B.compare_to_baseline(fast, base_with_calib, bud)
    eq("机器更快（×0.47）不折算 → 按实测 0.89 判 ok", got[0][2], "ok")
    true("机器更快时不写「已折算」", "已按机器负载" not in got[0][3], got[0][3])
    eq("机器更快时说明里的数值就是实测量", "0.890" in got[0][3], True)
    # 封顶：探针读数异常大到离谱时，折算倍数封在 2.0，不许无限放大
    wild = {"_calib": 10.0, "k": row(2.5, min=2.5)}      # 2.5/2.0 = 1.25 → warn
    got = B.compare_to_baseline(wild, base_with_calib, bud)
    eq("探针读数异常（×10）时封顶 2.0，判 warn 而非 ok", got[0][2], "warn")
    true("封顶也写进说明", "÷2.00" in got[0][3], got[0][3])

    # ---- 屏幕上印的话必须和真正做的事一致
    # 真事：这行以前是内联的 `"已折算" if abs(倍数-1)>=0.05 else "，视为一致"`，
    # 而 compare 里倍数<1 是**不折**的。探针 ×0.55 时屏幕印「已折算」，
    # 实际一个数都没折——查问题的人会以为自己算错了。说反话比不印更糟。
    n_fast = B.describe_calib(0.55)
    true("机器更快时明说「不折算」，不许印「已折算」",
         "不折算" in n_fast and "已折算" not in n_fast.replace("不折算", ""), n_fast)
    n_wild = B.describe_calib(10.0)
    true("读数异常封顶时写明封在 2.00", "÷2.00" in n_wild, n_wild)
    n_slow = B.describe_calib(1.5)
    true("正常变慢时印「已折算」", n_slow == "，已折算", n_slow)
    n_even = B.describe_calib(1.02)
    true("基本持平时印「视为一致」", n_even == "，视为一致", n_even)
    # 交叉校验：措辞说的和 compare 做的必须是同一件事
    for _r, _want_state in ((0.55, "ok"), (2.0, "ok")):
        _got = B.compare_to_baseline({"_calib": _r, "k": row(1.1, min=1.1)},
                                     base_with_calib, bud)
        eq("倍数 ×%.2f 时 compare 判 %s（措辞不许另说一套）" % (_r, _want_state),
           _got[0][2], _want_state)

    print("\n九之二、内存吃紧时大稿项只记录不判红")
    # 真事：这台机器常驻 84%（WorkBuddy 2.2G + Everything 745M + Chrome 1G +
    # 钉钉/微信/豆包），可用常年 2.4G。200 页稿要解析 1998 段，在这个压力下
    # 同一份代码实测跑出 3.9s 和 9.2s，而每次采样之间只差几十毫秒（很"稳"），
    # 连"波动偏大"都不触发，按中位数判的硬门禁就理直气壮地判回退。
    base200 = {"cases": {"check_200p": {"median": 5.75, "min": 5.49},
                         "check_small": {"median": 1.0, "min": 1.0}},
               "calib": {"seconds": 0.10}}
    base_small = {"cases": {"format_small": {"median": 0.577, "min": 0.568}},
                  "calib": {"seconds": 0.10}}
    tight = {"_calib": 1.0, "_free_mem_mb": 800,
             "check_200p": row(9.2, min=9.2)}
    got = B.compare_to_baseline(tight, base200, bud)
    eq("可用内存 800MB、200 页慢 1.6 倍 → 只记录不判红", got[0][2], "ok")
    true("说明里写清是内存不够而不是代码慢",
         "可用内存仅" in got[0][3] and "只记录不判红" in got[0][3], got[0][3])
    # 内存够的时候照旧判红——降级只在真的吃紧时生效，不能变成万能免死金牌
    roomy = {"_calib": 1.0, "_free_mem_mb": 8000,
             "check_200p": row(9.2, min=9.2)}
    got = B.compare_to_baseline(roomy, base200, bud)
    eq("可用内存 8GB 时同样的 1.6 倍照样 block", got[0][2], "block")
    # ---- 小稿项：2026-12-25 翻转口径
    # 这里原来断言「小稿项不吃这个降级（该 block 还是 block）」，理由是
    # 「几十毫秒的操作，内存压力影响不到它」。这个前提**被实测推翻了**：
    #   · 基线 format_small 是 0.577s，早不是几十毫秒；
    #   · 可用内存 1574MB 时同一份 21 段小稿跑出 0.70/0.77/1.02s，
    #     内存宽裕时是 0.274s —— 差 3 倍，还每次采样都差很多。
    # 排版小稿也要建 docx 的 Document 树再落盘，换页压力确实影响它。
    # 所以小稿现在**也在**降级名单里（MEM_SENSITIVE_KEYS 含 check_small /
    # format_small），断言跟着改成「同样降级」。
    tight_small = {"_calib": 1.0, "_free_mem_mb": 800,
                   "format_small": row(3.0, min=3.0)}
    got = B.compare_to_baseline(tight_small, base_small, bud)
    eq("内存 800MB、排版小稿慢 3 倍 → 也只记录不判红", got[0][2], "ok")
    true("小稿的说明也写明是内存不够",
         "可用内存仅" in got[0][3] and "只记录不判红" in got[0][3], got[0][3])
    # 小耗时分支（基线 < abs_floor 0.1s）也必须走同一个出口。
    # 这是上面那个「两处内联」bug 的回归点：check_small 基线 51ms，
    # 判完就 continue，豁免写在它下面等于没写；实测 0.051→0.300 照样 block。
    base_tiny = {"cases": {"check_small": {"median": 0.051, "min": 0.051}}}
    tight_tiny = {"_calib": 1.0, "_free_mem_mb": 800,
                  "check_small": row(0.300, min=0.300)}
    got = B.compare_to_baseline(tight_tiny, base_tiny, bud)
    eq("小耗时分支（51ms 基线）在内存吃紧时也降级（豁免不是空承诺）",
       got[0][2], "ok")
    # 降级只在「真吃紧 + 在名单里」；内存够时小稿照样判红，不能变免死金牌
    roomy_small = {"_calib": 1.0, "_free_mem_mb": 8000,
                   "format_small": row(3.0, min=3.0)}
    got = B.compare_to_baseline(roomy_small, base_small, bud)
    eq("可用内存 8GB 时小稿慢 3 倍照样 block", got[0][2], "block")
    # 名单外的项不受影响（重启类 / 纯启动项与内存压力关系小）
    other = {"_calib": 1.0, "_free_mem_mb": 800,
             "cold_start_to_window": row(9.0, min=9.0)}
    got = B.compare_to_baseline(
        other, {"cases": {"cold_start_to_window": {"median": 1.0, "min": 1.0}}}, bud)
    eq("不在 MEM_SENSITIVE_KEYS 里的项不降级（仍按原口径判）",
       got[0][2], "block")
    # 探测不到内存时不降级（不瞎猜）
    unknown = {"_calib": 1.0, "check_200p": row(9.2, min=9.2)}
    got = B.compare_to_baseline(unknown, base200, bud)
    eq("读不到可用内存时按原口径判（不瞎猜）", got[0][2], "block")

    print("\n十、环境读数本身必须真的读得到（拿不到就诚实说拿不到）")
    # 真事：`_peak_mem_mb` 在 64 位 Windows 上一直返回 None，报告里
    # peak_mem_mb 永远是「未知」。查下来是 ctypes 默认按 C 的 `int` 收
    # `GetCurrentProcess()` 的返回值，HANDLE 被截断，API 一路返回 0——
    # 而且它不抛异常，`except: pass` 兜不住，看着像「这个平台不支持」。
    # 环境读数错了不会让门禁变红，只会让所有结论失去前提，所以也要断言。
    peak = B._peak_mem_mb()
    true("峰值内存读得到（拿不到会返回 None）", peak is not None,
         "None" if peak is None else "%.1f MB" % peak)
    if peak is not None:
        true("峰值内存是个像样的数（5MB ~ 4GB）", 5 < peak < 4096, "%.1f MB" % peak)
    free = B._free_mem_mb()
    true("可用内存读得到", free is not None,
         "None" if free is None else "%.1f MB" % free)
    if free is not None:
        true("可用内存是个像样的数（100MB ~ 128GB）",
             100 < free < 131072, "%.1f MB" % free)
        true("可用内存没被读成 0 或负数（截断型 bug 的特征）",
             free > 50, "%.1f MB" % free)

    print("\n" + ("结果：全部通过" if not FAILS else "结果：失败 %d 项：" % len(FAILS)))
    for x in FAILS:
        print("  ✗ " + x)
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
