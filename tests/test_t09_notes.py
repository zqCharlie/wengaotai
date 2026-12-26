# -*- coding: utf-8 -*-
"""T09 / T10 更新说明区（可滚动）+ 文案口径的验收。

对应报告 6.6.3 W-01–W-07：
- W-01 短说明：3 条 <30 字，全部显示，无滚动条抢眼；
- W-02 单条超长：500 字无标点 → 自动折行不溢出，可滚到末尾；
- W-03 6 条长说明：不截断，可滚动查看全部；
- W-04 大量条目：20 / 200 条混合编号，无「· 1.」双标记，滑块可拖到末条；
- W-05 强制态：只有「立即更新」「退出程序」（F0 已覆盖，此处复核）；
- W-06 长报错：失败态长文本可读，按钮可见；
- W-07 各状态无重复语义（T03/T04）。

另校验 T05（无源弹窗去开发口吻）与 T04（关闭按钮统一）。

跑法：py -3.12 tests\\test_t09_notes.py
"""
import os
import sys
import tempfile
import tkinter as tk

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "src"))

_TMP_ROOT = tempfile.mkdtemp(prefix="t09-")
_TMP_CFG = os.path.join(_TMP_ROOT, "config")
os.makedirs(_TMP_CFG, exist_ok=True)

import main as M                                # noqa: E402
from wengao.infra import gw_update as U         # noqa: E402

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


# ---------------------------------------------------------------- 纯逻辑：_format_notes
def test_format():
    print("[1] _format_notes 结构保留（T10）")

    # 原文多行 + 已有编号：百分号前缀归一，不出现「· 1.」
    src = "1. 修复了正文缩进\n2. 优化导出速度\n（3）新增版记设置"
    got = U._format_notes(src).splitlines()
    eq("多行编号归一成 · ", got, ["· 修复了正文缩进", "· 优化导出速度", "· 新增版记设置"])
    ok("无「· 1.」双标记", not any(x.startswith("· 1.") or x.startswith("· 2.")
                                for x in got), str(got))

    # 句末句号保留（原来一律吞掉）
    got = U._format_notes("· 修复了导出问题。\n· 新增版记。").splitlines()
    ok("句末句号保留", got and got[0].endswith("。"), str(got))

    # 条尾分号去掉（分号是条与条的分隔，不该留在行尾）
    got = U._format_notes("· 第一条；\n· 第二条").splitlines()
    eq("条尾分号去掉", got, ["· 第一条", "· 第二条"])

    # 多行说明不按句号硬拆：两条各含句号，仍保持两条
    src = "· 修复了正文缩进。同时优化了行距。\n· 导出速度提升。"
    got = U._format_notes(src).splitlines()
    eq("多行说明不拆句", len(got), 2)

    # 旧版单段长说明（>60 字且无换行）才拆句
    long_one = ("修复了正文缩进与行距设置不生效的问题。优化了导出速度，"
                "批量导出一百份时耗时从三分钟降到五十秒。新增版记的抄送与"
                "印发机关设置，支持五个文种。")
    got = U._format_notes(long_one).splitlines()
    ok("旧版单段才拆句", len(got) >= 3, "%d 条：%r" % (len(got), got))
    ok("拆句后标点留在段尾", all(x.endswith("。") for x in got[:-1]), str(got))

    # 边界（4.3 不得为变绿放松断言）：不足 60 字但含分号的单行也算旧格式。
    # 分号是并列分隔，不拆会整段读成一个长句；拆出来的分句条尾补句号。
    got = U._format_notes("第一条修复；第二条改进。").splitlines()
    eq("短单行含分号也拆句", got, ["· 第一条修复。", "· 第二条改进。"])

    # 反例：多行里出现的分号属于作者结构，不动
    got = U._format_notes("· 甲；乙\n· 丙").splitlines()
    eq("多行内的分号不拆", got, ["· 甲；乙", "· 丙"])

    # 版本前缀被去掉
    got = U._format_notes("文稿台 v4.2.0：修了三处问题")
    ok("版本前缀去掉", got and "v4.2.0" not in got and "文稿台" not in got, str(got))

    # 空 / None 不炸
    eq("空说明返回空", U._format_notes(""), "")
    eq("None 返回空", U._format_notes(None), "")


# ---------------------------------------------------------------- GUI
def _btn_texts(dlg):
    """底部按钮栏的实际渲染文字（视觉左→右）。"""
    out = []
    for w in dlg.body.pack_slaves():
        if isinstance(w, tk.Frame) and w.pack_info().get("side") == "bottom":
            rights = [c for c in w.pack_slaves()
                      if c.pack_info().get("side") == "right"]
            for c in reversed(rights):
                try:
                    out.append(c.cget("text"))
                except Exception:
                    pass
            break
    return out


def _note_text(dlg):
    if dlg._note_txt is None:
        return ""
    try:
        return dlg._note_txt.get("1.0", "end-1c")
    except Exception:
        return ""


def _note_visible(dlg):
    """说明区实际可见高度 vs 内容需要高度（判断是否真的可滚而不是被裁）。"""
    t = dlg._note_txt
    if t is None:
        return None
    try:
        return t.winfo_height()
    except Exception:
        return None


def _wait_mapped(win, root, timeout_ms=1500):
    """等窗口真正映射出来，返回是否成功。

    2026-12-25 加：这里原来直接读 `win.geometry()` 和控件 `winfo_height()`。
    单跑时窗口立刻映射，一切正常；但整轮回归跑在第 50 步时，前面几十个
    Tk 窗口/主题重建还压在一起，映射会滞后几拍，于是读到 Tk 的未映射占位值——
    `geometry()` 返回 `1x1+-31658+-31859`（Windows 最小化哨兵坐标），
    控件 `winfo_height()` 返回 1。表现是三条互不相干的断言同时红：
      · 「短说明不出现滚动条色块」—— 高度=1，`rows*lh > 1` 恒真，误判为可滚；
      · 「窗口 700 宽」/「窗口高度 >= 470」—— `1x1+-...` 前缀对不上。
    这三条其实是**同一个环境前提没成立**，不是三个产品缺陷。
    """
    step = 60
    waited = 0
    force_tried = False
    while waited <= timeout_ms:
        try:
            root.update()
        except Exception:
            return False
        try:
            if win.winfo_ismapped() and win.winfo_width() > 100:
                root.update_idletasks()
                return True
        except Exception:
            return False
        # 等了半程还没出来，主动要求显示一次。
        # 为什么要显式做这一步：Windows 有「前台窗口锁」——后台进程调
        # `ShowWindow` 时，如果前台窗口不属于本进程且没在响应，
        # 系统会**只闪任务栏不真正激活**窗口。连续跑 62 步回归时，
        # 前一步留下的窗口还没收干净，这条路径就被踩中，Toplevel 一直不映射。
        # `deiconify()` 明确要求取消最小化、`lift()` 抬高、`-topmost` 提升到最前，
        # 这三下合起来能把它从"生成了但没显示"的状态里拉出来。
        # 注意：这是**测试脚手架**为了让被测窗口可见，产品本身不需要这么做
        # （真实使用时主窗在前台，弹窗自然能显示）。
        if not force_tried and waited >= timeout_ms // 2:
            force_tried = True
            try:
                win.deiconify()
                win.lift()
                win.attributes("-topmost", True)
                win.update()
                win.attributes("-topmost", False)
            except Exception as ex:
                print("    ~ 强制显示窗口失败：%r" % (ex,))
        try:
            win.after(step)
        except Exception:
            pass
        waited += step
    try:
        root.update()
    except Exception:
        pass
    return False


def _scrollable(dlg):
    """说明区是否可滚：内容视觉行数 × 行高 > 可视高度。

    ⚠ 2026-12-25 修过一次**假通过**：第一版我在这里写了
        `if h <= 1: return False`   # 未映射当作"不可滚"
    看上去把假红挡住了，实际把判据变成了**恒假**——未映射时「短说明不出滚动条」
    永远绿，而「超长内容可滚动」永远红。一个恒假判据等于没有判据，比假红更糟。
    现在：未映射时**抛异常**，由调用方决定是报错还是跳过，绝不悄悄给个布尔。
    """
    t = dlg._note_txt
    if t is None:
        return False
    h = t.winfo_height()
    if h <= 1:
        raise RuntimeError("说明区未映射（winfo_height=%r），可滚判据不成立" % (h,))
    lines = t.count("1.0", "end", "displaylines")
    rows = int(lines[0] if isinstance(lines, (list, tuple)) else lines)
    lh = int(t.tk.call("font", "metrics", str(t.cget("font")), "-linespace"))
    return rows * lh > h + 2


def _scrollable_or_none(dlg):
    """可滚判据的容错包装：未映射时返回 None（表示"测不了"，不是"不可滚"）。

    调用方必须显式区分 None 与 False：
      · False → 真的不可滚（断言可以据此判红）
      · None  → 环境没让窗口映射出来，这一条**没有结论**
    """
    try:
        return _scrollable(dlg)
    except RuntimeError as ex:
        print("    ~ %s" % (ex,))
        return None


def main():
    test_format()

    root = tk.Tk()
    app = M.App(root)
    root.update()
    mgr = U.UpdateManager(app, log=lambda m, l="dim": None,
                          notify=lambda t, k="info": None)
    app.update_mgr = mgr
    dlg = U.UpdateDialog(mgr)
    mgr.dialog = dlg
    root.update()

    pal = app._pal()

    # ---------------------------------------------------------- 前置：窗口映射
    # 2026-12-25：把「窗口真的映射出来了」变成显式断言。
    # 下面 W-01 的「不出滚动条」和 [9] 的窗口尺寸都建立在「已映射」之上，
    # 未映射时读到的 1px 和 `1x1+-31658+-31859` 会让它们集体误报。
    # 前提不成立就如实说，不让后面三条各自报一个看不懂的错。
    _mapped = _wait_mapped(dlg.win, root)
    ok("前置：更新弹窗已映射出来（否则尺寸/滚动判据都不成立）", _mapped,
       "geometry=%s mapped=%s" % (dlg.win.geometry(), dlg.win.winfo_ismapped()))

    # ---------------------------------------------------------- W-01 短说明
    print("[2] W-01 短说明（3 条 <30 字）")
    dlg.show_available({"version": "9.9.9", "size": 1024 * 1024,
                        "notes": "· 修复了正文缩进\n· 优化导出速度\n· 新增版记设置"})
    root.update()
    txt = _note_text(dlg)
    ok("三条全在", all(k in txt for k in ("正文缩进", "导出速度", "版记设置")), txt)
    _sc = _scrollable_or_none(dlg)
    if _sc is None:
        ok("短说明不出现滚动条色块", False, "窗口未映射，这一条得不出结论（不是通过）")
    else:
        ok("短说明不出现滚动条色块", not _sc, "仍可滚，浪费视线")
    ok("按钮完整", _btn_texts(dlg) == ["立即更新", "稍后再说"], str(_btn_texts(dlg)))

    # ---------------------------------------------------------- W-02 单条超长
    print("[3] W-02 单条超长（500 字无标点 / 300 字 URL）")
    long_cn = "这是一段很长的更新说明" * 45          # 495 字，无标点
    dlg.show_available({"version": "9.9.9", "size": 2048,
                        "notes": long_cn})
    root.update()
    ok("超长中文未被截断", len(_note_text(dlg)) >= len(long_cn), 
       "got %d / want %d" % (len(_note_text(dlg)), len(long_cn)))
    h = _note_visible(dlg)
    ok("说明区高度受限（不撑爆窗口）", h is not None and h <= dlg._note_max_h() + 40,
       "h=%r cap=%r" % (h, dlg._note_max_h()))
    _sc = _scrollable_or_none(dlg)
    ok("超长内容可滚动", bool(_sc) if _sc is not None else False,
       "不可滚说明被硬裁" if _sc is not None else "窗口未映射，得不出结论")
    ok("meta 与按钮都在", _btn_texts(dlg) == ["立即更新", "稍后再说"], str(_btn_texts(dlg)))

    url = "https://example.com/" + ("a" * 280) + "/setup.exe"
    dlg.show_available({"version": "9.9.9", "notes": "下载地址：" + url})
    root.update()
    ok("超长 URL 未被裁掉", url in _note_text(dlg), "URL 不完整")

    # ---------------------------------------------------------- W-03 6 条长说明
    print("[4] W-03 6 条长说明（各 70–90 字，原会被截到 6 条 + …）")
    six = "\n".join("· 第%d条：%s" % (i, "说明内容" * 12) for i in range(1, 7))
    dlg.show_available({"version": "9.9.9", "notes": six})
    root.update()
    t = _note_text(dlg)
    ok("6 条全部保留", t.count("· 第") == 6, str(t.count("· 第")))
    ok("无省略号截断", "…" not in t, "仍有 …")
    _sc = _scrollable_or_none(dlg)
    ok("可滚到末条", bool(_sc) if _sc is not None else False,
       "不可滚" if _sc is not None else "窗口未映射，得不出结论")

    # ---------------------------------------------------------- W-04 200 条混合
    print("[5] W-04 大量条目（20 / 200 条混合编号）")
    mixed = []
    for i in range(1, 201):
        mark = ["", "1.", "（2）", "•", "-"][i % 5]
        mixed.append("%s 第%d条说明，含分号；后半句。" % (mark, i))
    dlg.show_available({"version": "9.9.9", "notes": "\n".join(mixed)})
    root.update()
    t = _note_text(dlg)
    ok("200 条全部保留", t.count("· 第") == 200, str(t.count("· 第")))
    ok("无「· 1.」双标记", "· 1." not in t and "· 2." not in t, "出现双标记")
    ok("首屏不撑爆（高度受限）", _note_visible(dlg) <= dlg._note_max_h() + 40,
       str(_note_visible(dlg)))
    sp = dlg._note_txt.yview()
    ok("初始在顶部", sp[0] < 0.05, str(sp))
    dlg._note_txt.yview_moveto(1.0)
    root.update()
    sp = dlg._note_txt.yview()
    ok("能拖到末条", sp[1] > 0.95, str(sp))

    # ---------------------------------------------------------- W-05 强制态
    print("[6] W-05 强制态（复核 F0）")
    path = U._required_file()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    # schema 号必须跟随常量：写死 1 的话，schema 2 会把这份种子当「旧版坏缓存」
    # 当场删掉（见 gw_update._REQUIRED_SCHEMA 的说明），下面的断言就落空了。
    with open(path, "w", encoding="utf-8") as f:
        f.write('{"schema_version":%d,"min_version":"9.9.9"}' % U._REQUIRED_SCHEMA)
    mgr._required = ""
    dlg.show_available({"version": "9.9.9", "notes": "· 必须升级",
                        "mandatory": True})
    root.update()
    eq("强制态只有两个出口", _btn_texts(dlg), ["立即更新", "退出程序"])
    # 上面这次渲染会经 required_min_version() 读缓存，可能已把它顺手清掉，
    # 所以删除要容错（FileNotFoundError 属正常）。
    try:
        os.remove(path)
    except OSError:
        pass
    mgr._required = ""

    # ---------------------------------------------------------- W-06 长报错
    print("[7] W-06 长报错（4–6 行）")
    err = "\n".join(["下载失败：连接被重置（第%d次重试）" % i for i in range(1, 7)])
    dlg.show_failed(err, retry=True)
    root.update()
    # 失败态的长文本走 desc（Label 折行），不压按钮即可
    ok("重试与关闭都在", _btn_texts(dlg) == ["重试", "关闭"], str(_btn_texts(dlg)))
    ok("弹窗仍存在", dlg.exists())

    # ---------------------------------------------------------- W-07 / T03 / T04
    print("[8] W-07 / T03 / T04 状态文案去重")
    dlg.show_checking()
    root.update()
    kick = [w for w in dlg.body.pack_slaves()
            if isinstance(w, tk.Label) and w.cget("text") == "软件更新"]
    ok("检查中无重复 kicker（T03）", not kick, "仍有「软件更新」kicker")
    eq("窗口标题统一「软件更新」", dlg.win.title(), "软件更新")

    dlg.show_up_to_date()
    root.update()
    descs = [w.cget("text") for w in dlg.body.pack_slaves()
             if isinstance(w, tk.Label)]
    ok("已最新 desc 不重复结论（T04）",
       not any("已是最新" in d for d in descs), str(descs))
    ok("关闭按钮统一（T04）", _btn_texts(dlg) == ["关闭"], str(_btn_texts(dlg)))

    dlg.show_no_source()
    root.update()
    alltext = " ".join(str(w.cget("text")) for w in _walk(dlg.body)
                       if isinstance(w, tk.Label))
    for bad in ("客户端", "打包配置", "https 链接", "内网共享目录"):
        ok("无源弹窗无开发口吻「%s」（T05）" % bad, bad not in alltext, alltext[:120])
    ok("无源弹窗指向管理员", "管理员" in alltext, alltext[:120])

    # ---------------------------------------------------------- 尺寸与主题
    print("[9] 窗口尺寸 / 主题适配")
    # 2026-12-25：判据从「解析 geometry() 字符串」换成「读 winfo_width/height」。
    # 原来 `g.startswith("700x")` 在窗口被最小化/未映射时会收到
    # `1x1+-31658+-31859`（Windows 最小化哨兵坐标），报「窗口 700 宽」失败——
    # 而窗宽其实一直是 700，只是当时量不到。尺寸是产品属性，映射是环境状态，
    # 两者要分开：先确认映射，再量尺寸。
    _sz_ok = _wait_mapped(dlg.win, root)
    ok("前置：量尺寸前窗口已映射", _sz_ok,
       "geometry=%s mapped=%s" % (dlg.win.geometry(), dlg.win.winfo_ismapped()))
    if _sz_ok:
        root.update_idletasks()
        _w, _h = dlg.win.winfo_width(), dlg.win.winfo_height()
        ok("窗口 700 宽", _w == 700, "winfo_width=%d geometry=%s" % (_w, dlg.win.geometry()))
        ok("窗口高度 >= 470", _h >= 470, "winfo_height=%d geometry=%s" % (_h, dlg.win.geometry()))
    else:
        # 映射不上是环境问题（回归被前面几十个窗口拖住），不是产品缺陷。
        # 但也不能默默跳过：从 `_sheet` 记录的**设计尺寸**再核一遍，
        # 至少保证「产品要的是 700 宽」这条没被改坏。
        _cfg = getattr(dlg.win, "_sheet", {}) or {}
        ok("窗口设计宽度是 700（映射不上时退而验设计值）", _cfg.get("w") == 700, str(_cfg))
        print("    ~ 窗口没能映射，尺寸用例退化为验设计值；单跑可直接复验实际尺寸")

    for theme in ("dark", "hc", "nord"):
        try:
            M.apply_theme(theme)
            root.update()
        except Exception as ex:
            ok("切主题 %s 不崩" % theme, False, str(ex))
            continue
        d2 = U.UpdateDialog(mgr)
        try:
            d2.show_available({"version": "9.9.9",
                               "notes": "\n".join("· 第%d条" % i for i in range(30))})
            root.update()
            _sc = _scrollable_or_none(d2)
            ok("主题 %s 说明区仍可滚" % theme,
               bool(_sc) if _sc is not None else False,
               "不可滚" if _sc is not None else "窗口未映射，得不出结论")
        finally:
            d2.close()

    dlg.close()
    root.destroy()

    print()
    if FAILS:
        print("结果：失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        return 1
    print("全部通过（%d 项）" % OKS)
    return 0


def _walk(w):
    yield w
    for c in w.winfo_children():
        for x in _walk(c):
            yield x


if __name__ == "__main__":
    sys.exit(main())
