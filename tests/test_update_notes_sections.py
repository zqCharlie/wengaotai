# -*- coding: utf-8 -*-
"""U06 验收（Batch10 10G）：更新说明分组 notes_sections 的客户端渲染 + 清单校验。

对应报告 U06.2：
- 纯逻辑 `normalize_note_sections`：固定顺序 修复→新增→安全、剥前缀、去分号、
  丢空/非法、超长截 500、每组封顶 50；
- `app_updater._validate_manifest` 的 notes_sections 校验（类型/组数/长度）；
- Xvfb/Tk 下 `_note_area` 分组渲染：标题带条数、空组不显示、三组全空回退 notes、
  有分组时不再重复渲染 notes、可滚/高度封顶。

跑法：py -3.12 tests\\test_update_notes_sections.py
"""
import os
import sys
import tempfile
import tkinter as tk

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "src"))

_TMP_ROOT = tempfile.mkdtemp(prefix="u06-")
_TMP_CFG = os.path.join(_TMP_ROOT, "config")
os.makedirs(_TMP_CFG, exist_ok=True)

import main as M                                 # noqa: E402
from wengao.infra import gw_update as U          # noqa: E402
from wengao.infra import app_updater as AU       # noqa: E402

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


def raises(fn, needle):
    try:
        fn()
    except Exception as ex:
        return needle in str(ex)
    return False


# ---------------------------------------------------------------- 纯逻辑
def test_normalize():
    print("[1] normalize_note_sections 结构")
    got = U.normalize_note_sections({"fix": ["修一", "修二"], "new": ["新一"],
                                     "security": ["安一"]})
    eq("固定顺序 修复→新增→安全", [g[0] for g in got], ["fix", "new", "security"])
    eq("中文名", [g[1] for g in got], ["修复", "新增", "安全"])
    eq("条目", [g[2] for g in got], [["修一", "修二"], ["新一"], ["安一"]])

    # 空组不返回
    got = U.normalize_note_sections({"fix": ["修一"], "new": [], "security": ["安一"]})
    eq("空组不返回", [g[0] for g in got], ["fix", "security"])
    # 三组全空 → []
    eq("三组全空 → []", U.normalize_note_sections({"fix": [], "new": [],
                                                   "security": []}), [])
    eq("None → []", U.normalize_note_sections(None), [])
    eq("非 dict → []", U.normalize_note_sections(["x"]), [])
    eq("字符串 → []", U.normalize_note_sections("fix: a"), [])

    # 剥前缀 / 去分号 / 空条目丢弃
    got = U.normalize_note_sections({"fix": ["· 修一；", "1. 修二;", "（3）修三",
                                             "", "   ", 123, None]})
    eq("剥前缀+去分号+丢非法", got[0][2], ["修一", "修二", "修三"])

    # 超长截 500
    got = U.normalize_note_sections({"fix": ["x" * 600]})
    eq("超长截到 500", len(got[0][2][0]), 500)

    # 每组封顶 50
    got = U.normalize_note_sections({"fix": ["第%d条" % i for i in range(60)]})
    eq("每组最多 50 项", len(got[0][2]), 50)

    # 未知键忽略
    got = U.normalize_note_sections({"fix": ["甲"], "bogus": ["乙"]})
    eq("未知键忽略", [g[0] for g in got], ["fix"])


def test_validate_manifest():
    print("[2] _validate_manifest 的 notes_sections 校验")
    base = {"version": "1.0.0", "url": "https://x/y.zip",
            "sha256": "a" * 64}

    def bad(extra, name):
        m = dict(base)
        m.update(extra)
        ok(name, raises(lambda: AU.AutoUpdater._validate_manifest(m),
                        "notes_sections 不合法"), "未抛错")

    def good(extra, name):
        m = dict(base)
        m.update(extra)
        try:
            AU.AutoUpdater._validate_manifest(m)
            ok(name, True)
        except Exception as ex:
            ok(name, False, repr(ex))

    good({}, "无 notes_sections 通过（旧清单）")
    good({"notes_sections": None}, "Notes_sections=None 通过")
    good({"notes_sections": {"fix": ["甲"], "new": ["乙"],
                             "security": ["丙"]}}, "三组合法通过")
    good({"notes_sections": {"fix": ["甲"], "bogus": ["x"]}},
         "未知键忽略通过")

    bad({"notes_sections": "字符串"}, "非 dict 被拒")
    bad({"notes_sections": {"fix": "不是数组"}}, "组值非数组被拒")
    bad({"notes_sections": {"fix": [123]}}, "数组内非字符串被拒")
    bad({"notes_sections": {"fix": [""]}}, "空串条目被拒")
    bad({"notes_sections": {"fix": ["   "]}}, "空白条目被拒")
    bad({"notes_sections": {"fix": ["x" * 501]}}, "单条 >500 字被拒")
    bad({"notes_sections": {"fix": ["甲"] * 51}}, "单组 >50 条被拒")

    good({"notes_sections": {"fix": ["x" * 500]}}, "单条正好 500 字通过")
    good({"notes_sections": {"fix": ["甲"] * 50}}, "单组正好 50 条通过")


# ---------------------------------------------------------------- GUI 渲染
def _note_text(dlg):
    if dlg._note_txt is None:
        return ""
    try:
        return dlg._note_txt.get("1.0", "end-1c")
    except Exception:
        return ""


def _note_tags(dlg):
    """返回说明区里实际用到的 tag 集合。"""
    if dlg._note_txt is None:
        return set()
    try:
        return set(dlg._note_txt.tag_names())
    except Exception:
        return set()


def _note_height(dlg):
    view = getattr(dlg, "_note_box", None)
    try:
        return view.winfo_height() if view is not None else 0
    except Exception:
        return 0


def test_gui():
    print("[3] 说明区分组渲染")
    root = tk.Tk()
    app = M.App(root)
    root.update()
    mgr = U.UpdateManager(app, log=lambda m, l="dim": None,
                          notify=lambda t, k="info": None)
    app.update_mgr = mgr
    dlg = U.UpdateDialog(mgr)
    mgr.dialog = dlg
    root.update()

    # 三组都非空
    dlg.show_available({"version": "9.9.9", "size": 1024 * 1024,
                        "notes": "· 旧版扁平说明",
                        "notes_sections": {
                            "fix": ["修一", "修二"],
                            "new": ["新一"],
                            "security": ["安一"]}})
    root.update()
    txt = _note_text(dlg)
    ok("三组标题都在", all(k in txt for k in ("修复（2）", "新增（1）", "安全（1）")), txt)
    ok("条目都在", all(k in txt for k in ("修一", "修二", "新一", "安一")), txt)
    ok("有分组时不再渲染 notes", "旧版扁平说明" not in txt, txt[:200])
    ok("组顺序 修复→新增→安全",
       txt.find("修复") < txt.find("新增") < txt.find("安全"), txt)
    ok("条目带 · 前缀", "· 修一" in txt and "· 新一" in txt and "· 安一" in txt, txt)
    ok("ns_title/ns_num/ns_item 三个 tag 已配置",
       {"ns_title", "ns_num", "ns_item"} <= _note_tags(dlg),
       str(_note_tags(dlg)))
    # 修复为第一组，标题用语义色（与正文不同即可判「有颜色区分」）
    _fg_shadow = dlg._note_palette()
    ok("三组颜色都非空", all(_fg_shadow.get(k) for k in ("fix", "new", "security")),
       str(_fg_shadow))

    # 只用一组（空组不显示）
    dlg.show_available({"version": "9.9.9", "size": 1024 * 1024,
                        "notes": "x",
                        "notes_sections": {"fix": ["只有修复"], "new": [],
                                           "security": []}})
    root.update()
    txt = _note_text(dlg)
    ok("只有修复组时无新增/安全标题",
       "修复（1）" in txt and "新增" not in txt and "安全" not in txt, txt)

    # 三组全空 → 回退 notes
    dlg.show_available({"version": "9.9.9", "size": 1024 * 1024,
                        "notes": "· 旧版扁平说明",
                        "notes_sections": {"fix": [], "new": [], "security": []}})
    root.update()
    txt = _note_text(dlg)
    ok("三组全空回退 notes", "旧版扁平说明" in txt, txt)
    ok("回退时没有分组标题", "修复（" not in txt, txt)

    # 旧清单无 notes_sections
    dlg.show_available({"version": "9.9.9", "size": 1024 * 1024,
                        "notes": "· 老清单说明"})
    root.update()
    ok("旧清单无 notes_sections 正常渲染", "老清单说明" in _note_text(dlg),
       _note_text(dlg))

    # 30 条长分组说明：高度封顶、可滚
    big = {"fix": ["修复说明%s" % ("内容" * 30)] * 10,
           "new": ["新增说明%s" % ("内容" * 30)] * 10,
           "security": ["安全说明%s" % ("内容" * 30)] * 10}
    dlg.show_available({"version": "9.9.9", "size": 1024 * 1024,
                        "notes": "x", "notes_sections": big})
    root.update()
    h = _note_height(dlg)
    ok("30 条长说明高度封顶", 0 < h <= dlg._note_max_h() + 40,
       "h=%r cap=%r" % (h, dlg._note_max_h()))

    # 短说明 2 条：自适应无滚动
    dlg.show_available({"version": "9.9.9", "size": 1024 * 1024,
                        "notes": "x",
                        "notes_sections": {"fix": ["短一", "短二"]}})
    root.update()
    h2 = _note_height(dlg)
    ok("2 条短说明高度自适应且不超上限", 0 < h2 <= dlg._note_max_h() + 40,
       "h=%r" % (h2,))
    ok("短说明高度比 30 条小", h2 < h, "h2=%r h=%r" % (h2, h))

    # 11 套主题下分组标题色对 surface2 对比度 ≥ 4.5
    from wengao.infra import gw_tokens as T
    worst = []
    for k in T.THEMES:
        if k in ("auto", "auto_dark"):
            continue
        M.apply_theme(k)
        root.update()
        d = U.UpdateDialog(mgr)
        try:
            d.show_available({"version": "9.9.9", "size": 1,
                              "notes": "x",
                              "notes_sections": {"fix": ["甲"],
                                                 "new": ["乙"],
                                                 "security": ["丙"]}})
            root.update()
            pal = d._pal()
            cols = d._note_palette()
            base = pal.get("surface2") or pal.get("paper")
            for key in ("fix", "new", "security"):
                try:
                    r = T.contrast_ratio(cols[key], base)
                except Exception:
                    r = 0
                if r < 4.5:
                    worst.append((k, key, r))
        finally:
            d.close()
    ok("11 主题分组标题对比度 ≥ 4.5", not worst, str(worst[:6]))

    dlg.close()
    root.destroy()


def main():
    test_normalize()
    test_validate_manifest()
    test_gui()
    print()
    if FAILS:
        print("结果：失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        return 1
    print("全部通过（%d 项）" % OKS)
    return 0


if __name__ == "__main__":
    sys.exit(main())
