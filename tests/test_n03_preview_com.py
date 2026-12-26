# -*- coding: utf-8 -*-
"""Batch10 N03：预览导出子线程必须自己 CoInitialize（P1）。

## 为什么这个缺陷必须单独测

COM 初始化是**线程局部**的，不会从父线程继承。`_export_pdf_timed()` 内部新建
`threading.Thread(target=work)`，若 work 里不调 `pythoncom.CoInitialize()`，
`DispatchEx` 会抛 `CoInitialize has not been called`，进而：
`_office_app` 抛 NO_OFFICE → `pdf_for` 试完 wps/word 全失败 → 恒降级离线自绘。

结果是「装了 Word/WPS 的机器反而一直看自绘」，而且**不报错、不崩、日志也没有 ✗**——
在 Linux 上更是永远复现不了（没有 COM）。所以只能靠断言把行为钉住。

## 怎么测才立得住

1. 打桩替换 `pythoncom`（没有真 COM 也能验调用时序）；
2. 打桩 `E.export_pdf`，在**桩内部**读取当时的调用状态，证明执行 export 时
   COM 已经初始化；
3. 失败路径必须 `CoUninitialize`，不能只 init 不 uninit。

跑法：py -3.12 tests\\test_n03_preview_com.py
"""
import os
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, HERE)

from wengao.ui import gw_preview as PV
from wengao.doc import gw_engine as E   # gw_preview 里的 `E` 就是它

PASS = []
FAIL = []


def ok(name, cond, detail=""):
    if cond:
        PASS.append(name)
        print("  ✓ %s%s" % (name, ("：%s" % detail) if detail else ""))
    else:
        FAIL.append(name)
        print("  ✗ %s%s" % (name, ("：%s" % detail) if detail else ""))


def eq(name, got, want):
    ok(name, got == want, "得到 %r，期望 %r" % (got, want))


# ── 打桩工具 ────────────────────────────────────────────────────────────────
class FakeCom(object):
    """记录 CoInitialize / CoUninitialize 的调用记录（按线程名）。"""

    def __init__(self):
        self.events = []

    def CoInitialize(self):
        import threading
        self.events.append(("init", threading.current_thread().name))

    def CoUninitialize(self):
        import threading
        self.events.append(("uninit", threading.current_thread().name))

    def names(self, kind):
        return [n for k, n in self.events if k == kind]


def install_fake_com(store):
    """把 pythoncom 换成桩，返回还原函数。"""
    fake = FakeCom()
    store["fake"] = fake
    old = sys.modules.get("pythoncom")
    sys.modules["pythoncom"] = fake
    return lambda: (sys.modules.__setitem__("pythoncom", old) if old
                    else sys.modules.pop("pythoncom", None))


def patch_export(fn):
    old = E.export_pdf
    E.export_pdf = fn
    return lambda: setattr(E, "export_pdf", old)


def run(docx="x.docx", pdf="x.pdf", engine="word", timeout=5):
    return PV._export_pdf_timed(docx, pdf, engine, timeout=timeout)


# ══════════════════════════════════════════════════════════════════════════
print("=" * 68)
print("N03 预览导出线程 COM 初始化（P1）")
print("=" * 68)

store = {}
print("\n[一] 成功路径：执行 export 时 COM 必须已初始化，且成对释放")
seen = {}

def export_ok(docx, pdf, engine):
    # 关键断言点：此刻 COM 到底有没有初始化？
    # 注意 `names("init")` 返回的是**线程名列表**，判空要用 bool()，
    # 不能写 `"init" in names(...)`——那是在列表里找字符串 "init"，恒为假。
    seen["inited_at_export"] = bool(store["fake"].names("init"))
    seen["inited_thread"] = store["fake"].names("init")[:]
    seen["thread"] = __import__("threading").current_thread().name

restore_com = install_fake_com(store)
restore_exp = patch_export(export_ok)
try:
    try:
        run()
        seen["exc"] = None
    except BaseException as exc:      # noqa: BLE001
        seen["exc"] = exc
finally:
    restore_exp()
    restore_com()

ok("导出执行时 COM 已初始化", seen.get("inited_at_export") is True,
   "未初始化的话 DispatchEx 必然抛 CoInitialize has not been called")
eq("导出跑在独立子线程（不是主线程）",
   seen.get("thread") != __import__("threading").current_thread().name, True)
ok("成功路径不抛异常", seen.get("exc") is None, repr(seen.get("exc")))
eq("CoInitialize 调用 1 次", len(store["fake"].names("init")), 1)
eq("CoUninitialize 调用 1 次（成对）", len(store["fake"].names("uninit")), 1)

print("\n[二] 失败路径：export 抛错时也必须 CoUninitialize，不漏释放")
store2 = {}
def export_boom(docx, pdf, engine):
    raise RuntimeError("模拟导出炸了")

restore_com = install_fake_com(store2)
restore_exp = patch_export(export_boom)
raised = None
try:
    try:
        run()
    except BaseException as exc:      # noqa: BLE001
        raised = exc
finally:
    restore_exp()
    restore_com()

ok("失败原样抛给调用方", isinstance(raised, RuntimeError), repr(raised))
eq("失败路径 CoInitialize 1 次", len(store2["fake"].names("init")), 1)
eq("失败路径 CoUninitialize 1 次", len(store2["fake"].names("uninit")), 1)

print("\n[三] 没有 pywin32 时不能把功能弄挂（退化为照旧执行）")
old_mod = sys.modules.pop("pythoncom", None)
sys.modules["pythoncom"] = None          # import pythoncom 会失败
ran = {"v": False}
def export_plain(docx, pdf, engine):
    ran["v"] = True
restore_exp = patch_export(export_plain)
err = None
try:
    try:
        run()
    except BaseException as exc:      # noqa: BLE001
        err = exc
finally:
    restore_exp()
    if old_mod is not None:
        sys.modules["pythoncom"] = old_mod
    else:
        sys.modules.pop("pythoncom", None)
ok("缺 pythoncom 时仍执行了导出", ran["v"] is True)
ok("缺 pythoncom 时不抛异常", err is None, repr(err))

print("\n[四] note 文案净化：技术性异常不得直接显示给用户")
cases = [
    ("CoInitialize has not been called", "组件未初始化"),
    ("'lxml.etree._Element' object has no attribute 'overrides'", "不得出现 lxml"),
    ("DispatchEx failed", "不得出现 DispatchEx"),
    ("本机 Word 与 WPS 都没有。", "中文原文应保留"),
]
for raw, expect in cases:
    got = PV._plain_reason(raw)
    if "不得出现" in expect:
        bad = "lxml" if "lxml" in expect else "DispatchEx"
        ok("净化 %r" % raw[:34], bad not in got, got)
    elif "组件未初始化" in expect:
        ok("净化 %r" % raw[:34], "组件未初始化" in got, got)
    else:
        eq("中文原因原样保留", got, raw)

ok("空字符串也有可读兜底", bool(PV._plain_reason("")), repr(PV._plain_reason("")))

print("\n" + "=" * 68)
print("通过 %d 项，失败 %d 项" % (len(PASS), len(FAIL)))
if FAIL:
    print("失败项：")
    for f in FAIL:
        print("  - %s" % f)
    sys.exit(1)
print("全部通过（N03 COM 初始化已守住）")
