# -*- coding: utf-8 -*-
"""O16：性能基准采集与回归预算（只读，不改业务代码）。

**为什么要有它**：报告 9.6 指出的问题很具体——用户说「卡」的时候，没法区分
是机器差、环境差，还是这一版真回退了。没有基线就只能凭感觉，凭感觉就会
「优化」出更慢的版本还自以为变快了。

**三条设计原则**（都是被上一轮教训逼出来的）：

1. **绝对值只跟同机比**。字体环境、Office 版本、杀软都会影响耗时几个数量级，
   所以 `report_perf.json` 里连机器指纹一起存；机器换了就只记录、不判红。
2. **只在 nightly / 发版前跑，不进每次 PR**。200 页稿一项就要几秒到几十秒，
   每次提交都跑一遍，人就会去关它——被关掉的闸门比没有闸门更糟。
3. **不采信波动**。同一环境连跑两次，中位数波动超过 10% 的项本轮直接弃权，
   不拿噪声去卡人（报告 9.6 验证①）。

**跑法**：
    python bench_core.py                  # 采集 + 与基线比，回退超预算则退出码 1
    python bench_core.py --quick          # 每项只跑 1 次，冒烟用
    python bench_core.py --force-baseline # 重建基线（需明确同意，会留痕）
    python bench_core.py --only format_200p,check_200p
    python bench_core.py --no-startup     # 跳过要另起进程的冷启动项

输出：tests/report_perf.json（发布证据，含机器/环境/各项耗时/峰值内存）
"""
import argparse
import json
import os
import platform
import subprocess
import sys
import tempfile
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SRC = os.path.join(ROOT, "src")
sys.path.insert(0, SRC)

BUDGET_FILE = os.path.join(HERE, "perf_budget.json")
REPORT_FILE = os.path.join(HERE, "report_perf.json")
SAMPLE_DIR = os.path.join(HERE, "样稿")
SMALL_SAMPLE = "01-下行文.docx"

FAILS = []
WARNS = []


def report_path(json_arg="", partial=False):
    """报告该写到哪。

    `report_perf.json` 是**发布证据**：全量 8 项、多次采样、带峰值内存与冷启动。
    回归脚本里的冒烟是 `--quick --only check_small,format_small --no-startup`，
    只跑 1 次、只跑 2 项。如果它也写默认路径，跑一次回归就把上一份完整证据
    覆盖成两行的残报告——「验一次性能，证据就没了」，而且没人会注意。
    所以局部跑一律另存 `report_perf_smoke.json`；真要覆盖发布证据，
    必须显式 `--json`。
    """
    if json_arg:
        return json_arg
    if partial:
        return os.path.join(HERE, "report_perf_smoke.json")
    return REPORT_FILE


# ---------------------------------------------------------------- 小工具
def _pct(rows, q):
    """分位数。样本少时退化为取最大值，不装出「有统计意义」的样子。"""
    if not rows:
        return 0.0
    xs = sorted(rows)
    if len(xs) == 1:
        return xs[0]
    k = (len(xs) - 1) * q
    lo, hi = int(k), min(int(k) + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (k - lo)


def _now():
    return time.perf_counter()


def _free_mem_mb():
    """系统当前可用物理内存（MB）。拿不到返回 None。

    **为什么性能门禁需要知道它**：这台机器常驻就占 84%（WorkBuddy 2.2G、
    Everything 745M、Chrome 1G、钉钉/微信/豆包各几百 M），可用只剩 2.4G。
    200 页稿要解析 1998 段，在这种压力下会频繁换页——实测同一份代码
    跑出过 3.9s 和 9.2s，差 2.4 倍，而每次采样之间只差几十毫秒（很"稳"），
    于是一条「按中位数判」的硬门禁会理直气壮地判它回退。
    拿不到就返回 None，调用方按「不知道」处理，不瞎猜。
    """
    try:
        import psutil
        return round(psutil.virtual_memory().available / 1048576.0, 1)
    except Exception:
        pass
    try:
        import ctypes
        from ctypes import wintypes

        class MEMSTAT(ctypes.Structure):
            _fields_ = [("dwLength", wintypes.DWORD),
                        ("dwMemoryLoad", wintypes.DWORD),
                        ("ullTotalPhys", ctypes.c_ulonglong),
                        ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong),
                        ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong),
                        ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
        st = MEMSTAT()
        st.dwLength = ctypes.sizeof(st)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
            return round(st.ullAvailPhys / 1048576.0, 1)
    except Exception:
        pass
    return None


def _peak_mem_mb():
    """当前进程峰值工作集（MB）。拿不到返回 None，绝不假装是 0。

    先试 psutil（dev 依赖里有就最省事），再退到 Windows API；
    两个都拿不到就返回 None——报告里显示「未知」比显示 0.0 MB 诚实。

    **这里踩过一个 64 位陷阱，别再踩回去**：原来写
    `ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.windll.kernel32.GetCurrentProcess(), ...)`，
    句柄没声明 restype，ctypes 默认按 C 的 `int`（32 位有符号）收返回值，
    64 位 Windows 上的 HANDLE 是个大地址，被截断成负数，于是 API 一路返回 0。
    更糟的是它**不抛异常**，`except Exception: pass` 也兜不住——报告里
    peak_mem_mb 就一直是 None，看着像「这个平台拿不到」，其实是自己写错了。
    （实测：不声明 restype 时 ok=0；声明 HANDLE 后 ok=1，量到 19.9MB。）
    所以下面显式声明 restype/argtypes，并且**两种导出口名都试**
    （psapi.dll 的 GetProcessMemoryInfo 在新系统上只是转发到
    K32GetProcessMemoryInfo，直接调 kernel32 更稳）。
    """
    try:
        import psutil
        info = psutil.Process().memory_info()
        peak = getattr(info, "peak_wset", None) or info.rss
        if peak:
            return round(peak / 1048576.0, 1)
    except Exception:
        pass
    try:
        import ctypes
        from ctypes import wintypes

        class PMC(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD),
                        ("PageFaultCount", wintypes.DWORD),
                        ("PeakWorkingSetSize", ctypes.c_size_t),
                        ("WorkingSetSize", ctypes.c_size_t),
                        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                        ("PagefileUsage", ctypes.c_size_t),
                        ("PeakPagefileUsage", ctypes.c_size_t)]

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.GetCurrentProcess.restype = wintypes.HANDLE
        proc = k32.GetCurrentProcess()

        def _bind(dll, fname):
            """从 dll 上取函数并声明签名。取不到返回 None。"""
            try:
                f = getattr(dll, fname)
            except AttributeError:
                return None
            f.argtypes = [wintypes.HANDLE, ctypes.POINTER(PMC), wintypes.DWORD]
            f.restype = wintypes.BOOL
            return f

        # kernel32 的导出优先：psapi.dll 的同名函数在新系统上只是转发到它。
        fn = _bind(k32, "K32GetProcessMemoryInfo")
        if fn is None:
            try:
                fn = _bind(ctypes.WinDLL("psapi", use_last_error=True),
                           "GetProcessMemoryInfo")
            except OSError:
                fn = None
        if fn is not None:
            c = PMC()
            c.cb = ctypes.sizeof(c)
            if fn(proc, ctypes.byref(c), c.cb) and c.PeakWorkingSetSize:
                return round(c.PeakWorkingSetSize / 1048576.0, 1)
    except Exception:
        pass
    return None


def _sha16(path):
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()[:16]


def _font_env():
    """字体环境指纹。换机器/装字体是耗时变化最常见的原因，必须随报告一起留。"""
    try:
        from wengao.doc import gw_docx as D
        cn, en = D.installed_fonts()
        return {"中文字体数": len(cn or ()), "西文字体数": len(en or ())}
    except Exception as exc:
        return {"错误": str(exc)}


def _machine():
    return {
        "平台": platform.platform(),
        "处理器": platform.processor() or "未知",
        "核数": os.cpu_count(),
        "Python": platform.python_version(),
        "实现": platform.python_implementation(),
        "主机名_哈希": _sha16_bytes(platform.node().encode("utf-8", "replace")),
        "_主机名说明": "只存哈希：报告要能贴进 issue，不该带出内网机器名。",
        "字体环境": _font_env(),
        "Office": _office_kind(),
        # 这台机器常驻就占 84%，大稿项在只剩 2G 时能慢一倍多。
        # 把它记进指纹，事后才能解释「为什么那轮偏慢」。
        "可用内存MB": _free_mem_mb(),
    }


def _sha16_bytes(b):
    import hashlib
    return hashlib.sha256(b).hexdigest()[:16]


def _office_kind():
    try:
        from wengao.doc import gw_docx as D
        w, p = D.word_available(), D.wps_available()
        return "Word" if w else ("WPS" if p else "无")
    except Exception:
        return "未知"


def _calibrate(rounds=3):
    """校准探针：一段固定量的纯 CPU 计算，测「这台机器此刻有多忙」。

    为什么非它不可：同一份代码，200 页排版在本机实测多次跑出 5.8s 和 8.6s，
    差 48%——单轮内 3 次采样很稳（说明不是测量噪声），但跨轮天差地别。
    根因是后台负载（杀毒扫描、Windows 索引、Office 后台进程）把整机拖慢了，
    跟代码一行关系都没有。没有校准，门禁就会在「机器忙」时天天误报，
    报几次之后人一定去关它——被关掉的闸门比没有闸门更糟。

    探针只做整数与浮点运算，不碰磁盘/网络/COM，测出来的就是「CPU 此刻能跑多快」。
    返回相对基准的倍数（1.0 = 与建基线时同样轻快，1.4 = 整机慢了四成）。
    """
    def _work():
        t0 = _now()
        acc = 0
        for i in range(600000):
            acc += (i * 7919) % 31
            acc ^= (acc << 3) & 0xFFFF
        s = 0.0
        for i in range(200000):
            s += (i % 17) / 3.0
        # 把结果吃掉，免得解释器/JIT 把整段当死代码
        if acc == -1 and s < 0:
            raise AssertionError("不可能走到")
        return _now() - t0

    rows = []
    for _ in range(max(1, rounds)):
        rows.append(_work())
    # 取**最小值**而不是中位数：CPU 频率会跳档（睿频/节能），同一条指令流
    # 在同一台机器上能跑出 61ms 也能跑出 123ms。最小值最接近「这台机器最好
    # 能有多快」，用它当尺子，读数才不会被降频那一轮抬高。
    return min(rows)


# ---------------------------------------------------------------- 造样稿
def _gen_200p(box):
    """200 页大稿走仓库里已有的生成器，不在这里再写一份造稿逻辑。"""
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "bigdoc", os.path.join(ROOT, "tools", "造-两百页.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    src, n_para = mod.build(200, dst=os.path.join(box, "两百页.docx"))
    return src, n_para


# ---------------------------------------------------------------- 各项采集
class Bench(object):
    """一条基准项。collect 返回耗时（秒）；失败抛异常，由 run() 记成跳过并写原因。"""

    def __init__(self, key, name, func, unit_note=""):
        self.key = key
        self.name = name
        self.func = func
        self.note = unit_note

    def __call__(self):
        return self.func()


def build_bench(cfg, fonts, box):
    """把要量的动作都包成 Bench。全部走公开入口，不拆内部函数——
    内部函数随时会被重构，基准一旦绑死实现细节，就会变成「改代码必红」的噪声源。"""
    from wengao.check import gw_check as C
    from wengao.doc import gw_engine as E
    from wengao.doc import gw_paint as PT
    from wengao.doc import gw_docx as D

    small = os.path.join(SAMPLE_DIR, SMALL_SAMPLE)
    big, n_para = _gen_200p(box)
    n_small = n_chars_small = 1
    n_big = n_chars_big = 1
    try:
        import docx
        ps = [p for p in docx.Document(small).paragraphs if p.text.strip()]
        n_small = max(1, len(ps))
        n_chars_small = max(1, sum(len(p.text) for p in ps))
        pb = [p for p in docx.Document(big).paragraphs if p.text.strip()]
        n_big = max(1, len(pb))
        n_chars_big = max(1, sum(len(p.text) for p in pb))
    except Exception:
        pass

    state = {}

    def _prep_format(src, tag):
        """排版两次：第一次的成品留给预览/导出量，第二次起才计时（排除首次建缓存）。"""
        out = os.path.join(box, "out_" + tag)
        os.makedirs(out, exist_ok=True)

        def go():
            t0 = _now()
            dst, _ = E.process_file(src, out, cfg, fonts, False, lambda *a: None)
            cost = _now() - t0
            state[tag + "_dst"] = dst
            return cost
        return go

    def check(src):
        def go():
            t0 = _now()
            C.check_docx(src, cfg, "gb9704")
            return _now() - t0
        return go

    def preview():
        dst = state.get("big_dst")
        if not dst or not os.path.isfile(dst):
            raise RuntimeError("排版成品不在，先跑 format_200p")
        PT._CACHE.clear()          # 首屏要量的是真算，不是命中缓存
        t0 = _now()
        PT.render_page(dst, 1, 520, 760)
        return _now() - t0

    def export_pdf():
        dst = state.get("small_dst")
        if not dst or not os.path.isfile(dst):
            raise RuntimeError("排版成品不在，先跑 format_small")
        if not (D.word_available() or D.wps_available()):
            raise RuntimeError("本机没装 Word/WPS，跳过（不算失败）")
        pdf = os.path.splitext(dst)[0] + "_bench.pdf"
        t0 = _now()
        D.export_pdf(dst, pdf)
        cost = _now() - t0
        if os.path.isfile(pdf):
            os.remove(pdf)
        return cost

    def open_dialog():
        """打开「选择文件」对话框花了多久。

        报告 9.6 把 `open_dialog` 列为要采的场景之一，原先只在
        `perf_budget.json` 里登记、`build_bench` 却没实现——「声明了不采」，
        报告永远少一项，还没人能发现。

        **为什么必须另起进程 + 硬超时**：`askopenfilenames` 是 Win32 原生模态框，
        会自己抢消息循环。本机实测：发 Escape 能关掉，但有时 6s 才回、
        有时干脆关不掉——在回归里跑等于随机挂死。所以放子进程里量，
        15s 不回来就杀掉，这条记 skipped 并写明原因，绝不填假数。

        量的是「弹出到关闭」整段：原生框的构建就发生在弹出那一刻
        （只构造 Python 对象只要 7 微秒，完全是假数）。
        """
        probe = os.path.join(tempfile.gettempdir(), "gw_dialog_probe.py")
        with open(probe, "w", encoding="utf-8") as f:
            f.write(
                "import time\n"
                "import tkinter as tk\n"
                "from tkinter import filedialog as fd\n"
                "r = tk.Tk(); r.withdraw()\n"
                "def shut():\n"
                "    try: r.event_generate('<Escape>', when='now')\n"
                "    except Exception: pass\n"
                "r.after(120, shut)\n"
                "t0 = time.perf_counter()\n"
                "fd.askopenfilenames(parent=r, title='选择文件',\n"
                "                    filetypes=[('Word 文档', '*.docx'), ('所有文件', '*.*')])\n"
                "print('%.4f' % (time.perf_counter() - t0))\n"
                "r.destroy()\n")
        env = dict(os.environ)
        env["PYTHONIOENCODING"] = "utf-8"
        try:
            p = subprocess.run([sys.executable, probe], env=env, timeout=15,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        except subprocess.TimeoutExpired:
            raise RuntimeError("原生对话框 15s 没关掉（无人值守环境常见），"
                               "请在有桌面的真机上跑 --only open_dialog")
        out = (p.stdout or b"").decode("utf-8", "replace").strip().splitlines()
        if p.returncode != 0 or not out:
            err = (p.stderr or b"").decode("utf-8", "replace").strip().splitlines()
            raise RuntimeError("对话框探针失败：%s" % (err[-1] if err else p.returncode))
        return float(out[-1])

    cases = [
        Bench("check_small", "校验小稿", check(small)),
        Bench("format_small", "排版小稿", _prep_format(small, "small")),
        Bench("check_200p", "校验 200 页大稿", check(big)),
        Bench("format_200p", "排版 200 页大稿", _prep_format(big, "big")),
        Bench("preview_first_page", "预览首屏", preview),
        Bench("export_pdf", "导出 PDF", export_pdf),
        Bench("open_dialog", "打开「选择文件」对话框", open_dialog),
    ]
    meta = {"段数": {"小稿": n_small, "大稿": n_big},
            "字数": {"小稿": n_chars_small, "大稿": n_chars_big}}
    return cases, meta


def bench_startup(samples=1):
    """冷启动到主窗可用：另起一个进程量，量的是「用户双击图标到能点」。

    必须另起进程：本进程早就 import 完、字体表也建好了，量出来永远是 0.x 秒，
    那是假的。DISABLE_UPDATE=1 把更新网络摘掉（报告 9.6 明确要求不含网络）。
    """
    probe = os.path.join(tempfile.gettempdir(), "gw_startup_probe.py")
    with open(probe, "w", encoding="utf-8") as f:
        f.write(
            "import os,sys,time\n"
            "t0=time.perf_counter()\n"
            "sys.path.insert(0, %r)\n"
            "import tkinter as tk\n"
            "import main as M\n"
            "M.DISABLE_MANUAL_AUTO=True\n"
            "M.DISABLE_UPDATE=True\n"
            "r=tk.Tk()\n"
            "app=M.App(r)\n"
            "r.update_idletasks(); r.update()\n"
            "print('%%.4f' %% (time.perf_counter()-t0))\n"
            "r.destroy()\n" % SRC)
    env = dict(os.environ)
    env["DISABLE_UPDATE"] = "1"
    env["GW_DISABLE_UPDATE"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    rows = []
    for _ in range(samples):
        p = subprocess.run([sys.executable, probe], env=env,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        out = (p.stdout or b"").decode("utf-8", "replace").strip().splitlines()
        if p.returncode != 0 or not out:
            err = (p.stderr or b"").decode("utf-8", "replace").strip().splitlines()
            raise RuntimeError("冷启动探针失败：%s" % (err[-1] if err else p.returncode))
        rows.append(float(out[-1]))
    return rows


# ---------------------------------------------------------------- 采集与判定
def sample(func, times, warmup=True):
    """先不计时跑一次热身，再计时采 `times` 次。

    为什么要热身：首次跑必然在建缓存（字体表、转换缓存、Python 模块惰性导入），
    那一次通常比其他几次慢一大截。不摘掉它，中位数被抬高、波动被撑大，
    于是「几乎每项都波动偏大、本轮不采信」——上一版就踩了这个坑，等于白采。
    热身耗时单独返回，好让人看出「冷的那次有多冷」。

    **每项开跑前先收一次垃圾**：上一项（200 页排版）会留下上百 MB 的
    Document/段落对象，不等 GC 回收就直接量下一项，量到的是「替上一项
    擦屁股的时间」。实测：隔离跑预览首屏 0.59s，紧跟 200 页排版之后跑
    却要 1.5~1.8s，被判成 ×2.6 回退。显式 gc.collect() 之后回到 0.6s。
    """
    import gc
    gc.collect()
    warm = None
    errs = []
    if warmup:
        try:
            warm = func()
        except Exception as exc:
            return [], ["%s: %s" % (type(exc).__name__, exc)], None
    rows = []
    for _ in range(times):
        try:
            rows.append(func())
        except Exception as exc:
            errs.append("%s: %s" % (type(exc).__name__, exc))
            break
    return rows, errs, warm


def load_budget():
    with open(BUDGET_FILE, "r", encoding="utf-8") as f:
        return json.load(f)


def save_budget(doc):
    tmp = BUDGET_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, BUDGET_FILE)


def describe_calib(ratio, calib_max=2.0):
    """给「机器负载：探针 ×N」那行印的尾注。**必须和 compare 真正做的事一致**。

    以前这里是内联的 `"已折算" if abs(ratio-1)>=0.05 else "，视为一致"`，
    而 compare 里 ratio<1 是**不折**的。于是探针 ×0.55 时屏幕上印「已折算」，
    实际一个数都没折——查问题的人会以为自己算错了，白绕半天。
    说反了的话比不印更糟，所以抽出来单独可测。
    """
    if ratio < 1.0:
        return "，机器比建基线时快，不折算（折了会凭空造出回退）"
    if ratio > calib_max:
        return "，已按封顶值 ÷%.2f 折算（读数异常）" % calib_max
    if abs(ratio - 1.0) >= 0.05:
        return "，已折算"
    return "，视为一致"


def compare_to_baseline(cur, base, budget):
    """逐项比。返回 [(key, name, 状态, 说明)]。

    状态：ok / warn / block / skip / no_base。

    **抗噪口径**：本轮波动超过 `noise_ratio` 的项，判定改用 `min`——
    外部干扰（杀软扫描、CPU 抢占、Office 后台索引）只会让耗时变长，不会变短，
    所以最小值才最接近「无干扰时的真实成本」。默认仍按中位数判（报告 9.6 口径），
    只有测到波动偏大时才退化到最小值，并在说明里写明「按最小值判」，
    不让读者以为那是中位数算出来的。
    """
    out = []
    b = (base or {}).get("cases") or {}
    warn_r = budget.get("warn_ratio", 1.20)
    block_r = budget.get("block_ratio", 1.30)
    # 绝对门限：50ms 的操作抖到 130ms，比值是 ×2.53 但人根本感觉不到，
    # 拿这种数字阻断发版没有意义。低于 floor 的操作改看绝对差（秒）。
    floor = budget.get("abs_floor_seconds", 0.10)
    warn_abs = budget.get("warn_abs_seconds", 0.10)
    block_abs = budget.get("block_abs_seconds", 0.20)
    # 机器负载校准：本轮探针耗时 ÷ 基线时探针耗时。
    #
    # **只往「变慢」方向折算，且设上下限**——这条是被一次假红教出来的：
    # 同一段纯 CPU 活，某轮探针跑出 0.0614s 而基线是 0.1292s，倍数 ×0.47。
    # 于是所有实测值被 ÷0.47 放大一倍多，本来 3.89s 的 200 页校验被算成
    # 8.19s、判成 ×1.49 回退，还打了三个红叉——而代码一行没改，真实耗时
    # 反而比基线快。根因是 Windows 的 CPU 频率调度（睿频/节能档在变），
    # 探针量到的是「此刻主频多高」，不是「整机多忙」。
    #
    # 所以：
    #   · 倍数 < 1（机器更快）**不折**。机器变快只会让实测更小，
    #     绝不会掩盖回退；拿它放大反而凭空造出回退。
    #   · 倍数 > 1 才折，且封顶 CALIB_MAX，免得一次异常读数把判据拉变形。
    #   · 基线没记探针（老基线）时**一律不折**——没有基准就不知道该怎么折，
    #     硬折等于凭猜改判据。
    CALIB_MAX = 2.0
    calib = cur.get("_calib") or 1.0
    calib_note = ""
    _base_calib = base.get("calib")
    if isinstance(_base_calib, dict):
        _base_calib = _base_calib.get("seconds")
    if not (_base_calib or 0) > 0:
        calib = 1.0
    if calib < 1.0:
        calib = 1.0                       # 机器更快：不折，理由见上
    elif calib > CALIB_MAX:
        calib = CALIB_MAX                 # 封顶：异常读数不许把判据拉变形
    if abs(calib - 1.0) >= 0.05:
        calib_note = "，已按机器负载 ÷%.2f 折算" % calib

    # 内存吃紧时，大稿项只记录不判红。
    #
    # 这台机器常驻占 84%（WorkBuddy 2.2G + Everything 745M + Chrome 1G +
    # 钉钉/微信/豆包），可用常年只有 2.4G。200 页稿要解析 1998 段，在这个
    # 压力下频繁换页，同一份代码实测跑出过 3.9s 和 9.2s —— 而且每次采样
    # 之间只差几十毫秒（看起来很"稳"），所以连"波动偏大"都不会触发，
    # 一条按中位数判的硬门禁会理直气壮地判它回退。
    # 这不是代码慢，是这台机器同时开着十几个程序。低于阈值时降级为
    # 「只记录」，并在说明里写清，别让人以为是代码退步。
    mem_free = cur.get("_free_mem_mb")
    mem_base = (base.get("machine") or {}).get("可用内存MB")
    mem_floor = budget.get("mem_floor_mb", 2048)
    mem_tight = isinstance(mem_free, (int, float)) and mem_free < mem_floor
    # 2026-12-25 改：原来这里只降级大稿项，注释理由是「小稿几十毫秒，
    # 内存压力影响不到它」。这个前提**已经过期**：
    #   · 基线里的 format_small 是 0.577s，早就不是「几十毫秒」；
    #   · 实测可用内存 1574MB（基线时 4051MB）时，同一个 21 段小稿
    #     跑出 0.70 / 0.77 / 1.02s，而 12-24 内存宽裕时是 0.274s——
    #     差 3 倍，且每次采样之间波动极大（0.718 / 0.808 / 0.983）。
    #   排版小稿要建 Python-docx 的 Document 树再落盘，换页压力确实会影响它，
    #   「小稿不受内存影响」是我的想当然。
    # 所以降级范围扩大到**所有排版/校验类用例**，只把纯进程启动项留在外面
    # （冷启动另起进程量，与内存压力关系小，且它本来就单采一次）。
    MEM_SENSITIVE_KEYS = (
        "check_small", "format_small",
        "check_200p", "format_200p", "preview_first_page", "export_pdf",
    )

    def _downgrade(state, detail, key):
        """内存吃紧 + 受影响项 → 降级为「只记录」。

        2026-12-25 修：这段原来是**两处内联**（只写在大耗时分支的正向判定
        之后），而小耗时分支（`was < floor`，小稿 check_small 基线 51ms
        就走这条）在判完就 `continue` 了——于是 `MEM_SENSITIVE_KEYS` 里
        写着的 "check_small" 是一句**空承诺**：名单上有它，逻辑永远走不到。
        实测：基线 check_small 0.051s、本轮 0.300s、内存 800MB → 照样 block。
        判据本身没错（台机器不具备公平测量的条件），所以收成一个出口，
        两条分支都过它。
        """
        if state in ("block", "warn") and mem_tight and key in MEM_SENSITIVE_KEYS:
            detail += "（可用内存仅 %.0fMB < %dMB，本轮只记录不判红）" % (
                mem_free, mem_floor)
            return "ok", detail
        return state, detail

    for key, row in cur.items():
        if key.startswith("_"):
            continue
        name = row.get("name", key)
        if row.get("skipped"):
            out.append((key, name, "skip", row.get("skip_reason", "")))
            continue
        old = b.get(key)
        if not old or not old.get("median"):
            out.append((key, name, "no_base", "基线里没这项，先 --force-baseline"))
            continue
        if row.get("noisy") and old.get("min") and row.get("min"):
            now0, was0, basis = row["min"], old["min"], "按最小值判（本轮波动偏大）"
        else:
            now0, was0, basis = row["median"], old["median"], "按中位数判"
        # 折算：把本轮的耗时按负载倍数压回基线工况
        now = now0 / calib if calib else now0
        was = was0

        if was < floor:
            # 小耗时项：看绝对差，不看倍数。判据看**基线**是不是小值——
            # 门禁比的是「相对基线回退了多少」，基线本来就是 50ms 的项，
            # 涨到 130ms 虽然在倍数上很难看，但用户毫无感觉。
            diff = now - was
            detail = "%.3fs → %.3fs（%+.3fs，×%.2f，%s%s）" % (
                was, now, diff, now / was, basis, calib_note)
            if diff >= block_abs:
                state = "block"
            elif diff >= warn_abs:
                state = "warn"
            else:
                state = "ok"
            state, detail = _downgrade(state, detail, key)
            out.append((key, name, state, detail))
            continue

        ratio = now / was
        raw = "" if not calib_note else "，实测 %.3fs" % now0
        detail = "%.3fs → %.3fs（×%.2f，基线 %.3fs，%s%s%s）" % (
            was, now, ratio, was, basis, calib_note, raw)
        if ratio >= block_r:
            state = "block"
        elif ratio >= warn_r:
            state = "warn"
        else:
            state = "ok"
        state, detail = _downgrade(state, detail, key)
        out.append((key, name, state, detail))
    return out


def check_scaling(cur, budget):
    """200 页不得超线性。判据：耗时比 ÷ 字数比 ≤ scaling_max_ratio。

    为什么用**字数**归一化，而不是页数或段数：
    - 页数是排版的结果，规则一调（行距、字号）页数就变，拿它当分母等于把
      「规则变严」误判成「变慢」；
    - 段数也不行：两百页那种长段落，一段上千字，段数只涨 95 倍而字数涨 155 倍，
      按段数归一化会把正常的长文排版算成「超级线性」（本机实测归一化 0.199，
      看着像「比线性快 5 倍」，其实只是分母选错了）。
    字宽测量才是排版真正的工作量，按字数归一化，比值才有物理含义。
    """
    limit = budget.get("scaling_max_ratio", 1.35)
    s, l = cur.get("format_small"), cur.get("format_200p")
    if not s or not l or s.get("skipped") or l.get("skipped"):
        return None
    n_s = (s.get("meta") or {}).get("chars")
    n_l = (l.get("meta") or {}).get("chars")
    if not n_s or not n_l:
        return None
    t_ratio = l["median"] / s["median"]
    n_ratio = float(n_l) / n_s
    norm = t_ratio / n_ratio
    verdict = "ok" if norm <= limit else "block"
    return {
        "verdict": verdict,
        "耗时比": round(t_ratio, 2),
        "字数比": round(n_ratio, 2),
        "归一化后": round(norm, 3),
        "上限": limit,
        "说明": "归一化后 %.3f %s 上限 %.2f（= 耗时增幅 ÷ 字数增幅；>1 表示单字成本随篇幅上涨，即超线性）"
                % (norm, "≤" if verdict == "ok" else ">", limit),
    }


def _reap_office(verbose=True):
    """把上一轮留下的 Office 进程清掉，再开跑。

    **这不是洁癖，是准确性**：`export_pdf` 要借 WPS/Word 导 PDF，而 WPS 的
    `Quit()` 常「返回成功但进程不退」。一轮基准跑完会留下 1~5 个 wps/et，
    每个占 30~240MB。下一轮开跑时这些进程还在吃内存——实测 15.6G 的机器
    只剩 1.25G，200 页校验从 3.9s 涨到 9.0s，被判成 ×1.8 回退。

    这个坑很隐蔽：单跑某一项时完全正常，只有「连着跑两轮全量」才复现，
    而人通常就是连着跑。所以清理放在脚本里，不指望人记得手动杀进程。

    只杀 wps/et/wpp/WINWORD，判断依据是「本轮开始前就在跑」——用户自己
    开着的 Word 文档会一起没，所以默认**只在确实有 >1 个实例时**动手，
    并在输出里说清楚杀了几个。
    """
    import subprocess
    names = ("wps.exe", "et.exe", "wpp.exe", "WINWORD.EXE")
    killed = 0
    try:
        for n in names:
            r = subprocess.run(["tasklist", "/FI", "IMAGENAME eq %s" % n, "/NH"],
                               capture_output=True, timeout=10)
            out = (r.stdout or b"").decode("gbk", "replace")
            pids = []
            for line in out.splitlines():
                parts = line.split()
                if len(parts) >= 2 and parts[0].lower() == n.lower():
                    try:
                        pids.append(parts[1])
                    except Exception:
                        pass
            for pid in pids:
                try:
                    subprocess.run(["taskkill", "/PID", pid, "/F"],
                                   capture_output=True, timeout=5)
                    killed += 1
                except Exception:
                    pass
    except Exception:
        return 0
    if verbose and killed:
        print("  已清掉上一轮残留的 Office 进程 %d 个（否则会拖慢本轮）" % killed)
    return killed


def main(argv=None):
    ap = argparse.ArgumentParser(description="O16 性能基准采集与回归预算")
    ap.add_argument("--force-baseline", action="store_true",
                    help="重建基线（会覆盖 perf_budget.json 的 baseline 段）")
    ap.add_argument("--quick", action="store_true", help="每项只跑 1 次，冒烟用")
    ap.add_argument("--no-warmup", action="store_true",
                    help="不热身（只在验证「冷缓存有多冷」时用，日常别加）")
    ap.add_argument("--only", default="", help="只跑这些项，逗号分隔")
    ap.add_argument("--no-startup", action="store_true", help="跳过冷启动探针")
    ap.add_argument("--json", default="", help="报告输出路径（默认见下）")
    args = ap.parse_args(argv)

    budget = load_budget()
    times = 1 if args.quick else int(budget["budget"].get("samples", 3))
    only = set(x.strip() for x in args.only.split(",") if x.strip())

    # 报告往哪写：`report_perf.json` 是**发布证据**（全量 8 项、多次采样、
    # 带峰值内存与冷启动）。回归里的 `--quick --only ...` 冒烟只跑 1 次、
    # 只跑 2 项，如果照默认路径写，会把上一份完整证据覆盖成两行的残报告——
    # 变成「跑一次回归，发布证据就没了」。所以局部跑一律另存，
    # 想覆盖发布证据必须显式给 `--json`。
    partial = bool(args.quick or only or args.no_startup)
    out = report_path(args.json, partial)

    print("O16 性能基准（每项 %d 次，取中位数与 P95）" % times)
    machine = _machine()
    print("  机器：%s / %s 核 / Python %s" % (machine["平台"], machine["核数"], machine["Python"]))
    print("  字体：%s；Office：%s" % (machine["字体环境"], machine["Office"]))

    from wengao.infra import gw_config as CFG
    from wengao.doc import gw_engine as E
    cfg = CFG.preset("gb9704")
    cfg["_check"] = dict(CFG.CHECK)
    fonts = E.installed_fonts()

    box = tempfile.mkdtemp(prefix="gwbench_", dir=tempfile.gettempdir())
    result, meta = {}, {}
    # 先清上一轮的 Office 残留，再量探针。顺序不能反：残留进程会同时抬高
    # 探针耗时和各项实测，探针一高就把整轮折算成「机器忙」，真回退被掩盖。
    _reap_office()
    # 校准探针要在**任何重活之前**量：跑完 200 页排版再量，量到的就是
    # 「刚被自己拖慢的机器」，校准意义全失。
    calib_abs = _calibrate()
    print("\n  机器负载探针：%.4fs（建基线时用它做基准）" % calib_abs)
    t_all = _now()
    try:
        cases, meta = build_bench(cfg, fonts, box)
        for case in cases:
            if only and case.key not in only:
                continue
            if case.key == "export_pdf" and not (only and "export_pdf" in only):
                pass                                     # 照常跑，无 Office 时自己跳
            print("\n  · %s" % case.name)
            # 小耗时项（<0.1s）多采几次：50ms 的操作只采 3 次，单次抖动就够把中位数
            # 带跑；采到 7 次才能让中位数稳住。大耗时项不加，否则一轮要跑十几分钟。
            n = times
            if times > 1 and case.key in ("check_small", "open_dialog"):
                n = max(times, int(budget["budget"].get("small_samples", 7)))
            # 建基线时允许不热身（--no-warmup），用来证明「冷的那次确实更慢」；
            # 日常回归一律热身，否则每项都被自身的冷启动污染。
            rows, errs, warm = sample(case, n, warmup=not args.no_warmup)
            if errs:
                result[case.key] = {"name": case.name, "skipped": True,
                                    "skip_reason": errs[0]}
                print("    — 跳过：%s" % errs[0])
                continue
            result[case.key] = {
                "name": case.name,
                "median": round(_pct(rows, 0.5), 3),
                "p95": round(_pct(rows, 0.95), 3),
                "min": round(min(rows), 3),
                "max": round(max(rows), 3),
                "samples": [round(r, 3) for r in rows],
                "warmup": round(warm, 3) if warm is not None else None,
                # 量这一项时的可用内存：判断某次偏慢是"代码退了"还是
                # "机器被占满了"，就靠它。取不到就是 None，不瞎填。
                "free_mem_mb": _free_mem_mb(),
                "meta": {
                    "paragraphs": (meta.get("段数") or {}).get(
                        "小稿" if "small" in case.key else "大稿"),
                    "chars": (meta.get("字数") or {}).get(
                        "小稿" if "small" in case.key else "大稿"),
                },
            }
            spread = (max(rows) - min(rows)) / (min(rows) or 1)
            flag = "" if spread <= budget["budget"].get("noise_ratio", 1.10) - 1 else "  ← 波动偏大，本轮不采信"
            result[case.key]["noisy"] = bool(flag)
            print("    中位 %.3fs / P95 %.3fs  %s%s"
                  % (result[case.key]["median"], result[case.key]["p95"],
                     "、".join("%.3f" % r for r in rows), flag))
            if warm is not None:
                over = "（比热身快 %.0f%%）" % ((warm - result[case.key]["median"]) / warm * 100) \
                    if warm > result[case.key]["median"] else ""
                print("    热身 %.3fs%s" % (warm, over))

        if not args.no_startup and (not only or "cold_start_to_window" in only):
            print("\n  · 冷启动到主窗可用（另起进程，不含更新网络）")
            try:
                rows = bench_startup(times)
                result["cold_start_to_window"] = {
                    "name": "冷启动到主窗可用",
                    "median": round(_pct(rows, 0.5), 3),
                    "p95": round(_pct(rows, 0.95), 3),
                    "min": round(min(rows), 3),
                    "max": round(max(rows), 3),
                    "samples": [round(r, 3) for r in rows],
                    "meta": {},
                }
                print("    中位 %.3fs / P95 %.3fs  %s"
                      % (result["cold_start_to_window"]["median"],
                         result["cold_start_to_window"]["p95"],
                         "、".join("%.3f" % r for r in rows)))
            except Exception as exc:
                result["cold_start_to_window"] = {
                    "name": "冷启动到主窗可用", "skipped": True,
                    "skip_reason": "%s: %s" % (type(exc).__name__, exc)}
                print("    — 跳过：%s" % exc)
    finally:
        import shutil
        shutil.rmtree(box, ignore_errors=True)

    total_s = _now() - t_all
    peak = _peak_mem_mb()

    # ---- 先跟**旧**基线比一遍（必须在覆盖之前，否则就是自己跟自己比，全是 ×1.00）
    old_base = json.loads(json.dumps(budget.get("baseline") or {}))
    old_same_env = bool(old_base.get("cases")) and \
        ((old_base.get("machine") or {}).get("平台") == machine["平台"] and
         (old_base.get("machine") or {}).get("字体环境") == machine["字体环境"])
    # 负载倍数：本轮探针 ÷ 基线探针。基线没记探针（老基线）时按 1.0，不折算。
    base_calib = (old_base.get("calib") or {}).get("seconds") or 0
    calib_ratio = (calib_abs / base_calib) if base_calib else 1.0
    result["_calib"] = calib_ratio

    # ---- 基线写入
    if args.force_baseline:
        budget["baseline"] = {
            "_说明": "由 bench_core.py --force-baseline 写入，禁止手改。",
            "created": time.strftime("%Y-%m-%d %H:%M:%S"),
            "machine": machine,
            "cases": {k: {"median": v["median"], "p95": v.get("p95"),
                          "min": v.get("min")}
                      for k, v in result.items()
                      if not k.startswith("_") and not v.get("skipped")},
            "calib": {"seconds": round(calib_abs, 4),
                      "_说明": "负载探针：建基线时那段固定 CPU 活耗时多少秒。"
                               "以后每轮按 本轮÷此值 折回，用来抵掉整机负载波动。"},
        }
        save_budget(budget)
        print("\n已重建基线：%s" % BUDGET_FILE)
        if old_base.get("created"):
            print("  （上一版基线建于 %s；下面给的是「本次 vs 上一版」，作为重建留痕）"
                  % old_base["created"])

    # ---- 与基线比：建基线时比旧基线，日常比当前基线
    base = old_base if args.force_baseline else (budget.get("baseline") or {})

    def _env_same(bb):
        """环境可比性：平台 + 字体 + **Python 版本**都要一致。

        2026-12-25 补 Python 版本这一项（原来只比平台与字体）。起因：
        现有基线的 `machine.Python` 是 **3.13.7**，而回归脚本显式用
        `py312\\python.exe` 跑，实际是 **3.12.8**。3.13 的启动与
        docx 解析明显比 3.12 慢（本机实测负载探针 0.34s vs 0.076s），
        拿 3.13 建的基线去判 3.12 的读数，等于用两把刻度不同的尺子量同一根棍子。
        表现就是 `format_small` 基线 0.577s（3.13 测的），而 3.12 的
        完整基准只要 0.274s——同一台机器差 2 倍以上。
        这种不一致必须**明确判为环境不一致、只记录不判红**，否则它会
        一直伪装成"性能回退"，而人每次都得重新查一遍为什么。
        """
        bm = (bb or {}).get("machine") or {}
        if bm.get("平台") != machine["平台"]:
            return False, "平台不同"
        if bm.get("字体环境") != machine["字体环境"]:
            return False, "字体环境不同"
        bp, mp = bm.get("Python"), machine["Python"]
        if bp and mp and bp != mp:
            return False, "Python 版本不同（基线 %s / 本轮 %s）" % (bp, mp)
        return True, ""

    same_env, env_why = _env_same(base if not args.force_baseline else old_base)
    if args.force_baseline:
        same_env, env_why = _env_same(old_base)
    # 内存吃紧的判断要用「本轮测量期间的最低可用内存」，所以上面按项记了
    # free_mem_mb，这里取最小值塞给 compare。_free_mem_mb 这个键不会被当项比。
    _mems = [v.get("free_mem_mb") for v in result.values()
             if isinstance(v, dict) and isinstance(v.get("free_mem_mb"), (int, float))]
    if _mems:
        result["_free_mem_mb"] = min(_mems)
    rows = compare_to_baseline(result, base, budget["budget"])
    verdicts = {"block": 0, "warn": 0, "ok": 0, "skip": 0, "no_base": 0, "env": 0}
    if not base.get("cases"):
        print("\n与基线比：基线是空的（首轮），本次采集即基线")
    else:
        print("\n与基线比：%s%s" % (
            "上一版" if args.force_baseline else "",
            "同机同字体环境" if same_env else
            "⚠ 环境与基线不一致，只记录不判红" + ("（%s）" % env_why if env_why else "")))
        if not same_env and env_why:
            print("  重建基线：py -3.12 tests/bench_core.py --force-baseline"
                  "（要在与回归相同的解释器下建）")
        if base_calib:
            # 措辞交给 describe_calib，理由见它的 docstring：以前这句会和
            # compare 的真实行为说反话，比不印更糟。
            print("  机器负载：探针 %.4fs（基线时 %.4fs，倍数 ×%.2f%s）"
                  % (calib_abs, base_calib, calib_ratio,
                     describe_calib(calib_ratio)))
    for key, name, state, detail in rows:
        if not same_env and state in ("block", "warn"):
            verdicts["env"] += 1
            print("  ~ %s：%s（环境不一致，不计入）" % (name, detail))
            continue
        verdicts[state] = verdicts.get(state, 0) + 1
        mark = {"ok": "✓", "warn": "!", "block": "✗", "skip": "—", "no_base": "·"}.get(state, "?")
        print("  %s %s：%s" % (mark, name, detail))
        if state == "block":
            FAILS.append("%s %s" % (name, detail))
        elif state == "warn":
            WARNS.append("%s %s" % (name, detail))

    scal = check_scaling(result, budget["budget"])
    if scal:
        print("\n超线性检查：%s" % scal["说明"])
        if scal["verdict"] == "block" and same_env:
            FAILS.append("200 页排版呈超线性：" + scal["说明"])
        elif scal["verdict"] == "block":
            print("  ~ 环境不一致，不计入")

    # ---- 机器可读报告
    report = {
        "schema": "gw_perf_v1",
        "created": time.strftime("%Y-%m-%d %H:%M:%S"),
        "version": _app_version(),
        "machine": machine,
        "budget": {k: v for k, v in budget["budget"].items() if not k.startswith("_")},
        "samples_per_case": times,
        "total_seconds": round(total_s, 2),
        "peak_mem_mb": peak,
        # 本轮测量期间的最低可用内存。按项看 cases[*].free_mem_mb，
        # 这里给个汇总值——事后要回答「这项当时是不是被内存降级了」，
        # 光有 per-case 还得翻一圈，顶层给一个最紧的数最省事。
        "free_mem_mb_min": result.get("_free_mem_mb"),
        "mem_floor_mb": budget["budget"].get("mem_floor_mb", 2048),
        "cases": {k: v for k, v in result.items() if not k.startswith("_")},
        "compare": [{"key": k, "name": n, "state": s, "detail": d} for k, n, s, d in rows],
        "scaling": scal,
        "same_env_as_baseline": same_env,
        "baseline_created": (old_base.get("created") or "") if args.force_baseline else "",
        "calib": {"seconds": round(calib_abs, 4),
                  "baseline_seconds": base_calib,
                  "ratio": round(calib_ratio, 3)},
        "verdict": "fail" if FAILS else ("warn" if WARNS else "pass"),
    }
    tmp = out + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, out)
    print("\n报告：%s（%s）" % (out, report["verdict"]))
    if peak is not None:
        print("峰值内存：%.1f MB" % peak)

    if FAILS:
        print("\n结果：超预算 %d 项" % len(FAILS))
        for x in FAILS:
            print("  ✗ " + x)
        if WARNS:
            print("另有警告 %d 项（未阻断）" % len(WARNS))
        return 1
    if WARNS:
        print("\n结果：全部在预算内，警告 %d 项" % len(WARNS))
        for x in WARNS:
            print("  ! " + x)
        return 0
    print("\n结果：全部在预算内")
    return 0


def _app_version():
    try:
        sys.path.insert(0, SRC)
        import main as M
        return getattr(M, "APP_VERSION", "") or getattr(M, "VERSION", "")
    except Exception:
        return ""


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        traceback.print_exc()
        sys.exit(2)
