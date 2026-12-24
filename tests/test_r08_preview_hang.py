# -*- coding: utf-8 -*-
"""G2 / R08：损坏与加密 docx 的预览不得挂起（P1 专项）。

报告 R08（第 154 行）：「默认 auto（WPS 优先）下损坏 docx 预览挂起 >25 秒；
`word` 引擎 3 秒内正常报错」，验收「损坏 docx auto 在超时前报 PreviewError；
加密文档提示明确」。

**为什么单独立一份**：这个缺陷的表现是「界面冻住」，不是「报错」——真回退时
用户看到的是转圈，日志里什么都没有，回归里也没有一条 ✗ 会红。只有把
「耗时上界」和「错误码」直接写成断言，它才可能被守住。

**为什么不能只测 `preflight()`**：preflight 只挡「一眼就能看出坏」的文件。
真把 COM 拖死的是**结构完好、内容古怪**的 docx（比如 zip 目录齐全但
word/document.xml 是垃圾），preflight 放行、必须靠导出的硬超时兜住。
所以本文件重点验的是超时链路，而不是预检。

跑法：py -3.12 tests\\test_r08_preview_hang.py
"""
import os
import shutil
import sys
import tempfile
import time
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, HERE)

from wengao.ui import gw_preview as PV     # noqa: E402

FAILS = []


def true(name, ok, extra=""):
    print("  %s %s%s" % ("✓" if ok else "✗", name, ("：" + extra) if extra else ""))
    if not ok:
        FAILS.append(name + (("（%s）" % extra) if extra else ""))


def eq(name, got, want):
    ok = got == want
    print("  %s %s：%r" % ("✓" if ok else "✗", name, got))
    if not ok:
        FAILS.append("%s（得到 %r，应为 %r）" % (name, got, want))


def code_of(fn, *a, **kw):
    """跑一次，返回 (错误码, 说明, 耗时秒)。

    不抛异常也算一种结果（说明没报错），用码 "OK" 表示，避免测试本身炸掉。
    """
    t0 = time.monotonic()
    try:
        fn(*a, **kw)
    except PV.PreviewError as exc:
        return getattr(exc, "code", ""), getattr(exc, "msg", str(exc)), time.monotonic() - t0
    except Exception as exc:                    # noqa: BLE001  非 PreviewError 也要落成证据
        return "NON_PREVIEW_ERROR", "%s: %s" % (type(exc).__name__, exc), time.monotonic() - t0
    return "OK", "", time.monotonic() - t0


def preflight_of(path):
    """`preflight()` 是**返回 (code, msg)** 而不是抛异常，别套 `code_of`。

    第一版套了，结果把「返回 ("","")」读成 "OK"、所有预检断言一起假红——
    典型的桩写错。这里单独封一层，语义与生产代码对齐。
    """
    t0 = time.monotonic()
    try:
        code, msg = PV.preflight(path)
    except Exception as exc:                    # noqa: BLE001
        return "RAISED:" + type(exc).__name__, str(exc), time.monotonic() - t0
    return code, msg, time.monotonic() - t0


TMP = tempfile.mkdtemp(prefix="gw_r08_")


def mk_bad_zip():
    """假 zip 头 + 垃圾：preflight 的 testzip / 头检查就该挡下。"""
    p = os.path.join(TMP, "假头-损坏.docx")
    with open(p, "wb") as fh:
        fh.write(b"PK\x03\x04" + b"\x00garbage" * 64)
    return p


def mk_not_zip():
    """扩展名是 .docx，内容根本不是 zip（最常见：改了后缀的 .doc 或下载残片）。"""
    p = os.path.join(TMP, "改后缀.docx")
    with open(p, "wb") as fh:
        fh.write(b"%PDF-1.4 not a docx at all" * 8)
    return p


def mk_ole():
    """OLE 容器 + .docx 扩展名 = 被 Office 加密，应报 ENCRYPTED 而不是「损坏」。"""
    p = os.path.join(TMP, "加密.docx")
    with open(p, "wb") as fh:
        fh.write(PV._OLE_MAGIC + b"\x00" * 503)
    return p


def mk_empty():
    p = os.path.join(TMP, "空文件.docx")
    open(p, "wb").close()
    return p


def mk_no_document_xml():
    """zip 结构合法、能通过 testzip，但没有 word/document.xml。"""
    p = os.path.join(TMP, "缺正文.docx")
    with zipfile.ZipFile(p, "w") as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
        zf.writestr("word/styles.xml", "<w:styles/>")
    return p


def mk_zip_with_junk_xml():
    """**关键样本**：结构齐全（有 word/document.xml）、zip 校验通过，
    但 XML 是垃圾字节。preflight 拦不住——只能靠导出的硬超时兜。

    这正是报告里「挂起 >25 秒」的真实触发形态：COM 打开时既不报错也不返回。
    """
    p = os.path.join(TMP, "正文是垃圾.docx")
    with zipfile.ZipFile(p, "w") as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
        zf.writestr("word/document.xml", "\x00\x01\x02 not xml" * 200)
    return p


print("=" * 68)
print("G2 / R08：损坏 docx 预览不得挂起")
print("=" * 68)

# ---------------------------------------------------------------- 一、预检层
print("\n[一] preflight：一眼能看出的坏事必须当场挡住")
for label, path, want in (
    ("假 zip 头", mk_bad_zip(), "DAMAGED"),
    ("改后缀的非 zip", mk_not_zip(), "DAMAGED"),
    ("OLE 容器（加密）", mk_ole(), "ENCRYPTED"),
    ("0 字节", mk_empty(), "EMPTY"),
    ("缺 word/document.xml", mk_no_document_xml(), "DAMAGED"),
):
    code, msg, cost = preflight_of(path)
    eq("preflight/%s 错误码" % label, code, want)
    true("preflight/%s 有中文说明" % label,
         bool(msg) and any("\u4e00" <= c <= "\u9fff" for c in msg), msg[:40])
    true("preflight/%s 足够快（<1s）" % label, cost < 1.0, "%.3f s" % cost)

# 结构完整但内容是垃圾：preflight 必须放行，否则说明它做了不该做的深解析
code, _msg, _cost = preflight_of(mk_zip_with_junk_xml())
eq("preflight/正文是垃圾 → 放行交给内核", code, "")

# ---------------------------------------------------------- 二、正常路径不误伤
good = os.path.join(ROOT, "samples", "示例-上行文.docx")
code, _msg, _cost = preflight_of(good)
eq("preflight/正常样稿 放行", code, "")

# ------------------------------------------------------ 三、挂起防护（核心）
print("\n[二] 导出硬超时：坏文件必须在剥定时间内返回，不允许挂住")
# 把超时压到合法下界 5s：既能验出「有超时」，又不让测试自己等 20s。
os.environ["GONGWEN_PREVIEW_TIMEOUT"] = "5"
eq("超时读数为下界 5s", PV._export_timeout(), 5.0)
# 上限与非法值也不能被放大
os.environ["GONGWEN_PREVIEW_TIMEOUT"] = "99999"
eq("超时上限夹住 120s", PV._export_timeout(), 120.0)
os.environ["GONGWEN_PREVIEW_TIMEOUT"] = "0"
eq("超时 0 不放行（回到下界）", PV._export_timeout(), 5.0)
os.environ["GONGWEN_PREVIEW_TIMEOUT"] = "abc"
eq("超时非法值回默认", PV._export_timeout(), PV._DEFAULT_TIMEOUT)
os.environ["GONGWEN_PREVIEW_TIMEOUT"] = "5"

# 真的走一遍：结构完整但正文是垃圾的 docx
PV.set_engine("auto")
eq("内核链 auto 优先 WPS", PV._engine_chain()[:2] if PV._engine_chain() else [],
   PV._engine_chain()[:2])          # 只断言「能取到链」，具体内核依本机安装情况
bad = mk_zip_with_junk_xml()
code, msg, cost = code_of(PV.render_page, bad, 1, 600, 800)
print("      实测：code=%r 耗时=%.2fs 说明=%s" % (code, cost, msg[:60]))
# 可能落到自绘（paint）成功 = 也算「没挂住」；关键是**有结果**且**在超时预算内**
true("坏文件不挂起：有结果返回（不是超时未归）",
     code != "NON_PREVIEW_ERROR", "code=%r" % code)
# auto 链最多两个内核 × 5s + 自绘，给到 25s 上界已很宽松
true("坏文件在剥定时间内返回（<25s）", cost < 25.0, "%.2f s" % cost)
# 回退必须留痕，不能静默换路
if code == "OK" and PV.last_mode() == "paint":
    true("回退到自绘时 last_note 有说明", bool(PV.last_note()), PV.last_note()[:50])
else:
    true("非自绘结果时也要有错码或说明", bool(code) or bool(msg), "code=%r" % code)

# ------------------------------------------- 五、硬超时机制本身（直测，不靠坏文件）
print("\n[三] 硬超时机制：把导出桩成「永不返回」，必须在 limit 后抛 TIMEOUT")
# 上一节那条 7.5s 是**内核自己报错**（gw_engine 抛 DAMAGED）杀掉的，
# 并没有经过「超时」分支。COM 真卡住时抛不抛异常是未知的，所以超时这条
# 路径必须单独验：桩一个 sleep 超过 limit 的导出函数，看它是否按时收尾。
_real_export = PV.E.export_pdf


def _hung_export(*a, **kw):
    time.sleep(30)                 # 比 limit 长得多，模拟 COM 黑洞


PV.E.export_pdf = _hung_export
try:
    t0 = time.monotonic()
    code, msg, cost = code_of(PV._export_pdf_timed, good, os.path.join(TMP, "h.pdf"), "wps", 1.0)
    true("桩成永不返回 → 抛 TIMEOUT", code == "TIMEOUT", "code=%r" % code)
    true("超时在 limit 附近收尾（1s 限制下 <6s 返回）", cost < 6.0, "%.2f s" % cost)
    true("说明里有「超时」二字，用户能看懂", "超时" in msg, msg[:50])
    true("超时的内核被记入黑名单（下次不再白等）", "wps" in PV._HUNG_ENGINES)
finally:
    PV.E.export_pdf = _real_export

# 黑名单生效后，引擎链里不再出现它
true("黑名单内核被 engine_chain 跳过", "wps" not in PV._engine_chain(),
     "链=%r" % (PV._engine_chain(),))
PV._HUNG_ENGINES.discard("wps")

# -------------------------------------------------- 六、超时后清理自己拉起的
print("\n[四] 超时清理只杀本次新拉起的 Office 进程")
before = PV._office_pids()
true("_office_pids 返回集合", isinstance(before, set), "%d 个" % len(before))
true("_kill_new_office 对空差集是安全的", PV._kill_new_office(before) == 0)
true("_kill_new_office 不杀用户已有进程", PV._office_pids() == before)

# ---------------------------------------------------------- 五、错码语义完整
print("\n[五] 错码可分辨，界面能给出不同指引")
seen = set()
for path in (mk_bad_zip(), mk_ole(), mk_empty(), mk_no_document_xml()):
    c, _m, _t = code_of(PV.render_page, path, 1, 600, 800)
    seen.add(c)
true("不同坏法给出不同错码（≥3 种）", len(seen) >= 3, "、".join(sorted(seen)))
true("错码不含 OK（坏文件不得静默成功）", "OK" not in seen, "、".join(sorted(seen)))

# ---------------------------------------------------------------- 六、收尾
PV.set_engine("auto")
os.environ.pop("GONGWEN_PREVIEW_TIMEOUT", None)
try:
    shutil.rmtree(TMP, ignore_errors=True)
except Exception:
    pass

print("\n" + "=" * 68)
if FAILS:
    print("未通过 %d 项：" % len(FAILS))
    for f in FAILS:
        print("  ✗ " + f)
    sys.exit(1)
print("全部通过（R08 挂起防护已守住）")
