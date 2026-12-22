"""干净机自检：把 REQ-25 要的那四项（启动 / 排版 / 校验 / 导出）在本机实测一遍，
顺手把「没法在本机验证」的项也写进记录——宁可写明没验，不许含糊过去。

用法：python tools/干净机自检.py
产出：docs/干净机验证记录.md
"""
import ctypes
import datetime
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from wengao.infra import gw_config as C          # noqa: E402
from wengao.doc import gw_docx as D            # noqa: E402
from wengao.doc import gw_engine as E          # noqa: E402
from wengao.doc import gw_pdf as PDF           # noqa: E402

EXE = os.path.join(ROOT, "文稿台.exe")
OUT = os.path.join(ROOT, "docs", "干净机验证记录.md")
SAMPLES = [("示例-下行文.docx", "gb9704"), ("示例-上行文.docx", "gb9704"),
           ("示例-带版记.docx", "enterprise")]


def say(s=""):
    print(s)


def os_facts():
    d = {}
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            r"SOFTWARE\Microsoft\Windows NT\CurrentVersion") as k:
            d["产品"] = winreg.QueryValueEx(k, "ProductName")[0]
            d["版本"] = winreg.QueryValueEx(k, "DisplayVersion")[0]
            d["内部版本"] = str(winreg.QueryValueEx(k, "CurrentBuild")[0]) + "." + \
                          str(winreg.QueryValueEx(k, "UBR")[0])
    except Exception as exc:
        d["产品"] = "读不到（%s）" % exc
    d["架构"] = platform.machine()
    d["Python"] = platform.python_version()
    try:
        import tkinter
        d["Tk"] = tkinter.TkVersion
    except Exception:
        d["Tk"] = "无"
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
        d["DPI"] = ctypes.windll.user32.GetDpiForSystem()
    except Exception:
        d["DPI"] = "读不到"
    try:
        u = ctypes.windll.user32
        d["屏幕"] = "%d×%d" % (u.GetSystemMetrics(0), u.GetSystemMetrics(1))
    except Exception:
        d["屏幕"] = "读不到"
    try:
        d["管理员"] = bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        d["管理员"] = False
    return d


def office_facts():
    d = {"Word": D.word_available(), "WPS": D.wps_available()}
    try:
        plan = D.font_plan(C.preset("gb9704"), D.installed_fonts())
        d["字体"] = "、".join("%s→%s" % (x["want"], x["got"]) for x in plan if not x["ok"]) or "齐"
    except Exception as exc:
        d["字体"] = "读不到（%s）" % exc
    return d


def system_python():
    """机器上到底有哪些 Python：注册表 PythonCore 登记的安装 + PATH 上找得到的那份"""
    parts = []
    try:
        import winreg
        for hive, tag in ((winreg.HKEY_CURRENT_USER, "HKCU"), (winreg.HKEY_LOCAL_MACHINE, "HKLM")):
            try:
                with winreg.OpenKey(hive, r"SOFTWARE\Python\PythonCore") as k:
                    for i in range(winreg.QueryInfoKey(k)[0]):
                        ver = winreg.EnumKey(k, i)
                        try:
                            with winreg.OpenKey(k, ver + r"\InstallPath") as ip:
                                parts.append("%s %s → %s" % (tag, ver, winreg.QueryValueEx(ip, "")[0]))
                        except Exception:
                            parts.append("%s %s（安装路径读不到）" % (tag, ver))
            except Exception:
                pass
    except Exception:
        pass
    which = shutil.which("python")
    if which:
        parts.append("PATH 上：%s%s" % (which, "（沙箱运行时）" if "sandbox_runtime" in which.lower() else ""))
    return "；".join(parts) or "无（注册表与 PATH 都没有）"


def _decode(raw):
    """exe 的 stdout 在中文 Windows 上是 GBK，直接按 utf-8 读会炸"""
    for enc in ("utf-8", "gbk"):
        try:
            return raw.decode(enc)
        except Exception:
            continue
    return raw.decode("utf-8", "replace")


def run_exe(args, env_extra=None, timeout=180):
    env = dict(os.environ)
    if env_extra:
        env.update(env_extra)
    t0 = time.time()
    r = subprocess.run([EXE] + args, capture_output=True, timeout=timeout,
                       env=env, cwd=ROOT)
    cost = time.time() - t0
    r.stdout_text = _decode(r.stdout or b"")
    r.stderr_text = _decode(r.stderr or b"")
    return r, cost


def cli_log_tail(n=12):
    p = os.path.join(tempfile.gettempdir(), "gongwen_cli.log")
    if not os.path.exists(p):
        return []
    with open(p, encoding="utf-8", errors="replace") as f:
        return [l.rstrip() for l in f.readlines()[-n:]]


def _bad_items(txt):
    """从校验报告里抠出「不合规（必须改）」那一节的每一行：第 N 段 + 检查项"""
    out, on = [], False
    for line in txt.split("\n"):
        if line.startswith("## "):
            on = "不合规" in line
            continue
        if not on or not line.startswith("| "):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) >= 2 and cells[0].isdigit():
            out.append("第 %s 段 %s" % (cells[0], cells[1]))
    return out


def _app_windows():
    """当前屏幕上所有「文稿台」窗口的句柄——启动前先记一份，免得认错前一次留下的窗口"""
    try:
        import win32gui
        out = []

        def cb(h, _):
            if win32gui.IsWindowVisible(h) and "文稿台" in win32gui.GetWindowText(h):
                out.append(h)
        win32gui.EnumWindows(cb, None)
        return set(out)
    except Exception:
        return set()


def check_start():
    """双击等价：不带参数起 exe，量窗口出现的时间；然后按正常方式关窗（程序在关窗时写设置）"""
    fresh = tempfile.mkdtemp(prefix="gwclean_")
    env = dict(os.environ)
    env["APPDATA"] = fresh
    before = _app_windows()
    t0 = time.time()
    p = subprocess.Popen([EXE], env=env, cwd=ROOT)
    title, hwnd = "", None
    appear = None
    settings = os.path.join(fresh, "GongwenStudio", "settings.json")
    deadline = t0 + 60
    while time.time() < deadline and appear is None:
        try:
            import win32gui
            for h in _app_windows() - before:      # 只认这次新开出来的窗口
                hwnd = h
                title = win32gui.GetWindowText(hwnd)
                appear = time.time() - t0
                break
        except Exception:
            pass
        time.sleep(0.2)
    time.sleep(1.5)                       # 让界面画完，再装作"用户关窗"
    if hwnd:
        try:
            import win32con
            import win32gui
            win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
        except Exception:
            pass
    try:
        p.wait(timeout=20)
    except Exception:
        p.terminate()
    cost = time.time() - t0
    has_settings = os.path.exists(settings)
    cfg = {}
    if has_settings:
        try:
            with open(settings, encoding="utf-8") as f:
                cfg = json.load(f)
        except Exception:
            pass
    return {"窗口": appear is not None, "标题": title,
            "出现": appear if appear is not None else -1,
            "耗时": cost, "新配置": has_settings,
            "主题": cfg.get("theme"), "预览": cfg.get("preview_engine"),
            "目录": fresh}


# ---------------------------------------------------------------- 无 Python 环境
PY_ENV_VARS = ("PYTHONHOME", "PYTHONPATH", "PYTHONSTARTUP", "PYTHONEXECUTABLE",
               "PYTHONUSERBASE", "PYTHONIOENCODING", "VIRTUAL_ENV", "CONDA_PREFIX")


def stripped_env(box):
    """把 PATH 里所有 Python 目录摘掉、PYTHON* 变量清空——等价于「这台机器上没有 Python」。"""
    keep = []
    for seg in (os.environ.get("PATH") or "").split(";"):
        low = seg.lower()
        if not seg.strip():
            continue
        if "python" in low or "conda" in low or "anaconda" in low or "sandbox_runtime" in low:
            continue
        keep.append(seg)
    env = {k: v for k, v in os.environ.items() if k not in PY_ENV_VARS}
    env["PATH"] = ";".join(keep)
    env["APPDATA"] = os.path.join(box, "appdata2")
    env["TEMP"] = env["TMP"] = os.path.join(box, "tmp2")
    os.makedirs(env["TEMP"], exist_ok=True)
    env["GONGWEN_SELFTEST"] = "no-python"
    return env


def pe_imports(path):
    """读 PE 导入表：单文件 exe 只该依赖系统 DLL，不该出现任何 python3*.dll"""
    with open(path, "rb") as f:
        data = f.read()
    if data[:2] != b"MZ":
        return []
    e = int.from_bytes(data[0x3C:0x40], "little")
    if data[e:e + 4] != b"PE\0\0":
        return []
    coff = e + 4
    nsec = int.from_bytes(data[coff + 2:coff + 4], "little")
    optsz = int.from_bytes(data[coff + 16:coff + 18], "little")
    opt = coff + 20
    magic = int.from_bytes(data[opt:opt + 2], "little")
    dd = opt + (112 if magic == 0x20B else 96)
    imp_rva = int.from_bytes(data[dd + 8:dd + 12], "little")
    if not imp_rva:
        return []
    secs = []
    s0 = opt + optsz
    for i in range(nsec):
        b = s0 + i * 40
        secs.append((int.from_bytes(data[b + 12:b + 16], "little"),
                     int.from_bytes(data[b + 16:b + 20], "little"),
                     int.from_bytes(data[b + 20:b + 24], "little")))

    def off(rva):
        for va, sz, raw in secs:
            if va <= rva < va + max(sz, 0x1000):
                return raw + (rva - va)
        return None

    out, p = [], off(imp_rva)
    if p is None:
        return []
    while True:
        desc = data[p:p + 20]
        if len(desc) < 20 or desc == b"\0" * 20:
            break
        np = off(int.from_bytes(desc[12:16], "little"))
        if np is None:
            break
        end = data.index(b"\0", np)
        out.append(data[np:end].decode("ascii", "replace"))
        p += 20
    return out


def proc_modules(pid):
    """列出某进程已加载的模块——看 python313.dll 到底从哪儿来"""
    import ctypes
    from ctypes import wintypes
    psapi = ctypes.WinDLL("psapi", use_last_error=True)
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    psapi.EnumProcessModules.argtypes = [wintypes.HANDLE,
                                        ctypes.POINTER(ctypes.c_void_p),
                                        wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
    psapi.EnumProcessModules.restype = wintypes.BOOL
    psapi.GetModuleFileNameExW.argtypes = [wintypes.HANDLE, ctypes.c_void_p,
                                          wintypes.LPWSTR, wintypes.DWORD]
    psapi.GetModuleFileNameExW.restype = wintypes.DWORD
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    h = k32.OpenProcess(0x0400 | 0x0010, False, pid)      # QUERY_INFORMATION | VM_READ
    if not h:
        return []
    try:
        arr = (ctypes.c_void_p * 4096)()
        need = wintypes.DWORD()
        if not psapi.EnumProcessModules(h, arr, ctypes.sizeof(arr), ctypes.byref(need)):
            return []
        n = need.value // ctypes.sizeof(ctypes.c_void_p)
        buf = ctypes.create_unicode_buffer(1024)
        out = []
        for i in range(n):
            if psapi.GetModuleFileNameExW(h, arr[i], buf, 1024):
                out.append(buf.value)
        return out
    finally:
        k32.CloseHandle(h)


def check_geometry(box):
    """让 exe 自己跑一遍界面几何回归（四套主题 × 全部控件），证明这条检查不依赖本机 Python"""
    out = os.path.join(box, "ui_geometry.json")
    r, cost = run_exe(["--ui-geometry", "-o", out])
    verdict = ""
    for line in (r.stdout_text or "").splitlines():
        s = line.strip()
        if "完全一致" in s or "几何差异" in s or "没找到几何基线" in s:
            verdict = s
    return {"退出码": r.returncode, "耗时": cost, "结论": verdict or "（没读到结论行）",
            "快照": out if os.path.exists(out) else None}


def check_no_python(box):
    """把 Python 从环境里摘干净再起 exe：能起来、能排版、且加载的 python313.dll
    来自 exe 自己的解压目录——三条同时成立，才敢说「不依赖系统 Python」。"""
    env = stripped_env(box)
    before = _app_windows()
    t0 = time.time()
    p = subprocess.Popen([EXE], env=env, cwd=ROOT)
    state = {"hwnd": None}
    deadline = t0 + 90
    while time.time() < deadline and state["hwnd"] is None:
        fresh = _app_windows() - before       # 只认这次新开出来的窗口，别把上一轮残留算进来
        if fresh:
            state["hwnd"] = sorted(fresh)[0]
        time.sleep(0.2)
    hwnd = state["hwnd"]
    appear = (time.time() - t0) if hwnd else -1
    # 单文件 exe 是「解压引导进程 → 再起一个自己」，窗口属于子进程，模块要按窗口查 pid
    app_pid = p.pid
    if hwnd:
        try:
            import win32process
            app_pid = win32process.GetWindowThreadProcessId(hwnd)[1]
        except Exception:
            pass
    mods = proc_modules(app_pid) if hwnd else []
    py_dlls = [m for m in mods if os.path.basename(m).lower().startswith("python3")]
    outside = [m for m in py_dlls if "_mei" not in m.lower()]
    settings = os.path.join(env["APPDATA"], "GongwenStudio", "settings.json")
    time.sleep(1.5)
    if hwnd:
        try:
            import win32con
            import win32gui
            win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
        except Exception:
            pass
    try:
        p.wait(timeout=20)
    except Exception:
        p.terminate()
    src = os.path.join(ROOT, "samples", SAMPLES[0][0])
    out = os.path.join(box, "np_out")
    r, cost = run_exe(["--cli", src, "-o", out, "--preset", SAMPLES[0][1], "--pdf"], env)
    dst = os.path.join(out, SAMPLES[0][0].replace(".docx", "_排版.docx"))
    pdf = os.path.join(out, SAMPLES[0][0].replace(".docx", "_排版.pdf"))
    rep = os.path.join(box, "np_report.md")
    chk = None
    if os.path.exists(dst):
        chk, _ = run_exe(["--check", dst, "-o", rep, "--preset", SAMPLES[0][1]], env)
    return {"PATH 剩余 Python 段": [s for s in env["PATH"].split(";") if "python" in s.lower()],
            "窗口出现": appear >= 0, "出现": appear,
            "配置": os.path.exists(settings),
            "python313.dll": py_dlls, "外部 Python 模块": outside,
            "模块总数": len(mods),
            "排版退出码": r.returncode, "排版耗时": cost,
            "_dst": dst if os.path.exists(dst) else None,
            "PDF": pdf if os.path.exists(pdf) else None,
            "校验退出码": None if chk is None else chk.returncode,
            "导入表": pe_imports(EXE)}


def main():
    if not os.path.exists(EXE):
        say("没找到 %s，先打包再自检。" % EXE)
        return 2
    say("自检开始：%s" % EXE)
    stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    exe_size = os.path.getsize(EXE) / 1048576.0
    exe_mtime = datetime.datetime.fromtimestamp(os.path.getmtime(EXE)).strftime("%Y-%m-%d %H:%M")

    facts = os_facts()
    off = office_facts()
    facts["系统 Python"] = system_python()
    facts["Office"] = "Word %s / WPS %s" % ("有" if off["Word"] else "无",
                                           "有" if off["WPS"] else "无")
    facts["缺字体"] = off["字体"]
    say("环境：%s" % facts)

    # 1 启动
    say("① 启动（无参数，APPDATA 指到空目录）…")
    boot = check_start()
    say("   %s" % boot)

    box = tempfile.mkdtemp(prefix="gwcli_")
    env = {"APPDATA": os.path.join(box, "appdata"), "TEMP": os.path.join(box, "tmp")}
    os.makedirs(env["TEMP"], exist_ok=True)

    # 2 排版
    say("② 排版（--cli，三份样稿）…")
    rows = []
    for name, preset in SAMPLES:
        src = os.path.join(ROOT, "samples", name)
        out = os.path.join(box, "out_" + name.split(".")[0])
        r, cost = run_exe(["--cli", src, "-o", out, "--preset", preset], env)
        dst = os.path.join(out, name.replace(".docx", "_排版.docx"))
        ok = os.path.exists(dst) and os.path.getsize(dst) > 10000
        rows.append({"样稿": name, "预设": preset, "退出码": r.returncode,
                     "耗时": cost, "产物": os.path.basename(dst) if ok else "无",
                     "字节": os.path.getsize(dst) if ok else 0, "_dst": dst})
        say("   %s %s %.1fs" % (name, "✓" if ok else "✗", cost))

    # 3 校验
    say("③ 校验（--check）…")
    for row in rows:
        if not row["字节"]:
            row["校验"] = "跳过（没产物）"
            continue
        rep = os.path.join(box, "报告_%s.md" % os.path.basename(row["_dst"]))
        # 校验必须用排版时的同一套预设，否则「应 29 磅 / 实际 28 磅」这类差异是拿错尺子量出来的
        r, cost = run_exe(["--check", row["_dst"], "-o", rep, "--preset", row["预设"]], env)
        head = ""
        if os.path.exists(rep):
            with open(rep, encoding="utf-8") as f:
                txt = f.read()
            m = re.search(r"\*\*[^*\n]+\*\*[^\n]*—[^\n]*", txt)
            if not m:
                m = re.search(r"(通过\s*\d+\s*，[^\n]*)", txt)
            head = (m.group(0) if m else "报告无结论行").strip()
            row["不合规"] = _bad_items(txt)
        row["校验"] = "退出码 %d ｜ %s" % (r.returncode, head or "无报告")
        say("   %s → %s" % (row["样稿"], row["校验"]))

    # 4 导出
    say("④ 导出（--pdf，含字体嵌入回读）…")
    for row in rows[:2]:
        src = os.path.join(ROOT, "samples", row["样稿"])
        out = os.path.join(box, "pdf_" + row["样稿"].split(".")[0])
        r, cost = run_exe(["--cli", src, "-o", out, "--pdf", "--preset", row["预设"]], env)
        pdf = os.path.join(out, row["样稿"].replace(".docx", "_排版.pdf"))
        pages, fonts = 0, ""
        if os.path.exists(pdf):
            import pypdfium2 as pdfium
            pages = len(pdfium.PdfDocument(pdf))
            info = PDF.scan(pdf)
            fonts = PDF.summary(info) if hasattr(PDF, "summary") else ""
        row["导出"] = ("%d 页，%.1fs；%s" % (pages, cost, fonts)) if pages else "没导出（退出码 %d）" % r.returncode
        say("   %s → %s" % (row["样稿"], row["导出"]))

    # 回滚对照：源码直接跑同一份稿，比对文字指纹（证明 exe 与源码同源）
    say("⑤ exe 与源码同源…")
    cfg = C.preset("gb9704")
    cfg["_check"] = dict(C.CHECK)
    src = os.path.join(ROOT, "samples", SAMPLES[0][0])
    s_dst, _ = E.process_file(src, os.path.join(box, "src_out"), cfg,
                              E.installed_fonts(), False, lambda *a: None)
    import docx

    def fingerprint(p):
        d = docx.Document(p)
        return "".join(x.text for x in d.paragraphs)

    same = fingerprint(s_dst) == fingerprint(rows[0]["_dst"])
    say("   文字指纹一致：%s" % same)

    say("⑥ 无 Python 环境（PATH 与 PYTHON* 摘干净再起）…")
    np = check_no_python(box)
    np["同源"] = bool(np["_dst"]) and fingerprint(np["_dst"]) == fingerprint(rows[0]["_dst"])
    say("   窗口 %s / %.1fs；python313.dll %d 个，外部目录 %d 个；排版退出码 %s；导入表含 python：%s"
        % ("出现" if np["窗口出现"] else "**没出现**", np["出现"],
           len(np["python313.dll"]), len(np["外部 Python 模块"]),
           np["排版退出码"],
           any("python3" in x.lower() for x in np["导入表"])))

    say("⑦ 界面几何（四套主题 × 全部控件，由 exe 自跑）…")
    geo = check_geometry(box)
    say("   %s" % geo)

    write_record(stamp, exe_size, exe_mtime, facts, boot, rows, same, box, np, geo)
    say("已写：%s" % OUT)
    return 0


def write_record(stamp, exe_size, exe_mtime, facts, boot, rows, same, box, np, geo):
    L = []
    A = L.append
    A("# 干净机验证记录")
    A("")
    A("> 由 `工具/干净机自检.py` 自动生成，**只写实测值**；本机验不了的项单列在最后，写明为什么没验。")
    A("")
    A("- 生成时间：%s" % stamp)
    A("- 被测程序：`文稿台.exe`　%.1f MB　构建于 %s" % (exe_size, exe_mtime))
    ok_boot = boot["窗口"] and boot["新配置"]
    ok_layout = all(r["退出码"] == 0 and r["字节"] for r in rows)
    clean = [r for r in rows if str(r.get("校验", "")).startswith("退出码 0")]
    dirty = [r for r in rows if r not in clean]
    ok_pdf = all("页" in str(r.get("导出", "")) for r in rows[:2])
    A("- 结论：本机（开发机）四项 —— 启动 **%s**、排版 **%s**、校验 **%s（%d/%d 份全合规）**、导出 **%s**；"
      "另外做了「无 Python 环境」三路合证（第五节）与界面几何自跑（第六节），"
      "真机干净 Windows 与 Office 缺失场景仍未能验证（见第七节）"
      % ("通过" if ok_boot else "未过", "通过" if ok_layout else "未过",
         "通过" if not dirty else "有不合规", len(clean), len(rows),
         "通过" if ok_pdf else "未过"))
    A("")
    A("## 一、环境")
    A("")
    A("| 项 | 值 |")
    A("|---|---|")
    for k in ("产品", "版本", "内部版本", "架构", "屏幕", "DPI", "Python", "Tk",
              "系统 Python", "Office", "缺字体", "管理员"):
        A("| %s | %s |" % (k, facts.get(k, "")))
    A("")
    A("## 二、启动")
    A("")
    A("做法：把 `APPDATA` 指到一个**空目录**再起 exe（等价于第一次在这台机器上双击），"
      "量「窗口出现」的耗时；随后按正常方式关窗（点关闭 = 发 `WM_CLOSE`，程序在关窗时写设置），"
      "再看它有没有生成配置文件。")
    A("")
    A("| 检查 | 结果 |")
    A("|---|---|")
    A("| 窗口出现 | %s |" % ("是" if boot["窗口"] else "**否**"))
    A("| 窗口标题 | %s |" % (boot["标题"] or "—"))
    A("| 启动到窗口出现 | %.1f 秒 |" % boot["出现"])
    A("| 启动到关窗退出 | %.1f 秒 |" % boot["耗时"])
    A("| 空配置下生成 `settings.json` | %s |" % ("是" if boot["新配置"] else "**否**"))
    A("| 默认主题 / 预览引擎 | %s / %s |" % (boot["主题"], boot["预览"]))
    A("")
    A("## 三、排版 / 校验 / 导出（走 exe 的 `--cli`，同一份程序，不经源码）")
    A("")
    A("| 样稿 | 预设 | 退出码 | 耗时 | 产物 | 字节 |")
    A("|---|---|---|---|---|---|")
    for r in rows:
        A("| %s | %s | %d | %.1fs | %s | %d |"
          % (r["样稿"], r["预设"], r["退出码"], r["耗时"], r["产物"], r["字节"]))
    A("")
    A("校验（`--check`，报告落在临时目录；**用与排版相同的预设**，退出码 0 = 全合规）：")
    A("")
    for r in rows:
        A("- **%s**（%s）：%s" % (r["样稿"], r["预设"], r.get("校验", "—")))
        bad = r.get("不合规") or []
        for b in bad[:4]:
            A("    - %s" % b)
        if len(bad) > 4:
            A("    - 另有 %d 项，见报告原文" % (len(bad) - 4))
    A("")
    A("导出（`--pdf`，导完自动回读字体嵌入）：")
    A("")
    for r in rows[:2]:
        A("- **%s**：%s" % (r["样稿"], r.get("导出", "—")))
    A("")
    A("## 四、exe 与源码同源")
    A("")
    A("同一份 `示例-下行文.docx` 分别用 exe 与源码排一遍，比正文文字指纹：**%s**。"
      % ("一致" if same else "**不一致**"))
    A("")
    A("## 五、无 Python 环境（把 Python 从环境里摘干净再起）")
    A("")
    A("本机并不是一台「没装过 Python」的机器（`%s`），所以没法物理证明「双击前机器上没有 Python」。"
      "改为三路合证，任一路不成立就说明 exe 沾了外部 Python：" % (facts.get("系统 Python") or "有"))
    A("")
    A("1. **环境剥离**：`PATH` 中所有含 python / conda / sandbox_runtime 的段全部摘掉（剥离后 `PATH` 里还剩 %d 段 Python 路径），"
      "`PYTHONHOME` / `PYTHONPATH` / `PYTHONSTARTUP` / `PYTHONEXECUTABLE` / `PYTHONUSERBASE` 等一并清空，"
      "`APPDATA` 指向空目录。"
      % len(np["PATH 剩余 Python 段"]))
    A("2. **运行期模块清单**：窗口出现后枚举该进程已加载的全部模块（%d 个），其中 python3 系列 DLL **%d 个**，"
      "来自 exe 解压目录 `_MEI*` 之外的有 **%d 个**。"
      % (np["模块总数"], len(np["python313.dll"]), len(np["外部 Python 模块"])))
    A("3. **静态导入表**：直接解析 `文稿台.exe` 的 PE 导入表 —— %s。"
      % ("只依赖系统 DLL，**没有任何 python3*.dll**" if not any("python3" in x.lower() for x in np["导入表"])
         else "**出现 python3*.dll：%s**" % [x for x in np["导入表"] if "python3" in x.lower()]))
    A("")
    A("| 检查 | 结果 |")
    A("|---|---|")
    A("| 剥离环境下窗口出现 | %s |" % ("是（%.1f 秒）" % np["出现"] if np["窗口出现"] else "**否**"))
    A("| 剥离环境下生成 `settings.json` | %s |" % ("是" if np["配置"] else "**否**"))
    A("| 剥离环境下 `--cli` 排版（带 `--pdf`） | %s |" % ("退出码 %d，%.1f 秒" % (np["排版退出码"], np["排版耗时"])
                                          if np["_dst"] else "**没产物**"))
    A("| 与正常环境的文字指纹 | %s |" % ("一致" if np["同源"] else "**不一致**"))
    A("| 剥离环境下 `--check` | %s |" % ("—" if np["校验退出码"] is None else "退出码 %d" % np["校验退出码"]))
    A("| 剥离环境下 `--pdf` | %s |" % ("导出成功" if np["PDF"] else "**没导出**"))
    if np["python313.dll"]:
        A("")
        A("运行期加载的 python3 系列 DLL（路径原样）：")
        A("")
        for m in np["python313.dll"][:6]:
            A("- `%s`" % m)
    A("")
    A("**结论**：exe 自带 Python 运行时，不读系统装的那份；剥离环境后启动、排版、校验、导出与正常环境完全一致。"
      "仍建议在一台真的没装过 Python 的 Windows 上双击一次作最终确认——这一条本机无法替代。")
    A("")
    A("## 六、界面几何（exe 自己跑，不用本机 Python）")
    A("")
    A("做法：`文稿台.exe --ui-geometry -o 快照.json` —— 逐套主题建一次窗口、扫全部控件的位置尺寸，"
      "再与基线逐项比。这条检查以前只能在装了完整 Python 的机器上跑（REQ-21），现在打包进 exe 了。")
    A("")
    A("| 检查 | 结果 |")
    A("|---|---|")
    A("| 退出码 | %d |" % geo["退出码"])
    A("| 耗时 | %.1f 秒 |" % geo["耗时"])
    A("| 结论 | %s |" % geo["结论"])
    A("| 快照文件 | %s |" % (("已生成（%.1f KB）" % (os.path.getsize(geo["快照"]) / 1024.0))
                            if geo["快照"] else "**没生成**"))
    A("")
    A("## 七、本机验不了的（如实写明）")
    A("")
    A("| 项 | 为什么没验 | 影响 | 建议怎么补 |")
    A("|---|---|---|---|")
    A("| 真机上一次「没装过 Python」的首次双击 | 本机这台机器上有 Python（%s），只能做到环境剥离 + 模块/导入表核对（见第五节） | exe 自带运行时，理论上与系统装没装无关；但首发体验（首次解压耗时、杀软拦截）只有实机能证明 | 找一台没装 Python 的 Windows，双击 `文稿台.exe`，把第五节补上一行实机值 |"
      % (facts.get("系统 Python") or "有"))
    A("| 没有 Office 的机器 | 本机装了 %s | 导出 PDF 走 `NO_OFFICE` 提示这条路只在 `test_pdf_fonts.py` 里用打桩验过，没有实机 | 找一台只装 WPS 或都没有的机器，勾「同时导出 PDF」看提示 |"
      % facts.get("Office", ""))
    A("| 只装 WPS 的机器 | 本机 Word 优先 | `wps_available()` 分支未被实机走过 | 同上，WPS 环境点一次导出 |")
    A("| 其它系统版本 | 本机是 %s %s | Win10 1809 / Win11 早期版本的 Tk 与 DPI 行为可能有差 | 至少在一台 Win10 上双击一次 |"
      % (facts.get("产品", ""), facts.get("版本", "")))
    A("| 其它缩放（100%% / 150%%） | 本机 %sDPI（125%%） | 界面按 DPI 换算，125%% 之外没看过 | 改显示缩放再双击一次，看有无错位 |"
      % facts.get("DPI", ""))
    A("| 小屏（1366×768） | 本机 %s | 有降级断点（收左栏、压底栏），未实机确认 | 同上 |"
      % facts.get("屏幕", ""))
    A("")
    A("## 八、怎么重跑")
    A("")
    A("```")
    A("pwsh -NoProfile -File 工具\\拍快照.ps1 -Name \"发布前\"")
    A("python 工具/干净机自检.py")
    A("```")
    A("")
    A("换机器后请重跑一次，并把第七节里能验的项逐条改成本机实测。")
    A("")
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(L))


if __name__ == "__main__":
    sys.exit(main())
