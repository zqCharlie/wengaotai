# -*- coding: utf-8 -*-
"""O12 / O15 专项：原子落盘与临时目录治理。

这两条都是「平时看不见、出事才致命」的约束，所以测试必须真的制造事故：
- O12：在替换前抛异常，看原目标字节是否**一个都没变**、目录里有没有残留；
  在 save 中途写坏（模拟断电半截包），看会不会污染旧成品。
- O15：造 3 种前缀的陈旧目录 + 1 个活动目录，看清理只收陈旧且跳过活动。

跑法：cd tests && python test_o12_o15.py
"""
import hashlib
import io
import os
import shutil
import sys
import time
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SRC = os.path.join(ROOT, "src")
sys.path.insert(0, SRC)

from wengao.infra import gw_atomic as AT      # noqa: E402
from wengao.infra import gw_paths as P       # noqa: E402
from wengao.doc import gw_engine as E         # noqa: E402
from wengao.doc import gw_docx as D           # noqa: E402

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


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def box(name):
    d = os.path.join(P.temp_dir(), "gw-o12test-%s" % name)
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d, exist_ok=True)
    return d


def make_docx(path, text="正文"):
    """造一份最小的合法 docx（真 zip，含 word/document.xml）。"""
    from docx import Document
    doc = Document()
    doc.add_paragraph(text)
    doc.save(path)
    return path


def parts_in(d):
    return [n for n in os.listdir(d) if AT.is_part(n)]


def main():
    d = box("%d" % os.getpid())

    print("一、临时文件名带原扩展名、落在目标同目录")
    dst = os.path.join(d, "报告_排版.docx")
    tmp = AT.part_path(dst)
    eq("同目录", os.path.dirname(tmp), d)
    true("带 .docx 扩展名（Word 打开不弹格式框）", tmp.endswith(".docx"), tmp)
    true("含 gwpart 标记", AT.PART_TAG in os.path.basename(tmp))
    true("以点开头（资源管理器不显眼）", os.path.basename(tmp).startswith("."))
    eq("两次算出的名字不同（并发安全）", AT.part_path(dst) == tmp, False)
    eq("is_part 认得自己的产物", AT.is_part(tmp), True)
    eq("is_part 不误认成品", AT.is_part(dst), False)
    eq("kind_of docx", AT.kind_of("a.DOCX"), AT.KIND_DOCX)
    eq("kind_of pdf", AT.kind_of("a.pdf"), AT.KIND_PDF)
    eq("kind_of 其它", AT.kind_of("a.txt"), AT.KIND_RAW)

    print("\n二、自检：半截/空/伪造的成品一律不放过")
    empty = os.path.join(d, "empty.docx")
    open(empty, "wb").close()
    try:
        AT.verify(empty, AT.KIND_DOCX)
        eq("空 docx 被拒", False, True)
    except AT.AtomicError as exc:
        eq("空 docx 被拒", exc.code, "VERIFY")

    fake = os.path.join(d, "fake.docx")
    with open(fake, "wb") as f:
        f.write(b"not a zip at all")
    try:
        AT.verify(fake, AT.KIND_DOCX)
        eq("非 zip 被拒", False, True)
    except AT.AtomicError as exc:
        eq("非 zip 被拒", exc.code, "VERIFY")

    nozip = os.path.join(d, "nobody.docx")
    with zipfile.ZipFile(nozip, "w") as z:
        z.writestr("hello.txt", "x")
    try:
        AT.verify(nozip, AT.KIND_DOCX)
        eq("缺 word/document.xml 被拒", False, True)
    except AT.AtomicError as exc:
        eq("缺 word/document.xml 被拒", exc.code, "VERIFY")

    good = make_docx(os.path.join(d, "good.docx"))
    eq("合法 docx 通过", AT.verify(good, AT.KIND_DOCX), True)

    badpdf = os.path.join(d, "bad.pdf")
    with open(badpdf, "wb") as f:
        f.write(b"%PDF-1.7\n" + b"x" * 200)          # 有头无尾
    try:
        AT.verify(badpdf, AT.KIND_PDF)
        eq("缺 %%EOF 的 PDF 被拒", False, True)
    except AT.AtomicError as exc:
        eq("缺 %%EOF 的 PDF 被拒", exc.code, "VERIFY")
    goodpdf = os.path.join(d, "good.pdf")
    with open(goodpdf, "wb") as f:
        f.write(b"%PDF-1.7\n" + b"y" * 200 + b"\n%%EOF\n")
    eq("完整 PDF 通过", AT.verify(goodpdf, AT.KIND_PDF), True)

    print("\n三、写成功：目标出现完整文件，临时件不残留")
    target = os.path.join(d, "成品.docx")
    before = parts_in(d)
    with AT.atomic_output(target, AT.KIND_DOCX) as t:
        shutil.copy2(good, t)
    eq("目标已生成", os.path.isfile(target), True)
    eq("目标 sha 与源一致", sha(target), sha(good))
    eq("临时件已清空", parts_in(d), before)

    print("\n四、写失败：原目标一个字节都不变，不留残留")
    old_sha = sha(target)
    try:
        with AT.atomic_output(target, AT.KIND_DOCX) as t:
            with open(t, "wb") as f:
                f.write(b"half written")     # 模拟写到一半断电
            raise RuntimeError("模拟磁盘满")
    except RuntimeError:
        pass
    eq("原目标内容未变", sha(target), old_sha)
    eq("不留 .gwpart", parts_in(d), before)

    print("\n五、自检不过时也不替换（写到一半但没抛异常的情况）")
    try:
        with AT.atomic_output(target, AT.KIND_DOCX) as t:
            with open(t, "wb") as f:
                f.write(b"truncated zip")    # 不抛异常，但内容不是合法 docx
        eq("应抛 AtomicError", False, True)
    except AT.AtomicError as exc:
        eq("自检拦截", exc.code, "VERIFY")
    eq("原目标仍未被污染", sha(target), old_sha)
    eq("仍无残留", parts_in(d), before)

    print("\n六、目标被占用：给 LOCKED 而不是崩溃")
    locked = os.path.join(d, "occupied.docx")
    shutil.copy2(good, locked)
    real_replace = os.replace
    calls = {"n": 0}

    def boom(a, b):
        calls["n"] += 1
        raise PermissionError(13, "being used by another process")
    os.replace = boom
    try:
        with AT.atomic_output(locked, AT.KIND_DOCX) as t:
            shutil.copy2(good, t)
        eq("应抛 AtomicError", False, True)
    except AT.AtomicError as exc:
        eq("占用翻成 LOCKED", exc.code, "LOCKED")
        true("提示里说清怎么办", "关掉" in (exc.hint or ""), exc.hint or "")
    finally:
        os.replace = real_replace
    eq("占用时旧文件仍可读", AT.verify(locked, AT.KIND_DOCX), True)
    eq("占用时也不留临时件", parts_in(d), before)

    print("\n七、原子写在引擎里真的接上了（不再 doc.save(dst)）")
    eng_src = io.open(os.path.join(SRC, "wengao", "doc", "gw_engine.py"),
                      encoding="utf-8").read()
    true("引擎 import 了 gw_atomic", "import gw_atomic as ATOMIC" in eng_src)
    eq("引擎里没有裸 doc.save(dst)", "doc.save(dst)" in eng_src, False)
    # 原断言查的是「引擎源码里出现 ATOMIC.atomic_output(dst 字样」。O12 之后
    # 写盘下沉到写入层 gw_docx.save_docx，引擎只留一句 save_docx(doc, dst)，
    # 于是这条按字面找不到——但功能没退。改为真跑一次，数原子写到底走了几次、
    # 作用在谁身上：比查字符串强，改哪一层都不影响它成立。
    from contextlib import contextmanager
    real_atomic = D.ATOMIC.atomic_output
    hits = []

    @contextmanager
    def spy(target, kind=None, *a, **kw):
        hits.append((target, kind))
        with real_atomic(target, kind, *a, **kw) as tmp:
            yield tmp

    live_src = make_docx(os.path.join(d, "live.docx"), "关于报送测试情况的通知")
    live_out = os.path.join(d, "live_out")
    os.makedirs(live_out, exist_ok=True)
    D.ATOMIC.atomic_output = spy
    try:
        got_docx, _ = E.process_file(live_src, live_out, E.PRESETS["gb9704"],
                                     fonts=(set(), set()), log=lambda *a: None)
    finally:
        D.ATOMIC.atomic_output = real_atomic
    eq("真跑一遍恰好走了一次原子写", len(hits), 1)
    eq("原子写落在最终成品路径上", hits[0][0] if hits else None, got_docx)
    eq("按 docx 类型自检（不是 raw）", hits[0][1] if hits else None, AT.KIND_DOCX)
    eq("成品真的落到盘上且完整", AT.verify(got_docx, AT.KIND_DOCX), True)
    eq("成品目录没留 .gwpart", parts_in(live_out), [])

    docx_src = io.open(os.path.join(SRC, "wengao", "doc", "gw_docx.py"),
                       encoding="utf-8").read()
    eq("PDF 不再直接写目标", "_save_as(doc, os.path.abspath(pdf_path)" in docx_src, False)
    true("pin_tail 在临时副本上改", "shutil.copy2(docx_path, work)" in docx_src)
    eq("pin_tail 不再对成品 Save 原路径",
       "doc.Save()" in docx_src and "ATOMIC.replace_file(work, docx_path)" in docx_src, True)

    print("\n八、O13：锁已透传到 process_file")
    import inspect
    sig = inspect.signature(E.process_file)
    true("process_file 有 should_stop", "should_stop" in sig.parameters)
    eq("默认值让老调用方不受影响", sig.parameters["should_stop"].default, None)
    # 真取消一次：should_stop 恒真时应在开始前后抛 Cancelled
    try:
        E.process_file(good, d, E.PRESETS["gb9704"], fonts=(set(), set()),
                       should_stop=lambda: True)
        eq("取消应抛 Cancelled", False, True)
    except E.Cancelled:
        eq("取消抛 Cancelled", True, True)

    print("\n九、O15：统一前缀与旧前缀都认")
    eq("新前缀 gw-", P.is_temp_name("gw-fmt-abc"), True)
    eq("旧前缀 gwfmt_", P.is_temp_name("gwfmt_abc"), True)
    eq("旧前缀 gwconv_", P.is_temp_name("gwconv_abc"), True)
    eq("旧前缀 gongwen-", P.is_temp_name("gongwen-abc"), True)
    eq("业务目录不算临时", P.is_temp_name("排版结果"), False)

    box_t = box("temp")
    old = time.time() - 3 * 86400

    def mk(name, age_days):
        p = os.path.join(box_t, name)
        os.makedirs(p, exist_ok=True)
        f = os.path.join(p, "x.txt")
        with open(f, "w", encoding="utf-8") as fh:
            fh.write("x")
        t = time.time() - age_days * 86400
        os.utime(f, (t, t))
        os.utime(p, (t, t))
        return p

    a = mk("gw-fmt-old", 3)
    b = mk("gwconv_old", 2)
    c = mk("gongwen-old", 5)
    fresh = mk("gw-conv-fresh", 0)
    keep_biz = mk("排版结果", 9)
    # 活动目录：登记后即使很旧也不许删
    live = mk("gw-fmt-live", 4)
    P._ACTIVE_TEMP.add(os.path.abspath(live))

    real_temp = P.temp_dir
    P.temp_dir = lambda: box_t
    try:
        got = P.cleanup_stale_temp(24)
    finally:
        P.temp_dir = real_temp
        P._ACTIVE_TEMP.discard(os.path.abspath(live))

    eq("删掉 3 个陈旧临时目录", sorted(got["removed"]), ["gongwen-old", "gw-fmt-old", "gwconv_old"])
    eq("陈旧目录确实没了", [os.path.exists(x) for x in (a, b, c)], [False, False, False])
    eq("新目录保留", os.path.isdir(fresh), True)
    eq("非本程序前缀的业务目录保留", os.path.isdir(keep_biz), True)
    eq("活动目录保留", os.path.isdir(live), True)
    true("kept 里说明保留了谁", set(got["kept"]) >= {"gw-conv-fresh", "gw-fmt-live"},
         str(got["kept"]))
    eq("非本程序前缀的目录连「考虑过」都不算（不进 removed/kept）",
       "排版结果" in got["removed"] or "排版结果" in got["kept"], False)
    # 12 小时阈值下 3 天的仍删、1 天内仍留
    d2 = mk("gw-fmt-day2", 2)
    P.temp_dir = lambda: box_t
    try:
        got2 = P.cleanup_stale_temp(12)
    finally:
        P.temp_dir = real_temp
    eq("12 小时阈值也删 2 天前的", "gw-fmt-day2" in got2["removed"], True)
    eq("12 小时阈值不动当天的", "gw-conv-fresh" in got2["kept"], True)

    print("\n十、原子临时文件也在清理范围内")
    pd = box("parts")
    stale_part = os.path.join(pd, ".a.gwpart-1-0001.docx")
    with open(stale_part, "wb") as f:
        f.write(b"x")
    old_t = time.time() - 3 * 86400
    os.utime(stale_part, (old_t, old_t))
    fresh_part = os.path.join(pd, ".b.gwpart-2-0002.docx")
    with open(fresh_part, "wb") as f:
        f.write(b"x")
    gone = AT.cleanup_parts([pd], hours=24)
    eq("陈旧 .gwpart 被清", [os.path.basename(x) for x in gone], [".a.gwpart-1-0001.docx"])
    eq("新 .gwpart 保留", os.path.exists(fresh_part), True)
    eq("sweep 等价于按天", AT.sweep([pd], days=1), [])

    print("\n十一、Office 进程不许堆积（真凶是它，不是算法）")
    # 真事：一次性能基准跑下来攒了 10 个 wps + 1 个 et，15.6G 内存只剩 1.25G，
    # 随后 200 页排版从 5.9s 涨到 10.7s（×1.8），被性能门禁判成「真回退」，
    # 而代码一行没改。根因是三处 `try: app.Quit() except: pass`——
    # WPS 的 Quit 常「返回成功但进程不退」，异常还被吞掉。
    # 这里不真的开 Office（CI 上未必有），只钉住三件事：
    src = open(os.path.join(os.path.dirname(HERE), "src", "wengao", "doc",
                            "gw_docx.py"), encoding="utf-8").read()
    # ① 有一个统一释放函数，且它会兜底强杀（不是只调 Quit 就算）
    true("有统一释放函数 _release_app", "def _release_app(" in src)
    true("释放时按 PID 兜底强杀", "taskkill" in src and "/PID" in src)
    # ② 三处该释放的地方都用它，不再有裸 `try: app.Quit() except: pass`
    bare = src.count("try:\n            app.Quit()\n        except Exception:\n            pass")
    true("不再有裸 try/Quit/except:pass（那是吞异常）", bare == 0, "发现 %d 处" % bare)
    true("三处调用点都改走 _release_app",
         src.count("_release_app(app)") >= 3, "共 %d 处" % src.count("_release_app(app)"))
    # ③ PID 存活探测自己不能抛（查不到就当不在，别让释放失败毁掉成品）
    try:
        from wengao.doc import gw_docx as _DOCX
        got = _DOCX._pid_alive(999999)      # 几乎不可能存在的 PID
        true("探测不存在的 PID 返回 False 且不抛", got is False, got)
    except AttributeError:
        true("_pid_alive 可调用", False, "没这个函数")

    shutil.rmtree(d, ignore_errors=True)
    shutil.rmtree(box_t, ignore_errors=True)
    shutil.rmtree(pd, ignore_errors=True)

    print("\n结果：%s" % ("全部通过" if not FAILS else
                        "失败 %d 项：\n  %s" % (len(FAILS), "\n  ".join(FAILS))))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
