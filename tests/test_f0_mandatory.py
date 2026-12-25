# -*- coding: utf-8 -*-
"""F0 强制更新硬拦截专项测试（不打开真实窗口，纯逻辑 + 状态机）。

覆盖报告第 5.5 节的清单/版本、缓存、弹窗按钮、关闭拦截、启动门禁、数据保护、
普通更新回归七组用例。GUI 真机验收另见 tests/跑回归.ps1 的强制更新冒烟。

用法：py -3.12 tests\test_f0_mandatory.py
"""
import json
import os
import shutil
import sys
import tempfile

_HERE = os.path.dirname(os.path.abspath(__file__))
_SRC = os.path.join(os.path.dirname(_HERE), "src")
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

from wengao.infra import gw_update as U  # noqa: E402

# 数据根指到临时目录，绝不碰真实 data/（数据根只认覆盖文件，这里直接替换 config_dir）
_TMP_ROOT = tempfile.mkdtemp(prefix="f0-")
_TMP_CFG = os.path.join(_TMP_ROOT, "config")
os.makedirs(_TMP_CFG, exist_ok=True)
U.P.config_dir = lambda: _TMP_CFG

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


def _next_version(base):
    """推算一个**严格高于本机**的版本号。

    断言里凡是要表达「版本比本机新」的地方，都必须用它，不许写死数字：
    写死的版本号一旦升版就会变成「等于本机」，让 `x < x` 不成立的断言
    侥幸通过——2026-12-24 的强制更新回归就是这么被盖住的。
    """
    parts = str(base).split(".")
    try:
        nums = [int(p) for p in parts[:3]]
    except ValueError:
        return "99.0.0"
    while len(nums) < 3:
        nums.append(0)
    nums[-1] += 1
    return ".".join(str(n) for n in nums)


# ---------------------------------------------------------------- 版本工具
def test_version_helpers():
    print("[1] 版本工具")
    eq("合法版本 4.2.0", U._valid_version("4.2.0"), "4.2.0")
    eq("带 v 前缀", U._valid_version("v4.2.0"), "4.2.0")
    eq("预发布版", U._valid_version("4.2.0-beta.1"), "4.2.0-beta.1")
    eq("非法版本 abc", U._valid_version("abc"), "")
    eq("两段版本 4.2", U._valid_version("4.2"), "")
    eq("空值", U._valid_version(None), "")
    eq("尾部垃圾", U._valid_version("4.2.0.1"), "")
    ok("4.1.9 < 4.2.0", U._version_lt("4.1.9", "4.2.0"))
    ok("4.2.0 不小于 4.2.0", not U._version_lt("4.2.0", "4.2.0"))
    ok("4.10.0 > 4.9.0（数值比较）", not U._version_lt("4.10.0", "4.9.0"))
    ok("非法版本按不锁处理", not U._version_lt("abc", "4.2.0"))
    ok("正式版 > 同号预发布", not U._version_lt("4.2.0", "4.2.0-beta.1"))


# ---------------------------------------------------------------- 缓存读写
def test_cache():
    print("[2] required_update.json 缓存")
    path = U._required_file()
    ok("缓存路径在 config 下", path.replace("\\", "/").endswith("/config/required_update.json"),
       path)
    if os.path.isfile(path):
        os.remove(path)

    class FakeApp:
        root = None

    mgr = U.UpdateManager(FakeApp(), log=lambda *a, **k: None)
    eq("无缓存时 required 为空", mgr.required_min_version(), "")
    ok("无缓存时非强制", not mgr.is_mandatory())

    ok("写入 4.2.0 成功", mgr._save_required("4.2.0", "4.2.0"))
    ok("缓存文件存在", os.path.isfile(path))
    data = json.load(open(path, encoding="utf-8"))
    eq("schema_version", data.get("schema_version"), U._REQUIRED_SCHEMA)
    eq("min_version", data.get("min_version"), "4.2.0")
    ok("saved_at 有值", bool(data.get("saved_at")))
    ok("无残留 .tmp", not os.path.isfile(path + ".tmp"))

    # 跨实例读取 = 模拟重启
    mgr2 = U.UpdateManager(FakeApp(), log=lambda *a, **k: None)
    eq("重启后仍读到 4.2.0", mgr2.required_min_version(), "4.2.0")
    ok("重启后仍是强制态", mgr2.is_mandatory())

    ok("非法版本不写入", not mgr2._save_required("abc"))

    # 损坏 JSON 不锁死
    with open(path, "w", encoding="utf-8") as f:
        f.write("{ not json")
    mgr3 = U.UpdateManager(FakeApp(), log=lambda *a, **k: None)
    eq("坏 JSON 按无缓存处理", mgr3.required_min_version(), "")
    ok("坏 JSON 不锁死用户", not mgr3.is_mandatory())

    # 版本号非法
    json.dump({"schema_version": U._REQUIRED_SCHEMA, "min_version": "abc"},
              open(path, "w", encoding="utf-8"))
    eq("缓存里版本非法 → 空", mgr3.required_min_version(), "")

    # schema 不识
    json.dump({"schema_version": 99, "min_version": "4.2.0"},
              open(path, "w", encoding="utf-8"))
    eq("schema 不识 → 空", mgr3.required_min_version(), "")

    # 当前版本已满足 → 自动清除
    json.dump({"schema_version": U._REQUIRED_SCHEMA, "min_version": "1.0.0"},
              open(path, "w", encoding="utf-8"))
    mgr4 = U.UpdateManager(FakeApp(), log=lambda *a, **k: None)
    eq("已满足的旧要求 → 空", mgr4.required_min_version(), "")
    ok("已满足时缓存被清掉", not os.path.isfile(path))

    # ---------------------------------------------------------------
    # 2026-12-24 存量坏缓存自愈（schema 1 → 2）
    #
    # schema=1 期间，普通更新清单里「高于本机的 version」会被误写成最低版本
    # 要求。已经中招的机器，缓存里就躺着 `{schema 1, min_version: <高于本机>}`。
    # 如果只改落盘逻辑、不动 schema，`required_min_version()` 读到它照样
    # 返回非空 → 启动继续弹强制窗，用户**永远出不来**（本机版本确实低于它，
    # 没有自愈路径，只能重装）。
    #
    # 所以 schema 升到 2，旧缓存一律视为不可信并删除。这条断言就是验收该行为。
    json.dump({"schema_version": 1, "min_version": "999.0.0",
               "source_version": "999.0.0", "saved_at": "2026-12-24T09:32:18Z"},
              open(path, "w", encoding="utf-8"))
    mgr5 = U.UpdateManager(FakeApp(), log=lambda *a, **k: None)
    eq("schema 1 坏缓存 → 不生效", mgr5.required_min_version(), "")
    ok("schema 1 坏缓存 → 文件被删", not os.path.isfile(path))
    ok("schema 1 坏缓存 → 不再强制", not mgr5.is_mandatory())

    # _clear_required 幂等
    mgr4._clear_required()
    ok("清除不存在的缓存不报错", True)


# ---------------------------------------------------------------- 清单落盘
def test_remember():
    print("[3] 清单 → 缓存")
    path = U._required_file()

    class FakeApp:
        root = None

    mgr = U.UpdateManager(FakeApp(), log=lambda *a, **k: None)
    if os.path.isfile(path):
        os.remove(path)

    # 「比本机新」的版本号一律推算，不写死（理由见 _next_version 的 docstring）
    newer = _next_version(U.CFG.APP_VERSION)

    mgr._remember_manifest_mandatory({"version": "4.2.0", "mandatory": True,
                                      "min_version": "4.2.0"})
    eq("强制清单写入 min_version", mgr.required_min_version(), "4.2.0")

    # 注意：这条**必须保留**，它跟 2026-12-24 那次修复不冲突。
    # `mandatory=True` 说明清单自己已经声称「必须装」，此时 `min_version`
    # 缺失用 `version` 兜底是正当的（不兜底就无从知道该拦到哪个版本）。
    # 有问题的兜底在**非强制**分支——见下面「version 高于本机但未声明要求」。
    mgr._clear_required()
    mgr._remember_manifest_mandatory({"version": newer, "mandatory": True})
    eq("强制清单缺 min_version → 用 version 兜底", mgr.required_min_version(), newer)

    mgr._clear_required()
    mgr._remember_manifest_mandatory({"version": "1.0.0", "mandatory": True,
                                      "min_version": "1.0.0"})
    eq("要求已被当前版本满足则不落盘", mgr.required_min_version(), "")

    mgr._save_required("4.2.0")
    mgr._remember_manifest_mandatory({"version": "4.2.0", "mandatory": False,
                                      "min_version": "4.2.0"})
    eq("非强制清单不清除未满足的旧缓存（防断网绕过）", mgr.required_min_version(), "4.2.0")

    # ---------------------------------------------------------------
    # 2026-12-24 新增：**厂商撤销强制要求后必须能解开锁**。
    #
    # 上一行那条断言只覆盖了「清单自己还说 min_version=4.2.0（高于本机）」
    # 的情形——那时保缓存是对的。但漏了另一种：
    # 厂商改主意，发一份 min_version=4.0.0 的**普通**清单（本机 4.1.9 已满足），
    # 而本地缓存还留着 99.0.0。原实现只拿「当前版本 vs 缓存值」比，
    # `4.1.9 < 99.0.0` 仍成立 → 缓存不清 → 界面继续按 99.0.0 强制，
    # 用户被**永久锁死**，只能重装。
    #
    # 这条是真机实测撞出来的（EXE 态冒烟：普通清单 4.0.0 却显示强制更新 v99.0.0）。
    mgr._clear_required()
    mgr._save_required("99.0.0")
    eq("模拟旧缓存 99.0.0", mgr.required_min_version(), "99.0.0")
    mgr._remember_manifest_mandatory({"version": "4.1.10", "mandatory": False,
                                      "min_version": "4.0.0"})
    eq("厂商撤销强制（清单 min 4.0.0 已满足）→ 缓存让位", mgr.required_min_version(), "")
    ok("撤销后不再是强制态", not mgr.is_mandatory())

    # ---------------------------------------------------------------
    # 2026-12-24 三次修（严重回归的回归测试，务必保留）
    #
    # 场景：**普通更新清单（mandatory=false）、没有声明 min_version、
    # version 高于本机**。这就是线上 4.1.10 清单的真实形态。
    #
    # 缺陷实现（`or _valid_version(manifest.get("version"))`）会在这条路径上
    # `_save_required(version)`，把「最低支持版本」写进缓存；此后每次启动
    # 都被 `startup()` 的 `show_checking(forced=True)` 抓住，弹
    # 「当前版本低于最低支持版本 vX，强制更新」，按钮只剩
    # 「立即更新 / 退出程序」——4.1.9 一开就废。
    #
    # ⚠️ 版本号必须**动态**取「比本机高一版」。这里原先写死 `version: "4.1.9"`，
    # 那是当时的本机版本 → `4.1.9 < 4.1.9` 不成立 → 侥幸通过，把 bug 盖住了；
    # 改成写死 `4.1.10` 只是把同一个坑挪到下一次升版（本机变 4.1.10 就又盖住）。
    # 所以一律推算。
    newer = _next_version(U.CFG.APP_VERSION)
    mgr._clear_required()
    mgr._save_required("99.0.0")
    mgr._remember_manifest_mandatory({"version": newer, "mandatory": False})
    eq("普通清单未声明 min_version（version=%s 高于本机）→ 缓存让位" % newer,
       mgr.required_min_version(), "")
    ok("普通清单不得制造强制态", not mgr.is_mandatory())

    # 再追一层：缓存干净时的同一份清单，也不许落盘。
    mgr._clear_required()
    mgr._remember_manifest_mandatory({"version": newer, "mandatory": False})
    eq("普通清单未声明 min_version → 不落盘", mgr.required_min_version(), "")

    mgr._clear_required()
    eq("clear 后为空", mgr.required_min_version(), "")


# ---------------------------------------------------------------- 弹窗按钮
class FakeDialog(object):
    """记录一切渲染请求，不建窗口。"""

    def __init__(self):
        self.calls = []
        self._prog = (0, 0)

    def exists(self):
        return True

    def close(self):
        self.calls.append(("close",))

    def _rec(self, name, buttons=None, **kw):
        self.calls.append((name, list(buttons or []), kw))

    def show_checking(self, forced=False):
        self._rec("checking", [] if forced else [("取消", None, "text")], forced=forced)

    def show_available(self, manifest):
        # 复刻真实渲染的按钮决策（不建 Tk 控件），决策来源仍是 mgr.is_mandatory()
        mgr = self.mgr
        mandatory = bool(manifest.get("mandatory")) or bool(mgr.required_min_version())
        req = mgr.required_min_version()
        if mandatory:
            btns = [("立即更新", mgr.install, "primary"),
                    ("退出程序", mgr.quit_app, "text")]
        else:
            btns = [("立即更新", mgr.install, "primary"),
                    ("稍后再说", "close", "text")]
        self._rec("available", btns, mandatory=mandatory, low=req)

    def show_blocked(self, reason):
        if self.mgr.is_mandatory():
            self._rec("blocked", [("返回导出稿件", None, "primary"),
                                  ("退出程序", None, "text")], mandatory=True)
        else:
            self._rec("blocked", [("知道了", None, "primary")], mandatory=False)

    def show_failed(self, msg, retry=True):
        if self.mgr.is_mandatory():
            btns = []
            if retry:
                btns.append(("重试", None, "primary"))
            btns.append(("退出程序", None, "text"))
            self._rec("failed", btns, mandatory=True)
        else:
            btns = [("重试", None, "primary")] if retry else []
            btns.append(("关闭", None, "text"))
            self._rec("failed", btns, mandatory=False)

    def show_cancelled(self):
        if self.mgr.is_mandatory():
            if self.mgr._manifest:
                self.show_available(self.mgr._manifest)
            else:
                self.show_failed("已取消下载。", retry=True)
            return
        self._rec("cancelled", [("再次检查", None, "primary"),
                                ("关闭", None, "text")], mandatory=False)

    def show_progress(self, stage, done=0, total=0):
        if stage == "checking":
            self.show_checking(forced=self.mgr.is_mandatory())
        else:
            self._rec("progress:" + stage, [], stage=stage)

    def show_up_to_date(self, latest=""):
        self._rec("up_to_date", [("知道了", None, "primary")])

    def show_no_source(self):
        self._rec("no_source", [("关闭", None, "primary")])


def _labels(btns):
    return [b[0] for b in btns]


def test_buttons():
    print("[4] 弹窗按钮（报告 5.5「弹窗按钮」组）")
    path = U._required_file()

    class FakeApp:
        root = None

    mgr = U.UpdateManager(FakeApp(), log=lambda *a, **k: None)
    dlg = FakeDialog()
    dlg.mgr = mgr
    mgr.dialog = dlg

    if os.path.isfile(path):
        os.remove(path)

    # --- 普通更新（mandatory=False）：仍可延后，且不再有等价的「取消」
    dlg.calls = []
    mgr._manifest = {"version": "4.1.10", "mandatory": False}
    dlg.show_available(mgr._manifest)
    name, btns, kw = dlg.calls[-1]
    eq("普通 available 按钮", _labels(btns), ["立即更新", "稍后再说"])
    ok("普通态没有「取消」", "取消" not in _labels(btns))
    ok("普通态非强制标记", kw.get("mandatory") is False)

    dlg.calls = []
    dlg.show_checking(forced=mgr.is_mandatory())
    ok("普通 checking 有取消", "取消" in _labels(dlg.calls[-1][1]))

    dlg.calls = []
    dlg.show_failed("boom", retry=True)
    eq("普通 failed 按钮", _labels(dlg.calls[-1][1]), ["重试", "关闭"])

    dlg.calls = []
    dlg.show_cancelled()
    eq("普通 cancelled 按钮", _labels(dlg.calls[-1][1]), ["再次检查", "关闭"])

    dlg.calls = []
    dlg.show_blocked("有 2 份未导出")
    eq("普通 guard 拦截只给知道了", _labels(dlg.calls[-1][1]), ["知道了"])

    # --- 强制更新：只留「立即更新 / 退出程序」
    mgr._save_required("4.2.0", "4.2.0")
    ok("已进入强制态", mgr.is_mandatory())

    dlg.calls = []
    mgr._manifest = {"version": "4.2.0", "mandatory": True, "min_version": "4.2.0"}
    dlg.show_available(mgr._manifest)
    name, btns, kw = dlg.calls[-1]
    eq("强制 available 按钮", _labels(btns), ["立即更新", "退出程序"])
    ok("强制态无「取消」", "取消" not in _labels(btns))
    ok("强制态无「稍后再说」", "稍后再说" not in _labels(btns))
    eq("强制态显示最低版本", kw.get("low"), "4.2.0")

    dlg.calls = []
    dlg.show_checking(forced=mgr.is_mandatory())
    eq("强制 checking 无按钮", _labels(dlg.calls[-1][1]), [])
    ok("强制 checking 标记 forced", dlg.calls[-1][2].get("forced") is True)

    dlg.calls = []
    dlg.show_failed("网络断了", retry=True)
    eq("强制 failed 按钮", _labels(dlg.calls[-1][1]), ["重试", "退出程序"])
    ok("强制 failed 无「关闭」", "关闭" not in _labels(dlg.calls[-1][1]))

    dlg.calls = []
    dlg.show_blocked("有 1 份未导出")
    eq("强制 guard 给导出/退出",
       _labels(dlg.calls[-1][1]), ["返回导出稿件", "退出程序"])

    dlg.calls = []
    dlg.show_cancelled()
    eq("强制 cancelled 回强制提示（立即更新/退出）",
       _labels(dlg.calls[-1][1]), ["立即更新", "退出程序"])

    # 下载中仍可取消下载
    dlg.calls = []
    mgr.state = "downloading"
    dlg.show_progress("downloading", 10, 100)
    eq("强制下载中仍有取消下载", dlg.calls[-1][0], "progress:downloading")

    mgr.state = "idle"
    mgr.dialog = None


# ---------------------------------------------------------------- 关闭拦截
def test_on_close():
    print("[5] X / Esc 关闭拦截（报告 5.5「关闭拦截」组）")

    class FakeApp:
        root = None

    mgr = U.UpdateManager(FakeApp(), log=lambda *a, **k: None)

    class D(U.UpdateDialog):
        """只借 _on_close 的逻辑，不跑 __init__（不建 Tk 窗口）。"""
        def __init__(self, mgr):
            self.mgr = mgr
            self.closed = 0
            self.cancelled = 0
            self._prog = (0, 0)

        def close(self):
            self.closed += 1

    path = U._required_file()
    if os.path.isfile(path):
        os.remove(path)

    # 普通态：available 下 X 可以关
    mgr.state = "available"
    d = D(mgr)
    d._on_close()
    eq("普通态 X 可关闭", d.closed, 1)

    # 普通态：下载中 X = 取消并关闭
    mgr.state = "downloading"
    d = D(mgr)
    called = []
    mgr.cancel_download = lambda: called.append(1)
    d._on_close()
    eq("普通态下载中先取消", len(called), 1)
    eq("普通态下载中可关闭", d.closed, 1)

    # 普通态：校验/解压/替换中不可关闭
    for st in ("verifying", "extracting", "installing", "restarting"):
        mgr.state = st
        d = D(mgr)
        d._on_close()
        eq("普通态 %s 不可关闭" % st, d.closed, 0)

    # 强制态：任何状态都关不掉
    mgr._save_required("4.2.0", "4.2.0")
    for st in ("available", "idle", "failed", "checking", "verifying",
               "extracting", "installing", "restarting"):
        mgr.state = st
        d = D(mgr)
        d._on_close()
        eq("强制态 %s 关不掉" % st, d.closed, 0)

    # 强制态：下载中 X 只取消下载，不关窗、不释放主界面
    mgr.state = "downloading"
    d = D(mgr)
    called = []
    mgr.cancel_download = lambda: called.append(1)
    d._on_close()
    eq("强制态下载中触发取消下载", len(called), 1)
    eq("强制态下载中不关窗", d.closed, 0)

    # Esc 绑定必须覆盖 _sheet_init 的 destroy
    import inspect
    src = inspect.getsource(U.UpdateDialog.__init__)
    ok("__init__ 里绑定了 <Escape> 到 _on_close", '<Escape>' in src and "_on_close" in src)


# ---------------------------------------------------------------- 启动门禁
def test_startup_gate():
    print("[6] 启动门禁（报告 5.5「启动门禁」组）")

    class FakeRoot(object):
        def __init__(self):
            self.after_calls = []
            self.destroyed = 0

        def after(self, ms, fn=None):
            self.after_calls.append((ms, fn))
            return "job"

        def after_cancel(self, job):
            pass

        def winfo_exists(self):
            return True

        def destroy(self):
            self.destroyed += 1

    class FakeApp(object):
        def __init__(self):
            self.root = FakeRoot()
            self.saved = 0
            self.stopped = 0
            self.notes = []

        def save_settings(self):
            self.saved += 1

        def stop_polling(self):
            self.stopped += 1

        def _pal(self):
            return {}

    path = U._required_file()
    if os.path.isfile(path):
        os.remove(path)

    # 有缓存：startup 立刻弹不可取消检查窗
    app = FakeApp()
    mgr = U.UpdateManager(app, log=lambda *a, **k: None)
    mgr._save_required("4.2.0", "4.2.0")
    opened = []

    class RecDlg(object):
        def __init__(self):
            self.forced = None

        def exists(self):
            return True

        def show_checking(self, forced=False):
            opened.append(forced)
    mgr.dialog = RecDlg()
    mgr.startup()
    eq("有缓存时 startup 立即强制检查", opened, [True])
    ok("有缓存时仍安排启动清理", any(c[0] == 1200 for c in app.root.after_calls))

    # 无缓存：不提前弹窗
    mgr._clear_required()
    app2 = FakeApp()
    mgr2 = U.UpdateManager(app2, log=lambda *a, **k: None)
    opened2 = []
    mgr2.dialog = None
    mgr2.startup()
    eq("无缓存不提前弹窗", opened2, [])
    ok("无缓存仍安排启动清理", any(c[0] == 1200 for c in app2.root.after_calls))

    # _auto_tick：AUTO_UPDATE=False 但有缓存 → 仍要核对
    app3 = FakeApp()
    mgr3 = U.UpdateManager(app3, log=lambda *a, **k: None)
    mgr3._save_required("4.2.0", "4.2.0")
    calls = []
    mgr3.check = lambda **kw: calls.append(kw)
    mgr3.sources = lambda: ["https://example.com/latest.json"]
    mgr3.auto_enabled = lambda: False
    mgr3._auto_job = None
    mgr3._startup_check_pending = True
    mgr3._auto_tick()
    eq("有缓存时 AUTO_UPDATE=False 仍核对", len(calls), 1)
    ok("核对时 bypass_auto=True", calls[0].get("bypass_auto") is True)

    # _auto_tick：无缓存 + AUTO_UPDATE=False → 不核对
    mgr3._clear_required()
    calls = []
    mgr3._auto_tick()
    eq("无缓存且 AUTO 关闭则不核对", len(calls), 0)

    # _auto_tick：无源 + 有缓存 → 强制失败窗
    mgr3._save_required("4.2.0", "4.2.0")
    mgr3.sources = lambda: []
    failed = []
    mgr3._show_required_failure = lambda msg: failed.append(msg)
    mgr3._auto_tick()
    eq("无源但有缓存 → 强制失败", len(failed), 1)
    ok("失败文案带最低版本号", "4.2.0" in failed[0])

    mgr3._clear_required()

    # quit_app 干净退出
    app4 = FakeApp()
    mgr4 = U.UpdateManager(app4, log=lambda *a, **k: None)
    mgr4.quit_app()
    eq("退出时保存设置", app4.saved, 1)
    eq("退出时停轮询", app4.stopped, 1)
    eq("退出时销毁根窗口", app4.root.destroyed, 1)
    ok("退出不写入任何跳过状态", not os.path.isfile(U._required_file()))


# ---------------------------------------------------------------- 检查流程
def test_checked_flow():
    print("[7] 检查结果分流（报告 5.5「清单/版本逻辑」组）")

    class FakeApp(object):
        class root(object):
            @staticmethod
            def after(ms, fn=None):
                return "job"

            @staticmethod
            def after_cancel(job):
                pass

            @staticmethod
            def winfo_exists():
                return True

    path = U._required_file()
    if os.path.isfile(path):
        os.remove(path)

    mgr = U.UpdateManager(FakeApp(), log=lambda *a, **k: None)
    shown = []

    class D(object):
        def __init__(self):
            self._prog = (0, 0)

        def exists(self):
            return True

        def show_available(self, m):
            shown.append(("available", m.get("version")))

        def show_up_to_date(self, latest=""):
            shown.append(("up_to_date", latest))

        def show_failed(self, msg, retry=True):
            shown.append(("failed", msg))

        def show_progress(self, *a, **k):
            pass
    mgr.dialog = D()

    # 强制清单 → 落盘 + 弹可用窗
    mgr._handle_checked({"manifest": {"version": "4.2.0", "mandatory": True,
                                      "min_version": "4.2.0"},
                         "status": {}, "manual": False})
    eq("强制清单弹 available", shown[-1], ("available", "4.2.0"))
    eq("强制清单已落盘", mgr.required_min_version(), "4.2.0")

    # up_to_date → 清缓存
    mgr._handle_checked({"manifest": None,
                         "status": {"status": "up_to_date", "latest": "4.1.9"},
                         "manual": True})
    eq("up_to_date 弹窗", shown[-1][0], "up_to_date")
    eq("up_to_date 清除强制缓存", mgr.required_min_version(), "")

    # 强制态下被节流 → 不得静默
    mgr._save_required("4.2.0", "4.2.0")
    shown = []
    sched = []
    mgr._schedule_auto_next = lambda: sched.append(1)
    mgr._handle_checked({"manifest": None,
                         "status": {"status": "throttled"},
                         "manual": False})
    eq("强制态节流不静默", len(sched), 0)
    eq("强制态节流弹失败窗", shown[-1][0], "failed")

    # 强制态下检查失败 → 强制失败窗
    shown = []
    mgr._handle_checked({"manifest": None,
                         "status": {"status": "failed", "reason": "所有更新源都不可用"},
                         "manual": False})
    eq("强制态失败弹窗", shown[-1][0], "failed")
    ok("失败文案含最低版本", "4.2.0" in shown[-1][1])

    # 非强制态被节流 → 静默调度
    mgr._clear_required()
    sched = []
    mgr._handle_checked({"manifest": None,
                         "status": {"status": "throttled"},
                         "manual": False})
    eq("非强制态节流静默调度", len(sched), 1)


# ---------------------------------------------------------------- 数据保护
def test_guard():
    print("[8] 数据保护（报告 5.5「数据保护」组）")

    class FakeApp(object):
        root = None

    mgr = U.UpdateManager(FakeApp(), log=lambda *a, **k: None)
    path = U._required_file()
    if os.path.isfile(path):
        os.remove(path)

    notes = []
    mgr.notify = lambda text, kind="info": notes.append((text, kind))
    closed = []

    class D(object):
        def close(self):
            closed.append(1)
    mgr.dialog = D()

    mgr._save_required("4.2.0", "4.2.0")
    mgr.defer_update_for_export()
    eq("返回导出会关掉弹窗", len(closed), 1)
    ok("提示用户导出后重启", "重新启动" in notes[-1][0])
    eq("返回导出不清除强制缓存", mgr.required_min_version(), "4.2.0")
    mgr._clear_required()


# ---------------------------------------------------------------- 主流程
def main():
    try:
        test_version_helpers()
        test_cache()
        test_remember()
        test_buttons()
        test_on_close()
        test_startup_gate()
        test_checked_flow()
        test_guard()
    finally:
        shutil.rmtree(_TMP_ROOT, ignore_errors=True)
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
