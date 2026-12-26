# -*- coding: utf-8 -*-
"""A4 预览：docx → PDF（Word 或 WPS）→ 位图（pypdfium2），带磁盘缓存与明确的失败原因。

预览是「看效果」用的旁路：任何一步失败都只返回原因，绝不影响排版与校验本身。

质检 R08：COM 打开损坏文档没有超时，默认 auto 走 WPS 时会几十秒不返回（挂起）。
现在分三道闸：
1) `preflight()` 先看文件本身（zip 结构 / OLE 加密容器 / 0 字节），必然打不开的
   直接报错，连 COM 都不进；
2) `_export_pdf_timed()` 把导 PDF 放进工作线程并硬超时，超时只清掉**本次新拉起**
   的 WPS/Word 进程（快照差值，绝不动用户正开着的），不让进程残留；
3) 超时/失败按内核链回退（auto → wps → word），再不行回到离线自绘，
   并把这个原因记在 `last_note()` 里给界面显示，不静默换路。
"""
import hashlib
import os
import subprocess
import threading
import time
import zipfile

from wengao.doc import gw_engine as E

# 预览用哪个内核：paint（离线自绘，不借 Office）/ auto（WPS 优先，v2.28 起）/ word / wps
ENGINE = "auto"
_ENGINES = ("paint", "auto", "word", "wps")
_LAST = {"mode": "", "note": ""}   # 最近一次真正画出来用的是哪条路：paint / pdf

# 导 PDF 的硬超时（秒）。COM 调用本身没有超时，坏文件就是黑洞。
# 可用 GONGWEN_PREVIEW_TIMEOUT 覆盖，但夹在 [5, 120] 内，避免被设成 0 或无穷。
_DEFAULT_TIMEOUT = 20.0


def _export_timeout():
    raw = os.environ.get("GONGWEN_PREVIEW_TIMEOUT") or ""
    try:
        val = float(raw)
    except (TypeError, ValueError):
        return _DEFAULT_TIMEOUT
    return max(5.0, min(val, 120.0))


# 已经超时过的内核：同一个进程里不再重试，免得每次预览都白等 20 秒
_HUNG_ENGINES = set()

# docx 系（必须是 zip 容器）：若头是 OLE，说明被 Office 加密了，不是损坏
_ZIP_EXTS = (".docx", ".dotx", ".docm")
_OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_ZIP_MAGIC = b"PK\x03\x04"
# Windows 上会调起的 Office 进程名（小写）。只用于「超时后清理自己新拉起的」
_OFFICE_EXE = ("wps.exe", "wpsoffice.exe", "wpscloudsvr.exe", "et.exe", "winword.exe")


def last_note():
    """上一次为什么换了路（回退到自绘 / 跳过某内核），空串表示没发生过"""
    return _LAST.get("note", "")


def set_engine(key):
    global ENGINE
    ENGINE = key if key in _ENGINES else "auto"
    return ENGINE


def mode():
    """这次会用哪条路，以及为什么（用于界面上那句话，别让人猜）"""
    if ENGINE == "paint":
        return "paint", "离线自绘"
    if E.office_engine(ENGINE):
        return "pdf", ""
    if ENGINE == "auto":
        return "paint", "本机没有 Word / WPS，改用离线自绘"
    return "paint", "没找到 %s，改用离线自绘" % ("Word" if ENGINE == "word" else "WPS")


def last_mode():
    return _LAST.get("mode", "")


def diffs():
    """离线自绘与 Word 的已知差异（验收要求明写出来，不藏）"""
    return [
        "字距：整行略宽时按比例压缩，不做 Word 那种逐字微调",
        "断行：只判常见行首/行末禁则，没有完整的标点挤压与英文断词",
        "表格：只画行列线与单元格文字，合并单元格、底纹、斜线不还原",
        "页眉页脚、页码、装订线不画（它们由版式层保证，不靠预览看）",
        "页数：按版心逐行累加，与 Word 导出偶有 ±1 页出入时以 Word 为准；"
        "长稿会累积偏差（200 页稿实测 182 页对 Word 191 页，差 4.7%——自绘满页放 22 行，"
        "Word 同一行距下实际只放 21 行）",
    ]


class PreviewError(Exception):
    def __init__(self, code, msg):
        Exception.__init__(self, msg)
        self.code = code
        self.msg = msg


def preflight(path):
    """打开前先看文件本身，能被 COM 卡死的典型情况在这里就挡住。

    返回 `(code, msg)`：code 为空串表示「看着没问题，可以交给内核」，
    否则是 `ENCRYPTED` / `DAMAGED` / `EMPTY` 之一及一句给用户看的中文原因。
    只做零依赖的头部与 zip 目录检查，不解析 XML，几十毫秒内出结果。
    """
    try:
        size = os.path.getsize(path)
    except OSError:
        return "DAMAGED", "找不到这个文件，可能已被移动或删除。"
    if size == 0:
        return "EMPTY", "文件是空的（0 字节），可能没下载完。"

    ext = os.path.splitext(path)[1].lower()
    try:
        with open(path, "rb") as fh:
            head = fh.read(8)
    except OSError as exc:
        return "DAMAGED", "文件读不动：%s" % exc

    # OLE 复合文档：加密的 docx 会变成 OLE，旧格式 .doc/.wps 也是这个头
    if head.startswith(_OLE_MAGIC):
        if ext in _ZIP_EXTS:
            return "ENCRYPTED", "文档已加密，请先解除密码保护后再排版。"
        return "", ""                  # 旧格式交给转换器判断，不在这里拦

    if ext in _ZIP_EXTS:
        if not head.startswith(_ZIP_MAGIC):
            return "DAMAGED", "这个文件不是有效的 .docx（文件头不对），可能已损坏或扩展名被改过。"
        try:
            with zipfile.ZipFile(path) as zf:
                names = set(zf.namelist())
                bad = zf.testzip()
        except zipfile.BadZipFile:
            return "DAMAGED", "文档打不开，可能已损坏（压缩包结构坏了）。"
        except (OSError, RuntimeError, ValueError) as exc:
            return "DAMAGED", "文档打不开，可能已损坏：%s" % exc
        if bad:
            return "DAMAGED", "文档打不开，可能已损坏（内部条目 %s 校验失败）。" % bad
        if "word/document.xml" not in names:
            return "DAMAGED", "这不是 Word 文档（缺少正文部件 word/document.xml）。"
    return "", ""


def _guard(path):
    r"""N04：两路内核（PDF 与离线自绘）共用的同一道闸，坏文件不放进任何一条路。

    ── 为什么需要这个函数 ──────────────────────────────────────────────
    `preflight()` 原先**只在 `pdf_for()` 里调用**，而 `render_page()` / `page_count()`
    在 `mode()[0] == "paint"`（用户显式选了离线自绘，或 auto 因无 Office 而回退到
    paint）时**在调用 `pdf_for()` 之前就 return 了**，于是整条预检被绕过。

    实测（5 个坏文件，2026-12-25）退化有两类：

    ① **错码**：`EMPTY` 与 `ENCRYPTED` 都被自绘报成 `DAMAGED`。
       加密文档被说成"文件打不开"最要命——用户按提示去重新下载，怎么下都是同一份
       加密文件，永远修不好。preflight 明明算出了正确原因，却在 paint 路上没人用。

    ② **文案泄漏内部异常**：`gw_paint.read_blocks` 是
       `raise PaintError("DAMAGED", "文件打不开：%s" % exc)`，把 python-docx 的原文
       直接拼进界面，用户看到的是
       `Package not found at 'C:\Users\<用户名>\...\empty.docx'`
       这种带本机绝对路径和英文栈信息的句子。`_plain_reason()` 只给回退路径用，
       走 paint 这条路根本没经过它。

    所以这里做成「先预检，判不过就抛 `PreviewError`」，让 paint 与 pdf 得到**同一个
    错码和同一句中文**。预检只读文件头和 zip 目录，几十毫秒，对正常文件可忽略。
    """
    code, msg = preflight(path)
    if code:
        raise PreviewError(code, msg)


def _office_pids():
    """当前在跑的 Office 进程 pid 集合；拿不到就回空集（清理时自然什么都不杀）。

    ── 2026-12-25（Batch10 附带的真缺陷）：`stdout` 可能是 None ──────────
    原实现直接 `subprocess.run(...).stdout` 然后 `.splitlines()`，在本机实测崩了：
    `AttributeError: 'NoneType' object has no attribute 'splitlines'`。

    触发条件很隐蔽——**只在有进程名含非 ASCII 字节时发生**：`text=True` 走 locale
    编码（中文系统是 GBK），`tasklist` 输出的进程描述里带中文时，若解码器按别的
    编码去读（本机实测按 UTF-8 去解 GBK 的 0xd4 字节）就抛 UnicodeDecodeError，
    子进程管道读线程死掉，`CompletedProcess.stdout` 落成 **None**。

    这个缺陷平时看不出来：机器上没跑 WPS/Word 时输出很短、纯 ASCII，一切正常；
    一旦用户开着 WPS（正是"超时要清理进程"的场景！）就可能崩在清理逻辑里。
    脆弱点有两处，都要补：
      ① 显式 `encoding="mbcs"` + `errors="replace"`，不再让 locale 猜；
      ② `out or ""` 兜底，即便拿到 None 也当空输出处理。
    """
    if os.name != "nt":
        return set()
    try:
        out = subprocess.run(
            ["tasklist", "/fo", "csv", "/nh"], capture_output=True, text=True,
            encoding="mbcs", errors="replace",
            timeout=8, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).stdout
    except (OSError, subprocess.SubprocessError, UnicodeDecodeError):
        return set()
    pids = set()
    # out 可能是 None（见上面的 docstring），统一兜成空串
    for line in (out or "").splitlines():
        cells = [c.strip('"') for c in line.split('","')]
        if len(cells) < 2 or cells[0].strip('"').lower() not in _OFFICE_EXE:
            continue
        try:
            pids.add(int(cells[1]))
        except (TypeError, ValueError):
            continue
    return pids


def _kill_new_office(before):
    """只杀 before 之后新出现的 Office 进程。

    超时的那一刻，本次 DispatchEx 拉起的 WPS 还在跑；直接 Quit 早就粘住了，
    所以按前后快照求差集精确清理。用户自己开着的 WPS 不在差集里，不会被误杀。
    """
    new = _office_pids() - set(before or ())
    if not new:
        return 0
    killed = 0
    for pid in sorted(new):
        try:
            subprocess.run(
                ["taskkill", "/pid", str(pid), "/t", "/f"], capture_output=True,
                timeout=8, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            killed += 1
        except (OSError, subprocess.SubprocessError):
            pass
    return killed


def _export_pdf_timed(docx_path, pdf_path, engine, timeout=None):
    """带硬超时的导 PDF。

    COM 的 Documents.Open 卡住时不会抛异常也不会返回，只能靠外部计时 + 清理进程。
    这里用线程而不是多进程：pywin32 的 DispatchEx 在工作线程里同样可用，超时后
    主线程继续走回退逻辑，卡住的线程随进程退出一起消失（不 join，避免二次卡死）。
    """
    limit = _export_timeout() if timeout is None else timeout
    box = {"done": False, "exc": None}

    def work():
        # ── N03（Batch10）：子线程必须自己 CoInitialize ──────────────────
        # COM 初始化是**线程局部**的，绝不从父线程继承。调用方（main.py、
        # gw_taskrun.py）在主线程里 CoInitialize 过，对这个新线程毫无作用。
        # 不初始化就直接 DispatchEx，会拿到 `CoInitialize has not been called`，
        # _office_app 捕获后抛 NO_OFFICE → pdf_for 试完 wps/word 全失败 →
        # 恒降级到离线自绘。结果就是「装了 Word/WPS 的机器反而一直看自绘」，
        # 而且用户完全不知道为什么。这个坑在 Linux 上永远测不出来（没有 COM）。
        com_inited = False
        try:
            import pythoncom
            pythoncom.CoInitialize()
            com_inited = True
        except Exception:                 # noqa: BLE001  没有 pywin32 就照旧走
            pass
        try:
            E.export_pdf(docx_path, pdf_path, engine)
        except BaseException as exc:      # noqa: BLE001  线程里必须兜住，否则静默消失
            box["exc"] = exc
        finally:
            box["done"] = True
            # 必须成对释放。线程马上结束，漏掉也只是泄漏；但同一个线程池若复用
            # 就会累积引用计数，所以按规矩收尾。
            if com_inited:
                try:
                    pythoncom.CoUninitialize()
                except Exception:         # noqa: BLE001
                    pass

    before = _office_pids()
    th = threading.Thread(target=work, name="gw-preview-export", daemon=True)
    started = time.monotonic()
    th.start()
    th.join(limit)
    if not box["done"]:
        killed = _kill_new_office(before)
        _HUNG_ENGINES.add(engine)
        raise PreviewError(
            "TIMEOUT",
            "预览超时：%s 在 %.0f 秒内没能把文档转成 PDF，可能文件损坏或卡住了。"
            "（已清理 %d 个残留进程）" % (
                "WPS" if engine == "wps" else "Word", limit, killed))
    if box["exc"] is not None:
        raise box["exc"]
    return time.monotonic() - started


def _engine_chain():
    """按当前设置给出内核优先级列表，用于失败回退。"""
    if ENGINE == "paint":
        return []
    if ENGINE in ("word", "wps"):
        first = [ENGINE]
    else:                                  # auto：与 office_engine 一致，WPS 优先
        first = ["wps", "word"]
    out = []
    for kind in first:
        if kind in _HUNG_ENGINES:
            continue
        if E.office_engine(kind):
            out.append(kind)
    return out


_TECH_HINTS = (
    "CoInitialize", "CoCreateInstance", "COM", "pywin32", "pythoncom",
    "Dispatch", "lxml", "_Element", "overrides", "docx.opc",
    "Traceback", "AttributeError", "TypeError", "KeyError", "ValueError",
)


def _plain_reason(why):
    """把技术性异常文本换成用户能懂的一句话（N03）。

    note 是直接显示在预览区下方给用户看的，不能出现 `CoInitialize has not
    been called`、`'lxml.etree._Element' object has no attribute 'overrides'`
    这类东西——用户看不懂，还会以为软件坏了。原始异常由调用方写调试日志。
    """
    text = str(why or "").strip()
    if not text:
        return "Word/WPS 调用失败，已改用离线预览。"
    low = text.lower()
    if "coinitialize" in low or "coinitialize has not been called" in low:
        return "Word/WPS 调用失败（组件未初始化），已改用离线预览。"
    if any(h.lower() in low for h in _TECH_HINTS):
        return "Word/WPS 调用失败，已改用离线预览。"
    return text


def _log_cause(path, exc):
    """N04：把底层原始异常写进调试日志，界面只留中文说明。

    为什么日志放在这一层写：`gw_paint` 是**底层纯模块**，分层约定只允许依赖
    `gw_measure`（`test_layers.py` 会拦），所以它用 `raise ... from exc` 把原始
    异常挂在 `__cause__` 上传上来，由这里负责落盘。这样既守住分层，
    又保住「排障时能查到真实异常」这个能力。

    日志里只留文件名不留完整路径：`data/logs/*.jsonl` 有可能被用户打包发出来，
    不该把 `C:\\Users\\<用户名>` 带出去。
    """
    try:
        from wengao.infra import gw_log as L
        L.log("preview.paint_read_failed", module="preview", level="warn",
              file=os.path.basename(str(path)),
              err="%s: %s" % (type(exc).__name__, exc))
    except Exception:                           # noqa: BLE001
        pass                                    # 记日志失败绝不能影响预览


def _paint_call(fn, docx_path, *args, **kwargs):
    """调 `gw_paint` 的统一封装：`PaintError` 转 `PreviewError`，原始异常入日志。

    N04 之前两处（`_fallback_paint` / `render_page` / `page_count`）各自
    `except PA.PaintError as exc: raise PreviewError(exc.code, exc.msg)`，
    `__cause__` 里的原始异常就此断掉。走这个封装，三条路都能留证据。
    """
    from wengao.doc import gw_paint as PA
    try:
        return fn(docx_path, *args, **kwargs)
    except PA.PaintError as exc:
        cause = exc.__cause__
        if cause is not None:
            _log_cause(docx_path, cause)
        raise PreviewError(exc.code, exc.msg)


def _fallback_paint(docx_path, page, box_w, box_h, dpi_cap, why):
    """回退到离线自绘，并把原因记下来（界面能看到「为什么不是 Word 效果」）"""
    from wengao.doc import gw_paint as PA
    _LAST["mode"] = "paint"
    _LAST["note"] = _plain_reason(why)
    return _paint_call(PA.render_page, docx_path, page, box_w, box_h,
                       max_px_per_mm=min(4.2, dpi_cap / 25.4))


def cache_dir():
    """预览缓存：数据根目录 cache/preview，不再写 %TEMP%/LOCALAPPDATA"""
    from wengao.infra import gw_paths as P
    d = os.path.join(P.cache_dir(), "preview")
    try:
        os.makedirs(d, exist_ok=True)
    except Exception:
        d = os.path.join(P.temp_dir(), "gw_preview")
        os.makedirs(d, exist_ok=True)
    return d


def _stamp(path):
    try:
        st = os.stat(path)
        return "%s|%d|%d" % (os.path.abspath(path).lower(), st.st_mtime_ns, st.st_size)
    except Exception:
        return os.path.abspath(path).lower()


def _key(path, page):
    return hashlib.md5((_stamp(path) + "|p%d" % page).encode("utf-8")).hexdigest()[:20]


def pdf_for(docx_path):
    """docx 缓存成 PDF；返回 (pdf_path, 是否新转)。Word 不在就用 WPS。

    R08：先预检、再带超时导出、失败按内核链回退；回退不了就报明确的错，
    绝不无提示地把损坏文件交给 COM 一直等下去。
    """
    _guard(docx_path)          # N04：与 paint 分支共用同一道闸

    chain = _engine_chain()
    if not chain:
        raise PreviewError("NO_OFFICE",
                           "预览要先把 docx 导成 PDF，本机 Word 与 WPS 都没有。")
    # 缓存键带上实际内核：同一份文件用 WPS 与 Word 导出的 PDF 不一定相同
    key = hashlib.md5((_stamp(docx_path) + "|pdf|" + ENGINE + "|" + ",".join(chain))
                      .encode("utf-8")).hexdigest()[:20]
    out = os.path.join(cache_dir(), key + ".pdf")
    if os.path.exists(out) and os.path.getsize(out) > 1024:
        return out, False

    tmp = out + ".part.pdf"
    errors = []
    for kind in chain:
        try:
            _export_pdf_timed(docx_path, tmp, kind)
        except PreviewError as exc:            # 超时：换下一个内核，别整单失败
            errors.append(str(exc))
            _LAST["note"] = exc.msg
            continue
        except E.EngineError as exc:
            errors.append(str(exc))
            code = getattr(exc, "code", "") or ""
            if code in ("ENCRYPTED", "DAMAGED", "LOCKED"):
                raise PreviewError(code, str(exc))   # 文件本身的问题，换内核也没用
            continue
        except Exception as exc:               # noqa: BLE001
            errors.append("导出 PDF 失败：%s" % exc)
            continue
        try:
            os.replace(tmp, out)
        except Exception:
            try:
                if os.path.exists(tmp):
                    os.remove(tmp)
            except Exception:
                pass
            raise PreviewError("FAIL", "预览缓存写入失败。")
        _LAST["note"] = ""
        return out, True

    try:
        if os.path.exists(tmp):
            os.remove(tmp)
    except Exception:
        pass
    raise PreviewError("FAIL", errors[0] if errors else "导出 PDF 失败。")


def _open(pdf_path):
    try:
        import pypdfium2 as pdfium
    except Exception:
        raise PreviewError("NO_ENGINE", "预览组件缺失，建议重装工具。")
    return pdfium.PdfDocument(pdf_path)


def page_count(docx_path):
    if mode()[0] == "paint":
        from wengao.doc import gw_paint as PA
        _guard(docx_path)      # N04：paint 这条路以前整段绕过 preflight
        return _paint_call(PA.page_count, docx_path)
    try:
        pdf, _ = pdf_for(docx_path)
    except PreviewError as exc:
        if exc.code in ("TIMEOUT", "FAIL", "NO_OFFICE"):
            # 导不出 PDF 不等于不能数页：自绘同样能算，别把预览整块弄死
            return _fallback_paint_count(docx_path, exc.msg)
        raise
    doc = _open(pdf)
    try:
        return len(doc)
    finally:
        try:
            doc.close()
        except Exception:
            pass


def _fallback_paint_count(docx_path, why):
    from wengao.doc import gw_paint as PA
    _LAST["mode"] = "paint"
    _LAST["note"] = why
    return _paint_call(PA.page_count, docx_path)


def render_page(docx_path, page, box_w, box_h, dpi_cap=150):
    """把第 page 页（从 1 开始）画成能放进 box 的 PIL 图；返回 (image, 总页数)

    R08：损坏文件在 preflight 就报错；导出超时/失败回退离线自绘并记 note，
    不把界面卡在 COM 里。

    N04：预检**必须在选分支之前**。原先 paint 分支先 return，等于整条预检被绕过，
    坏文件的错码退化成 DAMAGED、文案里还带着本机绝对路径（见 `_guard` 说明）。
    """
    if mode()[0] == "paint":
        from wengao.doc import gw_paint as PA
        _guard(docx_path)      # N04：paint 与 pdf 走同一道闸，错码与文案一致
        _LAST["mode"] = "paint"
        _LAST["note"] = ""
        return _paint_call(PA.render_page, docx_path, page, box_w, box_h,
                           max_px_per_mm=min(4.2, dpi_cap / 25.4))
    _LAST["mode"] = "pdf"
    try:
        pdf, _ = pdf_for(docx_path)
    except PreviewError as exc:
        if exc.code in ("TIMEOUT", "FAIL", "NO_OFFICE"):
            return _fallback_paint(docx_path, page, box_w, box_h, dpi_cap,
                                   exc.msg or "导 PDF 失败，改用离线自绘")
        raise
    from PIL import Image
    doc = _open(pdf)
    try:
        total = len(doc)
        if total < 1:
            raise PreviewError("EMPTY", "这份文档没有页面。")
        page = max(1, min(int(page), total))
        w_pt, h_pt = doc[page - 1].get_size()
        if not w_pt or not h_pt:
            raise PreviewError("EMPTY", "页面尺寸异常，无法预览。")
        zoom = min(box_w / w_pt, box_h / h_pt)
        zoom = max(0.12, min(zoom, dpi_cap / 72.0))
        png = os.path.join(
            cache_dir(),
            _key(docx_path, page * 1000 + int(round(zoom * 100))) + ".png")
        if os.path.exists(png) and os.path.getsize(png) > 512:
            try:
                img = Image.open(png)
                img.load()
                return img, total
            except Exception:
                pass
        bmp = doc[page - 1].render(scale=zoom, rotation=0)
        img = bmp.to_pil().convert("RGB")
        try:
            bmp.close()
        except Exception:
            pass
        try:
            img.save(png)
        except Exception:
            pass
        return img, total
    finally:
        try:
            doc.close()
        except Exception:
            pass
