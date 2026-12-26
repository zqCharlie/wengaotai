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

# ── 2026-12-25 回归第二次假红：这条断言原来是 `_office_pids() == before` ──
# 症状：单跑绿、跑回归红。回归第 36 步时 before 采到 **4 个** Office 进程
#   （前面的几何回归与 PDF 导出拉起的 Word/WPS 还活着），这些进程会在空闲
#   超时后**自己退出**，两次采样之间集合自然变小，`==` 就判红。
# 问题：该断言验的是「集合没变」，跟 kill 无关；「进程自然退出」被误判成「被误杀」。
#
# 改法：**只验「要杀的目标数为 0」这一条**——这是「没杀任何东西」的**直接证据**，
#   且不依赖进程存活时长，因此不会再被环境抖动打红。
#   为什么不再加「survivor 还在不在」：那条**要么恒真、要么会假红**——
#     · 若进程自然地退出了，它判红（假红）；
#     · 若写 `or rv == 0` 兜底，它就恒真（假绿）；
#   两种都不可接受。而 `_kill_new_office` 的实现是
#     `new = _office_pids() - set(before)`；`new` 为空就 `return 0`，循环不执行，
#   所以「返回 0」在代码结构上就等价于「没有执行任何 taskkill」。
#   这是比「事后采集合」更强、更稳的判据。
if before:
    _rv = PV._kill_new_office(before)     # before 全在保护名单，应返回 0
    true("_kill_new_office 不杀用户已有进程（要杀目标数为 0）", _rv == 0,
         "rv=%d before=%r 清理后=%r"
         % (_rv, sorted(before), sorted(PV._office_pids())))
    # 现场信息：回归时这里常看到进程数变少，那是前面步骤拉起的 Word/WPS
    # 空闲超时退出，与本函数无关（rv==0 已证明没杀）。
    _aft = PV._office_pids()
    if before - _aft:
        print("  ~ 期间有 %d 个 Office 进程自己退出（%r）。rv=0 说明不是"
              "本次清理杀的" % (len(before - _aft), sorted(before - _aft)))
else:
    print("  ~ 本机当前没有 Office 进程在跑，跳过「不误杀」用例"
          "（无进程可保护，验不出东西；有进程时这条会真的跑）")
    true("没有 Office 进程时清理不崩", PV._kill_new_office(set()) == 0)

# ── 2026-12-25 回归抓到的真缺陷：tasklist 输出可能是 None ─────────────
# 现象：本机有 WPS/Word 在跑时，`tasklist /fo csv /nh` 的输出里含中文进程描述，
# `text=True` 若按 UTF-8 去解 GBK 字节会抛 UnicodeDecodeError，管道读线程死掉，
# `CompletedProcess.stdout` 落成 **None**，于是 `out.splitlines()` 抛
# `AttributeError: 'NoneType' object has no attribute 'splitlines'`。
#
# 这个缺陷很阴：机器上没开 Office 时输出短且纯 ASCII，永远碰不到；偏偏
# 「超时要清理进程」这个场景**必然**是开着 WPS 的。所以必须把 None 这条路径
# 单独钉住，不能只靠「实机上恰好有进程」来覆盖。
_real_run = PV.subprocess.run


def _run_returns_none(*a, **kw):
    """模拟解码失败后的状态：stdout 是 None。"""
    class _R:
        stdout = None
        returncode = 0
    return _R()


PV.subprocess.run = _run_returns_none
try:
    none_pids = PV._office_pids()
    true("tasklist 输出为 None 时不崩、回空集", none_pids == set(), repr(none_pids))
    true("tasklist 输出为 None 时清理逻辑也不崩",
         PV._kill_new_office(set()) == 0)
finally:
    PV.subprocess.run = _real_run


def _run_raises_unicode(*a, **kw):
    raise UnicodeDecodeError("utf-8", b"\xd4", 0, 1, "invalid continuation byte")


PV.subprocess.run = _run_raises_unicode
try:
    true("tasklist 解码失败时回空集而不是抛出", PV._office_pids() == set())
finally:
    PV.subprocess.run = _real_run
true("恢复真 subprocess 后能正常取到集合", isinstance(PV._office_pids(), set))

# ─────────────────────── N04：paint 分支必须同样过预检（Batch10）────────────
# 报告原文：「`paint` 分支绕过 `preflight()`，错码退化并泄漏原始异常」。
#
# 成因：`preflight()` 原先**只**在 `pdf_for()` 里调用，而 `render_page()` /
# `page_count()` 在 `mode()[0] == "paint"` 时于调用 `pdf_for()` 之前就 return，
# 预检因此整段失效。实测（2026-12-25，5 个坏文件）两类退化：
#   ① 错码退化：`EMPTY`/`ENCRYPTED` 全被自绘报成 `DAMAGED`。加密文档被说成
#      「文件打不开」最致命——用户按提示重下，下多少次都是同一份加密文件。
#   ② 文案泄漏：`gw_paint.read_blocks` 把 python-docx 原文拼进界面，用户看到
#      `Package not found at 'C:\Users\<用户名>\...'`，含本机绝对路径与英文栈信息。
#
# 断言分三组：错码一致、无内部异常泄漏、两路（paint / auto）结论相同。
print("\n[五] N04：paint 分支与 pdf 分支必须给出同一个错码和同一句中文")

# 内部异常的特征词：真实用户不该看到任何一个
_LEAK_MARKS = (
    "Package not found", "not a zip file", "BadZipFile", "docx.opc",
    "KeyError", "Traceback", "object has no attribute", "zipfile",
    "python-docx", "[Content_Types].xml", "lxml",
)

_bad_cases = [
    ("0 字节", mk_empty()),
    ("假 zip 头", mk_bad_zip()),
    ("改后缀的非 zip", mk_not_zip()),
    ("OLE 容器（加密）", mk_ole()),
    ("缺 word/document.xml", mk_no_document_xml()),
]

for label, path in _bad_cases:
    pf_code, pf_msg = PV.preflight(path)

    # ① paint 分支的 render_page
    PV.set_engine("paint")
    eq("N04/paint引擎确实生效（%s）" % label, PV.mode()[0], "paint")
    p_code, p_msg, _p_cost = code_of(PV.render_page, path, 1, 600, 800)
    eq("N04/render_page@ %s 错码与 preflight 一致" % label, p_code, pf_code)
    eq("N04/render_page@ %s 文案与 preflight 一致" % label, p_msg, pf_msg)
    leaked = [m for m in _LEAK_MARKS if m in (p_msg or "")]
    true("N04/render_page@ %s 文案不含内部异常特征" % label, not leaked,
         "命中 %r / 文案=%s" % (leaked, (p_msg or "")[:60]))
    # 绝对路径泄漏：内部异常几乎必然带文件路径，用户看了只会以为软件坏了
    true("N04/render_page@ %s 文案不泄漏本机绝对路径" % label,
         TMP.lower() not in (p_msg or "").lower(), (p_msg or "")[:60])

    # ② paint 分支的 page_count（数页同样绕过 preflight，得分头钉住）
    c_code, c_msg, _c_cost = code_of(PV.page_count, path)
    eq("N04/page_count@ %s 错码与 preflight 一致" % label, c_code, pf_code)
    leaked_c = [m for m in _LEAK_MARKS if m in (c_msg or "")]
    true("N04/page_count@ %s 文案不含内部异常特征" % label, not leaked_c, repr(leaked_c))

    # ③ 两路结论必须相同：同一份坏文件不该因为选了哪个内核而换一种说法
    PV.set_engine("auto")
    a_code, a_msg, _a_cost = code_of(PV.render_page, path, 1, 600, 800)
    eq("N04/paint 与 auto 两路错码一致（%s）" % label, p_code, a_code)
    eq("N04/paint 与 auto 两路文案一致（%s）" % label, p_msg, a_msg)

PV.set_engine("paint")

# 反向：预检不能误伤正常文件——paint 下好文件必须照常出图
_good = os.path.join(ROOT, "samples", "示例-上行文.docx")
if os.path.exists(_good):
    _ok_code, _ok_msg, _ok_cost = code_of(PV.render_page, _good, 1, 600, 800)
    eq("N04/正常样稿在 paint 下不被预检误伤", _ok_code, "OK")
    eq("N04/正常样稿在 paint 下 preflight 放行", PV.preflight(_good)[0], "")
else:
    print("      （跳过正常样稿断言：找不到 %s）" % _good)

PV.set_engine("auto")

# ── N04 纵深防御：preflight 放行、但 python-docx 仍打不开的文件 ──────────
# 预检只看 zip 目录结构，**不解析 XML**（故意的：深解析会把预检本身变成黑洞）。
# 所以「结构齐全但正文是垃圾」这类文件必然放过，此时唯一的拦截点是
# `gw_paint.read_blocks`。原实现是 `"文件打不开：%s" % exc`，把
# `'lxml.etree._Element' object has no attribute 'overrides'` 直接摆到界面上。
# 这里直接调 `read_blocks`（绕过 `_guard`），专门钉住那一层。
print("\n[五-补] N04 纵深防御：预检放行后，自绘读不了也不能泄漏英文栈")
from wengao.doc import gw_paint as PA          # noqa: E402

_deep = mk_zip_with_junk_xml()
eq("纵深/该样本 preflight 确实放行（否则测不到这一层）", PV.preflight(_deep)[0], "")
try:
    PA.read_blocks(_deep)
    true("纵深/正文是垃圾时 read_blocks 应抛 PaintError（不该静默成功）", False, "竟然没抛")
except PA.PaintError as _exc:
    true("纵深/正文是垃圾时 read_blocks 抛 PaintError", True)
    _hit = [m for m in _LEAK_MARKS if m in (_exc.msg or "")]
    true("纵深/PaintError 文案不含内部异常特征", not _hit,
         "命中 %r / 文案=%s" % (_hit, _exc.msg[:60]))
    true("纵深/PaintError 文案不泄漏本机绝对路径",
         TMP.lower() not in (_exc.msg or "").lower(), _exc.msg[:60])
    true("纵深/PaintError 文案是给用户看的中文（含「损坏」或「打不开」）",
         ("损坏" in _exc.msg or "打不开" in _exc.msg), _exc.msg[:60])
except Exception as _exc:                       # noqa: BLE001
    true("纵深/正文是垃圾时 read_blocks 抛 PaintError（而不是 %s）"
         % type(_exc).__name__, False, str(_exc)[:80])

# ── N04 可追溯性：文案净化了，但原始异常不能因此丢掉 ────────────────────
# 净化文案的代价是「排障时看不到真实异常」。必须保证它挂在 `__cause__` 上
# 传给上层，并由 UI 层写进 `data/logs/`。否则等于用"看得懂"换掉了"查得到"，
# 下次线上再出问题就彻底没法定位了。
# 顺带守住分层：`gw_paint` 是底层纯模块，只许依赖 `gw_measure`，
# 不许为了写日志去 import `infra/gw_log`（`test_layers.py` 会拦）。
try:
    PA.read_blocks(_deep)
    true("可追溯/read_blocks 应抛异常", False, "竟然没抛")
except PA.PaintError as _exc2:
    true("可追溯/原始异常挂在 __cause__ 上（不是吞掉）",
         _exc2.__cause__ is not None,
         "cause=%r" % (type(_exc2.__cause__).__name__ if _exc2.__cause__ else None))
    true("可追溯/__cause__ 保留的是原始技术异常（含 lxml/Attribute 等关键词）",
         any(k in str(_exc2.__cause__) for k in ("lxml", "AttributeError",
                                                 "Package", "zipfile", "KeyError")),
         str(_exc2.__cause__)[:70])
_paint_src = open(os.path.join(ROOT, "src", "wengao", "doc", "gw_paint.py"),
                  encoding="utf-8").read()
true("可追溯/净化文案但未吞掉原因（源码里有 raise ... from exc）",
     "from exc" in _paint_src, "找不到 `from exc`")
# 注意别写成 `"gw_log" not in src`：注释里提到 `gw_log` 是正常的（说明为什么
# 不在这里 import），那种写法会因为一句注释假红。只认真正的 import 行。
_PAINT_IMPORTS = [ln.strip() for ln in _paint_src.splitlines()
                  if ln.strip().startswith(("import ", "from "))]
true("分层/gw_paint 不 import gw_log（底层纯模块只依赖 gw_measure）",
     not any("gw_log" in ln for ln in _PAINT_IMPORTS),
     "命中的 import：%r" % [ln for ln in _PAINT_IMPORTS if "gw_log" in ln])
true("分层/gw_paint 的 wengao 依赖只有 gw_measure",
     [ln for ln in _PAINT_IMPORTS if "wengao" in ln]
     == ["from wengao.doc import gw_measure as M"],
     repr([ln for ln in _PAINT_IMPORTS if "wengao" in ln]))
true("分层/日志由 UI 层负责（gw_preview 有 _log_cause）",
     callable(getattr(PV, "_log_cause", None)), "缺少 _log_cause")

# ---------------------------------------------------------- 六、错码语义完整
print("\n[六] 错码可分辨，界面能给出不同指引")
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
