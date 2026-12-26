# -*- coding: utf-8 -*-
"""U05 验收：任务中心「作业记录」视图的界面层（Batch10 10G）。

覆盖报告 U05.3 的四块：
  1. 左侧记录卡 3 行（文种徽标 + 批次名 + 成功率 / 文件 N · 耗时 / 输出位置）；
  2. 搜索框：占位、去抖 180ms、Ctrl+F 聚焦全选、Esc 有内容先清空（不关窗）、
     清空 IconButton、左侧按 `search_jobs` 过滤、无命中指定空态、
     右侧把关键词传给 `filter_rows` 并显示「显示 x / y 项」；
  3. 菜单「复制本次命令 / 复制本次配置」：写剪贴板 + toast、无选中时禁用、
     `too_long` 时给提示而不是贴一条跑不起来的命令；
  4. 清理弹窗：三选一、数字校验、实时预览、固定承诺文案、动态危险按钮、
     确认后真删且保留当前选中、删不掉的条目有提示。

跑法：py -3.12 tests\\test_taskui_u05.py
"""
import json
import os
import shutil
import sys
import tempfile
import tkinter as tk

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "src"))

_TMP_ROOT = tempfile.mkdtemp(prefix="taskui-u05-")
os.makedirs(os.path.join(_TMP_ROOT, "config"), exist_ok=True)

import main as M                              # noqa: E402
from wengao.app import gw_job as J            # noqa: E402
from wengao.app import gw_task as TASK        # noqa: E402
from wengao.infra import gw_paths as P        # noqa: E402
from wengao.ui import gw_taskui as TU         # noqa: E402

FAILED = []


def rec(name, ok, detail=""):
    if not ok:
        FAILED.append(name)
    print("  [%s] %s%s" % ("PASS" if ok else "FAIL", name,
                           ("  " + str(detail)) if detail != "" else ""))
    return bool(ok)


def pump(root, n=3):
    for _ in range(n):
        try:
            root.update()
            root.update_idletasks()
        except Exception:
            return


def box(tag):
    d = os.path.join(_TMP_ROOT, tag)
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d, exist_ok=True)
    return d


def mkjob(jroot, b, names, statuses=None, kinds=None, created="2026-12-24T09:00:00",
          out_dir=None, name=""):
    statuses = statuses or [J.DONE] * len(names)
    kinds = kinds or [""] * len(names)
    out_dir = out_dir if out_dir is not None else box("out-" + created[-8:].replace(":", ""))
    os.makedirs(out_dir, exist_ok=True)
    srcs = []
    for n in names:
        p = os.path.join(b, n + ".docx")
        with open(p, "wb") as f:
            f.write(b"src-" + n.encode("utf-8"))
        srcs.append(p)
    job = J.Job(J.JobSpec(srcs, cfg={}, out_dir=out_dir, preset_key="gb9704",
                          rule_hash="abcd1234", name=name))
    job.created = created
    for k, it in enumerate(job.items):
        it.status = statuses[k]
        it.kind = kinds[k]
        it.seconds = 1.0 + k
        if statuses[k] == J.DONE:
            it.dst = os.path.join(out_dir, it.name)
            with open(it.dst, "wb") as f:
                f.write(b"done")
    job.finished = created
    job.save()
    return job


def _all_label_texts(widget):
    out = []
    try:
        kids = widget.winfo_children()
    except Exception:
        return out
    for k in kids:
        try:
            if isinstance(k, tk.Label):
                out.append(str(k.cget("text")))
        except Exception:
            pass
        out.extend(_all_label_texts(k))
    return out


def _find_label(widget, pred):
    try:
        kids = widget.winfo_children()
    except Exception:
        return None
    for k in kids:
        try:
            if isinstance(k, tk.Label) and pred(str(k.cget("text"))):
                return k
        except Exception:
            pass
        got = _find_label(k, pred)
        if got is not None:
            return got
    return None


def main():
    print("=" * 78)
    print("U05 任务中心「作业记录」视图（Batch10 10G）")
    print("=" * 78)

    real_jobs = P.jobs_dir
    jroot = box("jobs")
    P.jobs_dir = lambda: jroot
    b = box("main")

    # 造 4 条历史：一条全完成（通知）、一条 10/12 含跳过（混合）、一条未收尾、
    # 一条旧记录（无 kind 且 environment 缺新字段）
    try:
        j1 = mkjob(jroot, b, ["报告 一", "请示二"], kinds=["通知", "通知"],
                   created="2026-12-25T10:00:00", name="通知批次甲")
        j2 = mkjob(jroot, b, ["文件%02d" % i for i in range(12)],
                   statuses=[J.DONE] * 10 + [J.SKIPPED, J.FAIL],
                   kinds=["通知"] * 10 + ["请示"] * 2,
                   created="2026-12-24T09:00:00", name="混合批次乙")
        j3 = mkjob(jroot, b, ["r%d" % i for i in range(8)],
                   statuses=[J.DONE] * 3 + [J.PENDING] * 5,
                   kinds=["通知"] * 8, created="2026-12-23T08:00:00",
                   name="未收尾批次丙")
        # 旧记录：把 kind 清空、environment 删掉新字段
        j4 = mkjob(jroot, b, ["旧稿"], kinds=["通知"],
                   created="2026-12-22T07:00:00", name="旧记录丁")
        p4 = J.find_manifest(j4.id)
        with open(p4, encoding="utf-8") as f:
            raw4 = json.load(f)
        for it in raw4.get("items", []):
            it.pop("kind", None)
        env4 = raw4.get("environment") or {}
        for k in ("auto_check", "want_sha", "overrides", "kind"):
            env4.pop(k, None)
        raw4["environment"] = env4
        with open(p4, "w", encoding="utf-8") as f:
            json.dump(raw4, f, ensure_ascii=False)

        root = tk.Tk()
        root.geometry("1280x820+40+40")
        app = M.App(root)
        pump(root)

        win = TU.open_window(app)
        pump(root, 4)
        st = getattr(win, "_task", None)
        rec("窗口带 _task 状态", isinstance(st, dict))
        rec("默认加载全部历史（不再截断 60）", len(st["all_jobs"]) >= 4,
            "%d 条" % len(st["all_jobs"]))
        rec("st 里有 keyword / all_jobs 两项",
            "keyword" in st and "all_jobs" in st, sorted(st.keys())[:8])

        # ---------------------------------------------------------- [1] 记录卡
        print("\n[1] 左侧记录卡：3 行信息（文种/成功率/文件数/耗时/输出位置）")
        llist = None
        for w in win.winfo_children():
            pass
        # 通过 st 里的引用来找，避免结构遍历写死路径
        texts = _all_label_texts(win)
        rec("出现文种徽标（通知 / 混合 N 种 / 文种未记录）",
            any(t in ("通知", "混合 2 种", "文种未记录") for t in texts),
            sorted(set(t for t in texts if t in ("通知", "混合 2 种", "文种未记录"))))
        rec("出现「文件 N · 耗时 …」行",
            any(t.startswith("文件 ") and "耗时" in t for t in texts),
            [t for t in texts if t.startswith("文件 ")][:3])
        rec("出现「输出 …」行或「输出目录已不存在」",
            any(t.startswith("输出 ") or t == "输出目录已不存在" for t in texts),
            [t for t in texts if t.startswith("输出")][:3])
        rec("出现成功率（100% / 91% / 进行中 3/8 / —）",
            any(t in ("100%", "91%", "进行中 3/8", "—") for t in texts),
            [t for t in texts if t.endswith("%") or t.startswith("进行中")][:4])

        # 未收尾批次：进行中 3/8 + 已用
        rec("未收尾显示「进行中 3/8」",
            "进行中 3/8" in texts, [t for t in texts if "进行中" in t][:3])
        rec("未收尾耗时带「已用 」前缀",
            any(t.startswith("文件 ") and "已用 " in t for t in texts),
            [t for t in texts if "已用 " in t][:2])
        # 旧记录：文种未记录
        rec("旧记录（无 kind）显示「文种未记录」", "文种未记录" in texts, "")
        # 混合文种
        rec("多文种混批的徽标走紧凑文案「混合 2 种」",
            "混合 2 种" in texts,
            [t for t in texts if t.startswith("混合")][:2])
        # 完整文种构成应在右侧详情（不缩成只剩「混合」）
        _sub = st.get("sub")
        _subt = str(_sub.cget("text")) if _sub is not None else ""
        # 详情是当前选中的那条，选到混合批次再看一次
        _mix_id = j2.id
        for _w in win.winfo_children():
            pass
        # 直接通过界面入口选中混合批次
        _sel = st.get("_select")
        if _sel is None:
            # 走关键词定位到混合批次再选中（界面自己的过滤入口）
            st["kw_var"].set("混合批次乙")
            st["_kw_fire"]()
            pump(root, 2)
            _sel = st.get("sel")
            st["_kw_clear"]()
            pump(root, 2)
        else:
            _sel(j2.id)
            pump(root, 2)
        _sub2 = st.get("sub")
        _subt2 = str(_sub2.cget("text")) if _sub2 is not None else ""
        rec("右侧详情显示完整文种构成（混合（通知 10、请示 2））",
            "混合（通知 10、请示 2）" in _subt2, _subt2.replace("\n", " | ")[:90])

        # ---------------------------------------------------------- [2] 搜索框
        print("\n[2] 搜索框：占位 / 去抖 / Ctrl+F / Esc / 过滤")
        kw_entry = st.get("kw_entry")
        kw_clear = st.get("kw_clear")
        rec("有搜索输入框", kw_entry is not None)
        rec("有清空 IconButton", kw_clear is not None,
            type(kw_clear).__name__ if kw_clear else None)
        rec("占位文案是「搜索文件名或批次」",
            str(st.get("kw_ph").cget("text")) == "搜索文件名或批次",
            str(st.get("kw_ph").cget("text")))
        rec("Ctrl+F 已绑定", bool(win.bind("<Control-f>")))
        rec("Esc 已绑定", bool(win.bind("<Escape>")))

        # 输入关键词 → 去抖 180ms 后才生效（立刻检查还应是旧值）
        kw_entry.focus_set()
        st["kw_var"].set("报告")
        pump(root, 1)
        _immediate = (st.get("keyword") or "")
        rec("输入后立刻不立即搜索（去抖 180ms）", _immediate == "",
            "keyword=%r" % _immediate)
        # 手动推进定时器：直接调 _kw_fire
        st["_kw_fire"]()
        pump(root, 3)
        rec("去抖到点后 keyword 生效", st.get("keyword") == "报告",
            repr(st.get("keyword")))
        _vis = [j["id"] for j in st["jobs"]]
        rec("左侧被过滤（『报告 一』那条命中）", j1.id in _vis and len(_vis) <= 2,
            "%d 条：%s" % (len(_vis), _vis))
        _hits = [j for j in st["jobs"] if j["id"] == j1.id]
        rec("命中记录带 match_count", bool(_hits) and _hits[0].get("match_count") == 1,
            _hits[0].get("match_count") if _hits else None)
        _texts2 = _all_label_texts(win)
        rec("命中记录显示「命中 N 个文件」",
            any("命中 1 个文件" in t for t in _texts2),
            [t for t in _texts2 if "命中" in t][:3])

        # 无命中：空态 + 右侧不残留旧详情
        st["kw_var"].set("绝对不存在的关键词ZZZ")
        st["_kw_fire"]()
        pump(root, 3)
        _texts3 = _all_label_texts(win)
        rec("无命中显示「没有找到匹配的批次或文件。」",
            "没有找到匹配的批次或文件。" in _texts3, "")
        rec("无命中时右侧清空（不再显示旧详情）",
            st.get("job") is None and not (st.get("rows") or []),
            "job=%r rows=%d" % (st.get("job"), len(st.get("rows") or [])))

        # Esc：有内容先清空且不关窗
        st["kw_var"].set("报告")
        st["_kw_fire"]()
        pump(root, 2)
        _esc = st.get("_esc")
        _ret = _esc() if _esc else None
        pump(root, 2)
        rec("Esc 有内容时清空关键词并 return 'break'", _ret == "break", repr(_ret))
        rec("Esc 清空后窗口还在（不关窗）", bool(win.winfo_exists()))
        rec("清空后关键词为空", (st.get("keyword") or "") == "", repr(st.get("keyword")))
        rec("清空后恢复全部记录",
            len(st["jobs"]) == len(st["all_jobs"]), "%d/%d"
            % (len(st["jobs"]), len(st["all_jobs"])))

        # Ctrl+F：聚焦并全选（先填点内容，才能验「全选」不是恒真）
        st["kw_var"].set("请示")
        pump(root, 2)
        st["_kw_focus"]()
        pump(root, 2)
        try:
            _sel = kw_entry.selection_get()
        except Exception as exc:
            _sel = "ERR:%r" % (exc,)
        rec("Ctrl+F 聚焦输入框并全选了现有内容（不只是聚焦）",
            _sel == "请示", repr(_sel)[:40])
        st["_kw_clear"]()
        pump(root, 2)

        # 搜索 + 状态筛选取交集 → 右侧显示「显示 x / y 项」
        # 选到混合批次（12 个文件，名字是「文件00..11」），关键词「文件1」只命中 2 个
        st["kw_var"].set("混合批次乙")
        st["_kw_fire"]()
        pump(root, 2)
        rec("搜索批次名能定位到混合批次", st.get("sel") == j2.id,
            "sel=%r want=%r" % (st.get("sel"), j2.id))
        st["kw_var"].set("文件0")
        st["_kw_fire"]()
        pump(root, 2)
        _job_sel = st.get("job")
        rec("右栏关键词与状态取交集时选中了混合批次",
            _job_sel is not None and _job_sel.id == j2.id,
            getattr(_job_sel, "id", None))
        _vis_rows = st.get("visible") or []
        _all_rows = st.get("rows") or []
        rec("右侧明细按关键词过滤（12 份里只剩 10 份带『文件0』）",
            len(_all_rows) == 12 and len(_vis_rows) == 10,
            "%d/%d" % (len(_vis_rows), len(_all_rows)))
        _cnt = st.get("count")
        _cnt_t = str(_cnt.cget("text")) if _cnt is not None else ""
        rec("详情抬头显示「显示 10 / 12 项」", _cnt_t == "显示 10 / 12 项", _cnt_t)
        # 命中批次名但不命中批次里任何文件 → 右栏指定空态（左栏仍列着这一批）
        st["kw_var"].set("混合批次乙")
        st["_kw_fire"]()
        pump(root, 2)
        _texts_none = _all_label_texts(win)
        rec("批次名命中、文件都不命中时，右栏显示「当前批次没有匹配的文件。」",
            "当前批次没有匹配的文件。" in _texts_none,
            [t for t in _texts_none if "没有匹配" in t or "没有找到" in t])
        rec("此时左栏仍列着这个批次（按批次名命中）",
            [j["id"] for j in st["jobs"]] == [j2.id],
            [j["id"] for j in st["jobs"]])
        # 关键词谁都不命中 → 左栏指定空态 + 右栏清空
        st["kw_var"].set("完全不存在XYZ")
        st["_kw_fire"]()
        pump(root, 2)
        rec("谁都不命中时右栏清空（不残留）",
            st.get("job") is None and not (st.get("rows") or []),
            "job=%r rows=%d" % (st.get("job"), len(st.get("rows") or [])))
        # 清空恢复
        st["_kw_clear"]()
        pump(root, 2)
        rec("清空按钮恢复全部记录与全部明细",
            len(st["jobs"]) == len(st["all_jobs"])
            and (st.get("keyword") or "") == ""
            and len(st.get("visible") or []) == len(st.get("rows") or []),
            "jobs=%d all=%d visible=%d rows=%d"
            % (len(st["jobs"]), len(st["all_jobs"]),
               len(st.get("visible") or []), len(st.get("rows") or [])))
        rec("清空后「显示 x / y 项」消失", not str(
            st.get("count").cget("text") if st.get("count") is not None else ""),
            repr(st.get("count").cget("text") if st.get("count") is not None else ""))

        # ---------------------------------------------------------- [3] 菜单
        print("\n[3] 菜单：复制本次命令 / 复制本次配置")
        menu = st.get("menu")
        labels = []
        if menu is not None:
            for i in range(menu.index("end") + 1):
                if menu.type(i) == "command":
                    labels.append(menu.entrycget(i, "label"))
                else:
                    labels.append("-")
        rec("菜单含「复制本次命令」「复制本次配置」",
            "复制本次命令" in labels and "复制本次配置" in labels, labels)
        rec("两项目都在分隔线之前",
            labels.index("复制本次配置") < labels.index("-"), labels)
        _i_cmd = labels.index("复制本次命令")
        _i_cfg = labels.index("复制本次配置")
        rec("有选中时「复制本次命令」可点",
            menu.entrycget(_i_cmd, "state") == "normal",
            menu.entrycget(_i_cmd, "state"))
        rec("有选中时「复制本次配置」可点",
            menu.entrycget(_i_cfg, "state") == "normal",
            menu.entrycget(_i_cfg, "state"))

        # 真点一次复制配置：剪贴板里应是一份可解析 JSON
        _msgs = []
        _real_notify = app._notify

        def _cap(msg, kind="info", detail=""):
            _msgs.append((msg, kind))
        app._notify = _cap
        try:
            menu.invoke(_i_cfg)
            pump(root, 2)
            try:
                clip = root.clipboard_get()
            except Exception as exc:
                clip = "ERR:%r" % (exc,)
            rec("复制本次配置写进了剪贴板且能 json.loads",
                isinstance(clip, str) and clip.startswith("{")
                and json.loads(clip).get("schema") == "gw_job_config_v1",
                clip[:60])
            rec("复制本次配置有 toast「已复制本次配置」",
                any(m == "已复制本次配置" for m, _k in _msgs), _msgs[-2:])
            _msgs.clear()
            menu.invoke(_i_cmd)
            pump(root, 2)
            try:
                clip2 = root.clipboard_get()
            except Exception:
                clip2 = ""
            rec("复制本次命令写进了剪贴板（含 --cli / --resume）",
                "--cli" in clip2 and "--resume" in clip2, clip2[:80])
            rec("复制本次命令有 toast「已复制本次命令」",
                any(m == "已复制本次命令" for m, _k in _msgs), _msgs[-2:])
        finally:
            app._notify = _real_notify

        # 剪贴板不可用：toast 要说「复制失败：剪贴板不可用」且不崩
        _msgs.clear()
        _real_clip_clear = root.clipboard_clear

        def _boom():
            raise RuntimeError("clipboard unavailable")
        root.clipboard_clear = _boom
        app._notify = _cap
        try:
            for _lb in ("复制本次命令", "复制本次配置"):
                for i in range(menu.index("end") + 1):
                    if menu.type(i) == "command" and menu.entrycget(i, "label") == _lb:
                        menu.invoke(i)
                        break
                pump(root, 2)
            rec("剪贴板不可用时两条复制都给「复制失败：剪贴板不可用」",
                _msgs.count(("复制失败：剪贴板不可用", "err")) == 2, _msgs)
        finally:
            root.clipboard_clear = _real_clip_clear
            app._notify = _real_notify

        # 无选中时两项禁用：用「搜索无命中」把右栏清空（这就是界面里真正
        # 会出现的无选中状态），再看菜单项是否跟着禁用。
        st["kw_var"].set("绝对不存在的关键词ZZZ")
        st["_kw_fire"]()
        pump(root, 3)
        _i_cmd2 = None
        _i_cfg2 = None
        for i in range(menu.index("end") + 1):
            if menu.type(i) != "command":
                continue
            _lb = menu.entrycget(i, "label")
            if _lb == "复制本次命令":
                _i_cmd2 = i
            elif _lb == "复制本次配置":
                _i_cfg2 = i
        rec("无选中（搜索无命中）时「复制本次命令」禁用",
            _i_cmd2 is not None and menu.entrycget(_i_cmd2, "state") == "disabled",
            menu.entrycget(_i_cmd2, "state") if _i_cmd2 is not None else None)
        rec("无选中时「复制本次配置」禁用",
            _i_cfg2 is not None and menu.entrycget(_i_cfg2, "state") == "disabled",
            menu.entrycget(_i_cfg2, "state") if _i_cfg2 is not None else None)
        st["_kw_clear"]()
        pump(root, 2)

        # ---------------------------------------------------------- [4] 清理
        print("\n[4] 清理弹窗：三选一 / 校验 / 预览 / 承诺 / 动态按钮")
        # 先回到有选中的状态
        st["_kw_clear"]()
        pump(root, 2)
        # 直接调清理入口（菜单里有 _clean 闭包，取不到就找菜单项）
        _i_clean = labels.index("清理历史")
        _before = len(st["all_jobs"])
        menu.invoke(_i_clean)
        pump(root, 3)
        cdlg = st.get("clean_dlg")
        rec("清理弹窗打开了", cdlg is not None and st.get("clean_dlg") is not None,
            type(cdlg).__name__ if cdlg else None)
        if cdlg is not None:
            dlg = cdlg["win"]
            rec("弹窗是独立可交互窗（不是 _confirm 一句话）",
                dlg.winfo_exists() and dlg.title() == "清理历史",
                dlg.title())
            _dlg_texts = _all_label_texts(dlg)
            rec("弹窗显示固定承诺文案",
                any("只删作业记录与日志" in t and "不删任何已排版的成品" in t
                    and "源文件或已导出的报告" in t for t in _dlg_texts),
                [t[:30] for t in _dlg_texts if "只删" in t])
            rec("承诺文案含「当前选中的记录自动保留」",
                any("当前选中的记录自动保留" in t for t in _dlg_texts), "")
            rec("默认选项来自设置 task_history（mode）",
                cdlg["mode"] in ("count", "days", "all"), cdlg["mode"])
            ok_btn = getattr(dlg, "_ok_btn", None)
            rec("有动态危险主按钮", ok_btn is not None)
            _txt0 = str(ok_btn.cget("text")) if ok_btn is not None else ""
            rec("按钮文案随预览数量变化（含「条记录」）",
                "条记录" in _txt0, _txt0)

            # 切到「保留最近 1 条」→ 预览应显示要删的数字
            _rows = cdlg["rows"]
            _pick = None
            for rw in _rows:
                if rw["mode"] == "count":
                    _pick = rw
            # 用弹窗内真实的点击路径：直接触发 row 的 <Button-1> 绑定不易量，
            # 改为改输入框值 + 走到 _tick（与界面改数字同一入口）
            if _pick is not None and _pick["ent"] is not None:
                _pick["ent"].event_generate("<FocusIn>")
                pump(root, 1)
            cdlg["schedule"]()
            pump(root, 3)
            # 推进 150ms 去抖
            import time
            time.sleep(0.25)
            pump(root, 3)
            _prev = str(cdlg["prev"].cget("text"))
            rec("预览显示「将删除 N 条记录…」或「没有需要清理的记录」",
                _prev.startswith("将删除") or _prev == "没有需要清理的记录",
                _prev)

            # 非法输入：把 count 填 0 → 行内红字 + 按钮禁用
            _v = None
            for ch in dlg.winfo_children():
                pass
            # 找 count 的 Entry
            _ents = []

            def _find_entries(w):
                try:
                    for c in w.winfo_children():
                        if isinstance(c, tk.Entry):
                            _ents.append(c)
                        _find_entries(c)
                except Exception:
                    pass
            _find_entries(dlg)
            rec("清理弹窗有可编辑数字输入框（≥2 个）", len(_ents) >= 2, len(_ents))
            if _ents:
                try:
                    _ents[0].delete(0, "end")
                    _ents[0].insert(0, "0")
                except Exception:
                    pass
                cdlg["schedule"]()
                time.sleep(0.25)
                pump(root, 3)
                _err = str(cdlg["err"].cget("text"))
                rec("非法输入（0）行内红字提示",
                    bool(_err) and ("不合法" in _err or "不能小于" in _err), _err)
                rec("非法输入时确认按钮禁用",
                    ok_btn is not None
                    and not (getattr(ok_btn, "_gw", {}) or {}).get("enabled", True),
                    (getattr(ok_btn, "_gw", {}) or {}).get("enabled"))

            # 取消：不删任何东西
            _cancel = getattr(dlg, "_cancel_btn", None)
            if _cancel is not None:
                try:
                    _cancel._gw["cmd"]() if hasattr(_cancel, "_gw") else None
                except Exception:
                    pass
            try:
                dlg.destroy()
            except Exception:
                pass
            pump(root, 2)
            rec("取消后一条记录都没删", len(TASK.history()) == _before,
                "%d/%d" % (len(TASK.history()), _before))

        # 真删一次（保留最近 1 条 + 当前选中）：验证选中保留。
        # ⚠ 选中项必须挑**最老**的那条：若选最新的，keep_count=1 本来就会留下它，
        #   「keep_ids 生效」这条断言就恒真了（缺陷注入：传 keep_ids=[] 时测试仍全绿）。
        _oldest = sorted(st["all_jobs"], key=lambda j: j.get("created") or "")[0]
        _keep_id = _oldest["id"]
        # 用界面自己的入口选中它（搜索批次名 → 命中 → 自动选中）
        st["kw_var"].set(_oldest.get("name") or "")
        st["_kw_fire"]()
        pump(root, 2)
        st["_kw_clear"]()
        pump(root, 2)
        rec("已选中「最老」那条（keep_ids 才不是恒真）", st.get("sel") == _keep_id,
            "sel=%r oldest=%r" % (st.get("sel"), _keep_id))
        rec("清理测试前有选中项（keep_ids 要保留它）", bool(_keep_id),
            repr(_keep_id))
        _before_n = len(st["all_jobs"])
        menu.invoke(_i_clean)
        pump(root, 3)
        cdlg2 = st.get("clean_dlg")
        if cdlg2 is not None:
            dlg2 = cdlg2["win"]
            _ents2 = []

            def _find_entries2(w):
                try:
                    for c in w.winfo_children():
                        if isinstance(c, tk.Entry):
                            _ents2.append(c)
                        _find_entries2(c)
                except Exception:
                    pass
            _find_entries2(dlg2)
            if _ents2:
                try:
                    _ents2[0].delete(0, "end")
                    _ents2[0].insert(0, "1")
                except Exception:
                    pass
            cdlg2["schedule"]()
            import time
            time.sleep(0.25)
            pump(root, 3)
            _ok2 = getattr(dlg2, "_ok_btn", None)
            _en = bool((getattr(_ok2, "_gw", {}) or {}).get("enabled")) \
                if _ok2 is not None else False
            # 让当前选项确实是「保留最近 N 条」：点一下 row（走真实 _pick 闭包）
            rec("保留 1 条 + 选中项：确认按钮可点（说明有可删项）", _en,
                "enabled=%s prev=%r" % (_en, str(cdlg2["prev"].cget("text"))))
            if _ok2 is not None and _en:
                _ok2._gw["cmd"]()
                pump(root, 3)
                _after_n = len(TASK.history())
                rec("确认后确实删掉了记录", _after_n < _before_n,
                    "%d → %d" % (_before_n, _after_n))
                rec("当前选中的记录被保留（keep_ids）",
                    _keep_id in [j["id"] for j in TASK.history()],
                    "keep=%r 剩=%s" % (_keep_id,
                                       [j["id"] for j in TASK.history()]))
                rec("清理后列表已刷新",
                    len(st["all_jobs"]) == _after_n,
                    "%d/%d" % (len(st["all_jobs"]), _after_n))
        rec("成品文件在清理后仍然存在",
            all(os.path.isfile(it.dst) for it in j1.items if it.dst),
            "检查 j1 的 %d 个成品" % len([it for it in j1.items if it.dst]))

        try:
            win.destroy()
        except Exception:
            pass
        try:
            root.destroy()
        except Exception:
            pass
    finally:
        P.jobs_dir = real_jobs

    print("\n" + "=" * 78)
    if FAILED:
        print("结果：失败 %d 项：%s" % (len(FAILED), "；".join(FAILED)))
        return 1
    print("全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
