# -*- coding: utf-8 -*-
"""F1 提权自更新安全闸专项测试（纯逻辑，不真装）。

背景（2026-12-24 用户报障）：本机账户是内置 Administrator，且 UAC
「管理员批准模式」= 没有定义 → 登录后所有进程天生 elevated。旧逻辑
`elevated and not allow_elevated_install` 一律拒绝，而「请以普通用户运行」
在该配置下根本无法执行，等于把更新功能永久关死，用户 4.1.8→4.1.9 升级失败。

修复后的语义（两道闸，任一挡住即放行）：
  闸一（真实防线）：替换脚本写出后立刻 `icacls /inheritance:r` 收窄 DACL。
                    成功 → 低权限进程无法再改写那个 .bat → 提权链断 → 放行。
  闸二（退路）：    闸一失败时，实测更新目录 ACL 是否真的存在低权限写入者。
                    有 → 拒绝；没有 → 放行。

本测试锁定的**防回归点**：
  1. ACL 解析必须认 `(RX,WD,AD)` 这种细粒度写权限（子串 `"(W)"` 判不出来）；
  2. 继承专用项 `(IO)` 不得算作对当前路径的授权（否则 C:\\Windows 被误判）；
  3. icacls 首行「路径 + 第一条 ACE」粘连不能污染主体名；
  4. 加固后脚本的 DACL 只剩 SYSTEM/Administrators/本用户；
  5. elevated + 无低权限写入者 → 不再拒绝（本次 bug 的直接回归）。

用法：py -3.12 tests\\test_f1_elevated_update.py
"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

_HERE = os.path.dirname(os.path.abspath(__file__))
_SRC = os.path.join(os.path.dirname(_HERE), "src")
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

from wengao.infra import app_updater as A  # noqa: E402

FAILS = []
OKS = 0
TMP = tempfile.mkdtemp(prefix="f1elev-")


def ok(name, cond, detail=""):
    global OKS
    if cond:
        OKS += 1
        print("  ok   %s" % name)
    else:
        FAILS.append(name)
        print("  FAIL %s  %s" % (name, detail))


def _icacls(path, *args):
    return subprocess.run(["icacls", str(path)] + list(args),
                          capture_output=True, text=True, errors="replace")


# ---------------------------------------------------------------- 权限原子解析
def test_perm_atoms():
    print("[1] 权限串解析")
    a = A._perm_atoms("(OI)(CI)(IO)(F)")
    ok("拆出 (OI)(CI)(IO)(F)", a == {"OI", "CI", "IO", "F"}, str(a))
    a = A._perm_atoms("(RX,WD,AD)")
    ok("拆出 (RX,WD,AD)", a == {"RX", "WD", "AD"}, str(a))
    # 关键：`(W)` 不在这个集合里，但 WD 就是写权限
    ok("(RX,WD,AD) 不含独立 W 原子", "W" not in a, str(a))
    ok("(RX,WD,AD) 命中写权限集合",
       bool(A._perm_atoms("(RX,WD,AD)") & A._PERM_WRITE))
    ok("(RX) 不命中写权限", not (A._perm_atoms("(RX)") & A._PERM_WRITE))
    ok("(GR,GE) 不命中写权限", not (A._perm_atoms("(GR,GE)") & A._PERM_WRITE))
    ok("(M,DC) 命中写权限", bool(A._perm_atoms("(M,DC)") & A._PERM_WRITE))


# ---------------------------------------------------------------- 解析器（喂固定文本）
class _FakeProc:
    def __init__(self, stdout, returncode=0):
        self.stdout = stdout
        self.stderr = ""
        self.returncode = returncode


def _run_with_icacls(fake_out):
    """在「icacls 返回 fake_out」的前提下执行 func，返回结果。

    为什么要喂固定文本而不是造真实 ACL：`icacls /grant *S-1-3-0:...` 这类操作
    会被系统改写成别的显示名（实测变成 `OWNER RIGHTS`），造出来的东西和想测的
    不是一回事。解析器是纯文本函数，直接喂文本才测得准、跑得也快。
    `whoami` 等其它命令仍走真实 subprocess。
    """
    real_run = A.subprocess.run

    def fake_run(cmd, *a, **kw):
        try:
            first = str(cmd[0]).lower()
        except Exception:
            first = ""
        if first.endswith("icacls.exe"):
            return _FakeProc(fake_out)
        return real_run(cmd, *a, **kw)

    A.subprocess.run = fake_run
    try:
        return A._acl_entries("X:\\probe")
    finally:
        A.subprocess.run = real_run


def test_parser():
    print("[2] 解析器（固定 icacls 文本）")

    # 首行「路径 + 第一条 ACE」粘连 + 继承专用 (IO) 项 + 细粒度写权限
    text = (
        "C:\\Windows NT SERVICE\\TrustedInstaller:(F)\r\n"
        "           NT AUTHORITY\\SYSTEM:(M)\r\n"
        "           BUILTIN\\Administrators:(M)\r\n"
        "           CREATOR OWNER:(OI)(CI)(IO)(F)\r\n"
        "           NT AUTHORITY\\INTERACTIVE:(OI)(CI)(IO)(M,DC)\r\n"
        "           BUILTIN\\Users:(RX)\r\n"
    )
    entries = _run_with_icacls(text)
    names = [n for n, _p in entries]
    perms = dict(entries)

    ok("首行路径未污染主体名",
       not any(n.startswith("c:") or n == "c" for n in names), str(names))
    ok("首行主体名正确",
       "nt service\\trustedinstaller" in names, str(names))
    ok("CREATOR OWNER 的 (IO) 项被剔除",
       not any("creator owner" in n for n in names), str(names))
    ok("INTERACTIVE 的 (IO) 项也被剔除",
       not any("interactive" in n for n in names), str(names))
    ok("保留非 (IO) 的 SYSTEM",
       perms.get("nt authority\\system", "").find("(M)") >= 0, str(entries))
    ok("保留只读的 Users（不该被过滤，判定时自会跳过）",
       "builtin\\users" in names, str(names))

    # 继承专用项若不被剔除，就会把系统目录误判成「有低权限写入者」
    real_run = A.subprocess.run

    def only_system(fake_out):
        def fake_run(cmd, *a, **kw):
            try:
                first = str(cmd[0]).lower()
            except Exception:
                first = ""
            if first.endswith("icacls.exe"):
                return _FakeProc(fake_out)
            return real_run(cmd, *a, **kw)
        return fake_run

    A.subprocess.run = only_system(
        "C:\\Windows NT SERVICE\\TrustedInstaller:(F)\r\n"
        "           CREATOR OWNER:(OI)(CI)(IO)(F)\r\n"
        "           BUILTIN\\Users:(RX)\r\n")
    try:
        verdict = A._has_untrusted_writer(["C:\\Windows"])
    finally:
        A.subprocess.run = real_run
    ok("只有 CREATOR OWNER(IO) + Users(RX) → 判为安全", not verdict)

    # 细粒度写权限必须被认出来（老代码用子串 "(W)" 判断，这里会漏）
    A.subprocess.run = only_system("X:\\probe BUILTIN\\Users:(RX,WD,AD)\r\n")
    try:
        verdict = A._has_untrusted_writer(["C:\\Windows"])
    finally:
        A.subprocess.run = real_run
    ok("Users:(RX,WD,AD) → 判为危险（细粒度写权限）", verdict)


# ---------------------------------------------------------------- 真危险/真安全
def test_writer_detection():
    print("[4] 低权限写入者识别")
    safe = os.path.join(TMP, "safe")
    os.makedirs(safe)
    sid = A._current_user_sid()
    _icacls(safe, "/inheritance:r", "/grant:r",
            "*S-1-5-18:F", "*S-1-5-32-544:F", "*%s:F" % sid)
    ok("仅 SYSTEM/Administrators/本人 → 安全",
       not A._has_untrusted_writer([safe]), str(A._acl_entries(safe)))

    opend = os.path.join(TMP, "open")
    os.makedirs(opend)
    _icacls(opend, "/grant", "*S-1-1-0:(OI)(CI)M")
    ok("Everyone:(M) → 危险",
       A._has_untrusted_writer([opend]), str(A._acl_entries(opend)))

    # 细粒度写权限：只有 WD/AD，没有独立的 (W)/(M)/(F)
    fine = os.path.join(TMP, "fine")
    os.makedirs(fine)
    _icacls(fine, "/grant", "*S-1-5-4:(RX,WD,AD)")
    ok("INTERACTIVE:(RX,WD,AD) → 危险（老代码漏判）",
       A._has_untrusted_writer([fine]), str(A._acl_entries(fine)))

    ok("不存在的路径 → 安全（跳过，不误报）",
       not A._has_untrusted_writer([os.path.join(TMP, "nope")]))


# ---------------------------------------------------------------- 加固效果
def test_harden_bat():
    print("[5] 替换脚本 ACL 加固")
    opend = os.path.join(TMP, "open2")
    os.makedirs(opend)
    _icacls(opend, "/grant", "*S-1-1-0:(OI)(CI)M")
    bat = os.path.join(opend, "apply_update_test.bat")
    with open(bat, "w", encoding="ascii") as f:
        f.write("@echo off\r\n")
    ok("加固前 bat 可被 Everyone 改写 → 危险",
       A._has_untrusted_writer([bat]))

    logs = []
    good = A._harden_apply_bat(bat, log=logs.append)
    ok("加固返回 True", good, str(logs))
    ok("加固后判为安全", not A._has_untrusted_writer([bat]),
       str(A._acl_entries(bat)))

    entries = A._acl_entries(bat)
    names = {n for n, _p in entries}
    ok("加固后只剩 3 个主体", len(entries) == 3, str(entries))
    ok("含 SYSTEM", any("system" in n for n in names), str(names))
    ok("含 Administrators", any("administrators" in n for n in names), str(names))
    ok("无 Everyone", not any("everyone" in n for n in names), str(names))
    ok("无 INTERACTIVE/Users", not any(
        ("interactive" in n) or n.endswith("\\users") for n in names), str(names))

    # 文件内容仍可正常读取（加固不应破坏可执行性）
    ok("加固后文件仍存在", os.path.isfile(bat))

    # ── N02 ①：提权场景**绝不授当前用户** ─────────────────────────────
    # 这是整项整改的关键。UAC 拆分令牌下"中完整性进程"和"提权进程"共享同一个
    # 用户 SID，把 `*<当前用户SID>:F` 授回去 = 同用户的普通进程照样能改写这个
    # bat，而它随后由 elevated cmd 执行 —— 等于什么都没堵。
    # 所以提权时必须只剩 SYSTEM + Administrators。
    el = os.path.join(TMP, "harden_elev")
    os.makedirs(el)
    bat_el = os.path.join(el, "apply_update_elev.bat")
    # 必须先建出文件：icacls 对不存在的路径返回退出码 2（"处理 1 个文件时失败"），
    # 加固会直接失败，后面所有断言都变成在测"没文件"这个无关结论。
    with open(bat_el, "w", encoding="ascii") as f:
        f.write("@echo off\r\n")
    logs_el = []
    ok_el = A._harden_apply_bat(A.Path(bat_el),
                                log=logs_el.append, elevated=True)
    entries_el = A._acl_entries(bat_el)
    names_el = {n for n, _p in entries_el}
    me = (A._self_name() or "").lower()
    my_sid = (A._current_user_sid() or "").lower()
    ok("提权加固返回 True", ok_el, str(logs_el))
    ok("提权加固后只剩 2 个主体（SYSTEM + Administrators）",
       len(entries_el) == 2, str(entries_el))
    ok("提权加固后**不含当前用户名**（关键：拆分子令牌共享同一 SID）",
       not (me and any(n == me for n in names_el)), str(names_el))
    ok("提权加固后**不含当前用户 SID**",
       not (my_sid and any(my_sid in n for n in names_el)), str(names_el))
    ok("提权加固后无 Everyone/Users/INTERACTIVE", not any(
        ("everyone" in n) or n.endswith("\\users") or ("interactive" in n)
        for n in names_el), str(names_el))
    ok("提权回读校验通过", A._verify_hardened_acl(bat_el, elevated=True)[0])

    # 非提权必须保留本用户，否则连自己都改不了
    pl_dir = os.path.join(TMP, "harden_plain")
    os.makedirs(pl_dir)
    bat_pl = os.path.join(pl_dir, "apply_update_plain.bat")
    with open(bat_pl, "w", encoding="ascii") as f:
        f.write("@echo off\r\n")
    A._harden_apply_bat(A.Path(bat_pl), elevated=False)
    names_pl = {n for n, _p in A._acl_entries(bat_pl)}
    ok("非提权加固后仍保留当前用户（否则自己也改不了）",
       bool(me) and any(n == me for n in names_pl), str(names_pl))

    # ── N02 ③：回读校验必须 fail-closed ──────────────────────────────
    # 读不到 DACL 时不能"没意见"，必须判不通过。
    ok("读不到 DACL → 回读校验不通过（fail-closed）",
       A._verify_hardened_acl(Path(os.path.join(TMP, "not-exist-xyz.bat")),
                              elevated=True)[0] is False)

    # 继承没断干净必须判不通过
    inh = os.path.join(TMP, "inherit")
    os.makedirs(inh)
    bat_inh = os.path.join(inh, "apply_update_inh.bat")
    with open(bat_inh, "w", encoding="ascii") as f:
        f.write("@echo off\r\n")
    _icacls(inh, "/grant", "*S-1-1-0:(OI)(CI)M")
    # 不调 /inheritance:r，让继承项留在 bat 上
    _icacls(bat_inh, "/grant", "*S-1-5-18:F")
    ver_inh = A._verify_hardened_acl(A.Path(bat_inh), elevated=False)
    ok("存在继承来的 ACE → 回读校验不通过",
       ver_inh[0] is False and "继承" in ver_inh[1], str(ver_inh))


# ---------------------------------------------------------------- 环境前提
def test_env_facts():
    print("[6] 本机环境事实（仅记录，不作断言失败依据）")
    print("       elevated = %s" % A._is_process_elevated())
    print("       self     = %s" % A._self_name())
    print("       sid      = %s" % A._current_user_sid())
    ok("能取到当前用户 SID", bool(A._current_user_sid()), A._current_user_sid())
    ok("能取到 DOMAIN\\\\user 形式用户名",
       "\\" in A._self_name(), A._self_name())


# ---------------------------------------------------------------- 策略层（v1.5 合并后）
def _mk_updater(**kw):
    base = dict(
        app_name="WengaoTai",
        current_version="4.1.10",
        exe_name="文稿台.exe",
        manifest_urls=["https://example.com/update/latest.json"],
        trusted_keys={"d45138d83305519a":
                      "0c52724851050cf0e5859227bfd56bab362b693c45a5de7821731503af1cdde2"},
        log=lambda _m: None,
    )
    base.update(kw)
    return A.AutoUpdater(**base)


def test_policy():
    print("[7] 更新策略（默认 balanced / strict 全硬拒绝）")
    u = _mk_updater()
    ok("默认是 balanced 预设",
       u.policy == A.UpdatePolicy(elevated_install="warn",
                                 protected_install_dir="warn",
                                 rollback_guard="warn"), str(u.policy))
    ok("兼容属性 allow_elevated_install=True（warn 视为允许）",
       u.allow_elevated_install is True)
    ok("兼容属性 allow_rollback=True（warn 视为允许）", u.allow_rollback is True)

    u = _mk_updater(policy="strict")
    ok("strict: elevated=block", u.policy.elevated_install == "block")
    ok("strict: allow_elevated_install=False", u.allow_elevated_install is False)
    ok("strict: allow_rollback=False", u.allow_rollback is False)

    u = _mk_updater(allow_elevated_install=False)
    ok("旧参数 allow_elevated_install=False → block",
       u.policy.elevated_install == "block")
    u = _mk_updater(allow_rollback=False)
    ok("旧参数 allow_rollback=False → rollback_guard=block",
       u.policy.rollback_guard == "block")

    u = _mk_updater(policy={"elevated_install": "block"})
    ok("字典式部分配置以 balanced 为底（rollback 仍 warn）",
       u.policy.elevated_install == "block" and u.policy.rollback_guard == "warn",
       str(u.policy))

    bad_rejected = 0
    for bad in ("loose", {"elevated_install": "maybe"}, 123):
        try:
            _mk_updater(policy=bad)
        except ValueError:
            bad_rejected += 1
    ok("非法 policy 一律 ValueError（不静默降级）", bad_rejected == 3, bad_rejected)

    ok("_bat_hardened 默认 False（从宽失败）", _mk_updater()._bat_hardened is False)


# ---------------------------------------------------------------- 提权预检回归
def test_elevated_precheck():
    print("[8] 提权预检（本次 bug 的直接回归点）")
    old_frozen = getattr(sys, "frozen", None)
    u = _mk_updater(policy="balanced")
    u.app_dir = TMP  # 绕开「安装目录受保护」这条无关检查
    staging = os.path.join(u.work_dir, "staging")
    os.makedirs(staging, exist_ok=True)
    with open(os.path.join(staging, u.exe_name), "wb") as f:
        f.write(b"MZ")
    sys.frozen = True
    try:
        raised = None
        try:
            u._check_install_preconditions(Path(staging))
        except Exception as exc:  # noqa: BLE001
            raised = exc
        # 关键：不得再以「进程提权」为理由拒绝（用户截图里的原始报错）
        msg = str(raised) if raised else ""
        ok("balanced 下不因「进程提权」直接拒绝",
           "管理员权限运行" not in msg and "提权" not in msg,
           type(raised).__name__ + ": " + msg[:120])
        if A._is_process_elevated():
            ok("预检把提权判定推迟到加固之后（_elevated_pending=True）",
               u._elevated_pending is True)

        # strict 必须仍然硬拒绝 —— 安全不允许被这次修复削弱
        us = _mk_updater(policy="strict")
        us.app_dir = TMP
        st2 = os.path.join(us.work_dir, "staging")
        os.makedirs(st2, exist_ok=True)
        with open(os.path.join(st2, us.exe_name), "wb") as f:
            f.write(b"MZ")
        if A._is_process_elevated():
            blocked = False
            try:
                us._check_install_preconditions(Path(st2))
            except A.UpdateError as exc:
                blocked = "管理员权限" in str(exc)
            ok("strict 下 elevated 仍被硬拒绝", blocked)
        else:
            print("  skip 当前进程非 elevated，strict 提权分支不适用")
    finally:
        if old_frozen is None:
            if hasattr(sys, "frozen"):
                delattr(sys, "frozen")
        else:
            sys.frozen = old_frozen


# ---------------------------------------------------------------- install 全链路
_REAL_POPEN = A.subprocess.Popen
_SPY = {}


class _DummyProc:
    pid = 0
    returncode = None

    def poll(self):
        return None

    def wait(self, timeout=None):
        return 0


def _spy_popen(args, *a, **kw):
    """只拦「启动替换脚本」那一次，其余（subprocess.run 内部）原样转给真 Popen。

    **踩过的坑**：第一版做成类 + `__getattr__` 转发，结果 `subprocess.run()` 里的
    `with Popen(...) as p` 找不到 `__enter__`（特殊方法是按类型查的，不走
    `__getattr__`），于是 `whoami`/`icacls` 全失效 → SID 取不到 → 加固被判失败，
    整条链的结论与真实行为完全相反。用函数 + 参数类型区分（字符串=启动脚本，
    list=run 内部）才可靠。
    """
    if isinstance(args, str):
        _SPY.clear()
        _SPY.update(kw)
        _SPY["_cmdline"] = args
        return _DummyProc()
    return _REAL_POPEN(args, *a, **kw)


def _run_install(u, staging):
    _SPY.clear()
    A.subprocess.Popen = _spy_popen
    try:
        u._install(staging, restart=False)
        return None, dict(_SPY)
    except Exception as exc:  # noqa: BLE001
        return exc, dict(_SPY)
    finally:
        A.subprocess.Popen = _REAL_POPEN


def _mk_installable(app_dir, work_dir, policy="balanced"):
    # current_version 必须是 4.1.9：manifest 目标 4.1.10 才「更高」，否则会被
    # `_install` 里「目标版本不高于当前版本」这一条先拦掉，测不到后面的逻辑。
    u = _mk_updater(policy=policy, current_version="4.1.9")
    u.app_dir = Path(app_dir)
    u.work_dir = Path(work_dir)
    # state_file/backup_dir/result_file/lock_file 都在 __init__ 里按原 work_dir 定死
    u.state_file = u.work_dir / "state.json"
    u.backup_dir = u.work_dir / "backup"
    u.result_file = u.work_dir / "update_result.txt"
    u.lock_file = u.work_dir / "instance.lock"
    u._manifest = {"version": "4.1.10", "url": "https://example.com/x.zip",
                   "sha256": "0" * 64, "size": 1, "exe": u.exe_name, "notes": "",
                   "mandatory": False}
    st = u.work_dir / "staging"
    st.mkdir(parents=True, exist_ok=True)
    (st / u.exe_name).write_bytes(b"MZ")
    return u, st


def test_install_chain():
    print("[9] install() 全链路（加固 → 判定 → 起脚本）")
    old_frozen = getattr(sys, "frozen", None)
    sys.frozen = True
    try:
        # -- 加固成功：必须置 _bat_hardened 且子进程参数正确
        app = Path(TMP) / "app_ok"
        work = Path(TMP) / "work_ok"
        app.mkdir()
        work.mkdir()
        u, st = _mk_installable(app, work)
        raised, kw = _run_install(u, st)
        ok("加固成功后 _install 不抛", raised is None,
           type(raised).__name__ + ": " + (str(raised)[:120] if raised else ""))
        ok("_bat_hardened 被置 True", u._bat_hardened is True)
        if kw:
            cf = kw.get("creationflags", 0)
            ok("creationflags 含 CREATE_NO_WINDOW",
               bool(cf & getattr(A.subprocess, "CREATE_NO_WINDOW", 0)), cf)
            ok("creationflags 不含 DETACHED_PROCESS（否则弹黑框）",
               not (cf & getattr(A.subprocess, "DETACHED_PROCESS", 0)), cf)
            ok("传了 startupinfo（隐藏窗口）", kw.get("startupinfo") is not None)
            env = kw.get("env") or {}
            ok("子进程环境已剔除 PyInstaller 变量",
               not any(str(k).upper().startswith(("_PYI_", "PYI_"))
                       for k in env))
            ok("命令行走系统 cmd.exe 绝对路径",
               "system32" in str(kw.get("_cmdline", "")).lower())
        else:
            ok("捕获到 Popen 调用", False, "没拦到启动替换脚本的调用")

        # -- 加固失败 + 提权：一律拒绝（N02 fail-closed，与"有没有低权限写入者"无关）
        #
        # 旧语义是「加固失败后再实测有没有低权限写入者，有才拒绝」，那是个
        # fail-open 的退路：判不了就当没事。N02 改成提权场景一律拒绝。
        # 这里特意把工作目录 ACL 放开成 Everyone 可写，模拟最坏情况；
        # 但即便 ACL 干净，提权场景也必须拒绝——所以下面还有一个干净目录的对照。
        app2 = Path(TMP) / "app_bad"
        work2 = Path(TMP) / "work_bad"
        app2.mkdir()
        work2.mkdir()
        _icacls(work2, "/grant", "*S-1-1-0:(OI)(CI)M")
        u2, st2 = _mk_installable(app2, work2)
        real_harden = A._harden_apply_bat
        A._harden_apply_bat = lambda bat, log=None, elevated=False: False
        try:
            raised2, _ = _run_install(u2, st2)
        finally:
            A._harden_apply_bat = real_harden
        ok("加固失败且存在低权限写入者 → 拒绝",
           isinstance(raised2, A.UpdateError), type(raised2).__name__)
        # 文案改了：旧版说"低权限写入者"，新版说"无法确认替换脚本已加固"。
        # 后者更准确——拒绝的理由是"判据不足"，不是"检测到了谁"。
        ok("拒绝文案说明是「无法确认加固」（fail-closed）",
           raised2 is not None and "无法确认替换脚本已加固" in str(raised2),
           str(raised2)[:140] if raised2 else "未抛出")
        ok("拒绝文案给出可执行的处置建议",
           raised2 is not None and "ACL 收窄到" in str(raised2),
           str(raised2)[:140] if raised2 else "未抛出")
        ok("加固失败时脚本仍被写出（内容写入与加固成败解耦）",
           raised2 is not None and any(work2.glob("apply_update_*.bat")),
           str(list(work2.glob("apply_update_*.bat"))))

        # -- 加固失败 + 提权 + 目录 ACL 干净：仍然拒绝（不能靠"看起来没事"放行）
        sealed = Path(TMP) / "sealed"
        sealed.mkdir()
        work3 = sealed / "work"
        work3.mkdir()
        sid = A._current_user_sid()
        for d in (work3, sealed):
            _icacls(d, "/inheritance:r", "/grant:r",
                    "*S-1-5-18:F", "*S-1-5-32-544:F", "*%s:F" % sid)
        app3 = Path(TMP) / "app_fine"
        app3.mkdir()
        u3, st3 = _mk_installable(app3, work3)
        A._harden_apply_bat = lambda bat, log=None, elevated=False: False
        try:
            raised3, _ = _run_install(u3, st3)
        finally:
            A._harden_apply_bat = real_harden
        ok("加固失败 + 提权 + 目录 ACL 干净 → 仍拒绝（fail-closed，不退化为 fail-open）",
           isinstance(raised3, A.UpdateError), str(raised3)[:140] if raised3 else "未抛出")

        # -- 加固失败 + **非提权**：必须放行
        # 非提权没有权限边界（谁都只能是自己），加固失败不构成风险。这一条是
        # 防止 fail-closed 矫枉过正：若这里被拒绝，普通用户的更新功能就废了。
        app4 = Path(TMP) / "app_plain"
        work4 = Path(TMP) / "work_plain"
        app4.mkdir()
        work4.mkdir()
        u4, st4 = _mk_installable(app4, work4)
        real_elev = A._is_process_elevated
        A._is_process_elevated = lambda: False
        A._harden_apply_bat = lambda bat, log=None, elevated=False: False
        try:
            raised4, kw4 = _run_install(u4, st4)
        finally:
            A._harden_apply_bat = real_harden
            A._is_process_elevated = real_elev
        ok("加固失败 + 非提权 → 放行（否则普通用户无法更新）",
           raised4 is None, str(raised4)[:140] if raised4 else "")
        ok("非提权放行时确实启动了替换脚本", bool(kw4), "没拦到 Popen")
        ok("非提权放行后 _bat_hardened 保持 False（如实反映未加固）",
           u4._bat_hardened is False)

        # -- SID 取不到时的兜底（本轮新增）
        real_sid = A._current_user_sid
        A._current_user_sid = lambda: ""
        try:
            bat = Path(TMP) / "fallback.bat"
            bat.write_text("@echo off\r\n", encoding="utf-8")
            fb = A._harden_apply_bat(bat, log=lambda _m: None)
        finally:
            A._current_user_sid = real_sid
        ok("SID 取不到时用 DOMAIN\\\\user 兜底仍能加固", fb is True)
        ok("兜底后 Everyone 已不在 ACL 中",
           not any("everyone" in n for n, _p in A._acl_entries(bat)),
           str(A._acl_entries(bat)))
    finally:
        if old_frozen is None:
            if hasattr(sys, "frozen"):
                delattr(sys, "frozen")
        else:
            sys.frozen = old_frozen


# ---------------------------------------------------------------- 主流程
def main():
    try:
        test_perm_atoms()
        test_parser()
        test_writer_detection()
        test_harden_bat()
        test_env_facts()
        test_policy()
        test_elevated_precheck()
        test_install_chain()
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    print("")
    if FAILS:
        print("失败 %d 项：" % len(FAILS))
        for n in FAILS:
            print("  - %s" % n)
        return 1
    print("全部通过（%d 项断言）" % OKS)
    return 0


if __name__ == "__main__":
    sys.exit(main())
