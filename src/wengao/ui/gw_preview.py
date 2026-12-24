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


def _office_pids():
    """当前在跑的 Office 进程 pid 集合；拿不到就回空集（清理时自然什么都不杀）。"""
    if os.name != "nt":
        return set()
    try:
        out = subprocess.run(
            ["tasklist", "/fo", "csv", "/nh"], capture_output=True, text=True,
            timeout=8, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return set()
    pids = set()
    for line in out.splitlines():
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
        try:
            E.export_pdf(docx_path, pdf_path, engine)
        except BaseException as exc:      # noqa: BLE001  线程里必须兜住，否则静默消失
            box["exc"] = exc
        finally:
            box["done"] = True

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


def _fallback_paint(docx_path, page, box_w, box_h, dpi_cap, why):
    """回退到离线自绘，并把原因记下来（界面能看到「为什么不是 Word 效果」）"""
    from wengao.doc import gw_paint as PA
    _LAST["mode"] = "paint"
    _LAST["note"] = why
    try:
        return PA.render_page(docx_path, page, box_w, box_h,
                              max_px_per_mm=min(4.2, dpi_cap / 25.4))
    except PA.PaintError as exc:
        raise PreviewError(exc.code, exc.msg)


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
    why_code, why = preflight(docx_path)
    if why_code:
        raise PreviewError(why_code, why)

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
        try:
            return PA.page_count(docx_path)
        except PA.PaintError as exc:
            raise PreviewError(exc.code, exc.msg)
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
    try:
        return PA.page_count(docx_path)
    except PA.PaintError as exc:
        raise PreviewError(exc.code, exc.msg)


def render_page(docx_path, page, box_w, box_h, dpi_cap=150):
    """把第 page 页（从 1 开始）画成能放进 box 的 PIL 图；返回 (image, 总页数)

    R08：损坏文件在 preflight 就报错；导出超时/失败回退离线自绘并记 note，
    不把界面卡在 COM 里。
    """
    if mode()[0] == "paint":
        from wengao.doc import gw_paint as PA
        _LAST["mode"] = "paint"
        _LAST["note"] = ""
        try:
            return PA.render_page(docx_path, page, box_w, box_h,
                                  max_px_per_mm=min(4.2, dpi_cap / 25.4))
        except PA.PaintError as exc:
            raise PreviewError(exc.code, exc.msg)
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
