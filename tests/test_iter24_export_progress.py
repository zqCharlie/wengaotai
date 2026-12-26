# -*- coding: utf-8 -*-
"""迭代24（2026-12-26）验收：三处小功能改造。

用户原话：
  1. 「节点4完成，所在目录应该打开的是节点3选择的导出目录；任务中心记录的支持目录
     也应该是导出目录；而不是 tmp 文件夹目录，这个文件夹完成之后会被清理」；
  2. 「多个文件同时排版的时候，节点3只导出保存了第一个，需要优化」；
  3. 「节点2点开始排版，可以弹窗展示进度，优化体验，不要给人一种系统卡住的感觉。
     注意进度条与主题样式保持一致」。

本文件只测这三件事：
  一、导出目录落到作业上（spec.export_dir），完成页/打开输出/任务中心/报告都认它；
  二、多文件导出走选目录 + 逐份另存（含同名 PDF），单文件仍走「另存为」；
  三、进度弹窗存在、随进度刷新、可停止、结束即销毁，颜色全取主题令牌。

跑法：py -3.12 tests\\test_iter24_export_progress.py
"""
import os
import shutil
import sys
import tempfile
import tkinter as tk

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))

import main as M                       # noqa: E402
from wengao.app import gw_job as JOB   # noqa: E402
from wengao.app import gw_task as TASK  # noqa: E402
from wengao.infra import gw_paths as P  # noqa: E402

OK, BAD = [], []


def rec(name, cond, detail=""):
    (OK if cond else BAD).append(name)
    print("  %s %s%s" % ("PASS" if cond else "FAIL", name,
                         ("  " + str(detail)) if detail != "" else ""))


def pump(root, n=3):
    for _ in range(n):
        try:
            root.update_idletasks()
            root.update()
        except Exception:
            return


def main():
    print("=" * 78)
    print("迭代24：导出目录 / 多文件导出 / 进度弹窗")
    print("=" * 78)

    real_jobs = P.jobs_dir
    real_work = P.work_dir
    real_open = getattr(os, "startfile", None)
    real_save = M.filedialog.asksaveasfilename
    real_dir = M.filedialog.askdirectory
    opened = []

    b = tempfile.mkdtemp(prefix="iter24-")
    jroot = os.path.join(b, "jobs")
    work = os.path.join(b, "temp", "排版结果")
    out_dir = os.path.join(b, "自定义输出")
    exp_dir = os.path.join(b, "导出目的地")
    srcdir = os.path.join(b, "源文件夹")
    for d in (jroot, work, out_dir, exp_dir, srcdir):
        os.makedirs(d, exist_ok=True)
    P.jobs_dir = lambda: jroot
    P.work_dir = lambda: work
    os.startfile = lambda p, *a, **k: opened.append(p)

    root = tk.Tk()
    root.geometry("1200x800+60+60")
    app = M.App(root)
    pump(root)

    try:
        # ------------------------------------------------ 造一批「已排版」的稿子
        srcs, outs = [], []
        for i, nm in enumerate(("通知一.docx", "请示二.docx", "报告三.docx")):
            s = os.path.join(srcdir, nm)
            o = os.path.join(work, os.path.splitext(nm)[0] + "_排版.docx")
            with open(s, "wb") as f:
                f.write(("src-%d" % i).encode("utf-8"))
            with open(o, "wb") as f:
                f.write(("out-%d" % i).encode("utf-8"))
            if i == 0:
                with open(os.path.splitext(o)[0] + ".pdf", "wb") as f:
                    f.write(b"%PDF-1.4 fake")
            srcs.append(s)
            outs.append(o)
        app.files[:] = [{"path": srcs[i], "out": outs[i], "status": "已完成",
                         "color": M.OK_GREEN, "err": "", "block": "A", "note": ""} for i in range(3)]
        app.wiz.current = 0
        app.wiz.stale = False
        app.wiz.can_export = lambda: (True, "")
        app.use_custom_dir.set(False)

        job = JOB.Job(JOB.JobSpec(srcs, cfg={}, out_dir="", preset_key="gb9704",
                                  app_version="4.1.11"))
        for it, o in zip(job.items, outs):
            it.dst = o
        job.save()
        app.current_job = job

        # ================================================ 一、导出目录口径
        print("\n[一] 节点3 选的导出目录 → 作业 / 完成页 / 任务中心")
        rec("导出前 export_dir 为空", job.spec.export_dir == "")
        rec("导出前任务中心的 out_dir 还是 tmp 工作区（旧行为基线）",
            TASK.job_stats(job)["out_dir"] == work,
            TASK.job_stats(job)["out_dir"])

        one_dst = os.path.join(exp_dir, "单份导出.docx")
        ok = app.export_result(path=one_dst)
        rec("export_result 返回 True", ok is True, ok)
        rec("export_dir 记成导出目录所在目录",
            os.path.abspath(job.spec.export_dir) == os.path.abspath(exp_dir),
            job.spec.export_dir)
        rec("spec.out_dir 没被改（重跑落点不受影响）", job.spec.out_dir == "")
        rec("作业条目上记了导出路径", app.files[0].get("exported_path") == one_dst,
            app.files[0].get("exported_path"))

        stt = TASK.job_stats(job)
        rec("任务中心 out_dir = 导出目录", os.path.abspath(stt["out_dir"]) == os.path.abspath(exp_dir),
            stt["out_dir"])
        rec("out_exists 为真", stt["out_exists"] is True)
        rec("out_dir 不是 tmp 工作区",
            os.path.abspath(stt["out_dir"]) != os.path.abspath(work), stt["out_dir"])
        rec("output_dirs 给的是导出目录",
            [os.path.abspath(x) for x in TASK.output_dirs([job])] == [os.path.abspath(exp_dir)],
            TASK.output_dirs([job]))
        hist = [x for x in TASK.history(limit=50) if x["id"] == job.id]
        rec("history 行 out_dir = 导出目录",
            bool(hist) and os.path.abspath(hist[0]["out_dir"]) == os.path.abspath(exp_dir),
            hist[0]["out_dir"] if hist else None)
        cfgj = __import__("json").loads(TASK.job_config_text(job))
        rec("配置文本带 export_dir", os.path.abspath(cfgj.get("export_dir") or "")
            == os.path.abspath(exp_dir), cfgj.get("export_dir"))

        rec("完成页所在目录 = 导出目录（不是 tmp）",
            os.path.abspath(app._done_dir_for(app.files[0])) == os.path.abspath(exp_dir),
            app._done_dir_for(app.files[0]))
        opened[:] = []
        app._open_out()
        rec("打开输出目录打开的是导出目录",
            bool(opened) and os.path.abspath(opened[-1]) == os.path.abspath(exp_dir),
            opened)
        app.show_step(3)
        pump(root)
        # 完成页每一行的「所在目录」都指向导出目录：直接调行内回调验证
        opened[:] = []
        app._open_done_dir(app.files[1])
        rec("完成页某一行「所在目录」也打开导出目录",
            bool(opened) and os.path.abspath(opened[-1]) == os.path.abspath(exp_dir),
            opened)

        # 旧记录兼容：没有 export_dir 的作业仍按 out_dir / dst 回退
        legacy = JOB.Job(JOB.JobSpec(srcs[:1], cfg={}, out_dir=out_dir,
                                     preset_key="gb9704"))
        rec("旧作业（无 export_dir）仍取 spec.out_dir",
            os.path.abspath(TASK.job_stats(legacy)["out_dir"]) == os.path.abspath(out_dir),
            TASK.job_stats(legacy)["out_dir"])
        rec("旧作业 output_dirs 仍取 out_dir",
            TASK.output_dirs([legacy]) == [out_dir], TASK.output_dirs([legacy]))

        # ================================================ 二、多文件导出
        print("\n[二] 多文件导出：选目录 + 逐份另存（含同名 PDF）")
        app.files[:] = [{"path": srcs[i], "out": outs[i], "status": "已完成",
                         "color": M.OK_GREEN, "err": "", "block": "A", "note": ""} for i in range(3)]
        app.wiz.current = 0
        app.wiz.step = M.WZ.STEP_PREVIEW
        app.wiz.exported = {}
        app.wiz.can_export = lambda: (True, "")
        job2 = JOB.Job(JOB.JobSpec(srcs, cfg={}, out_dir="", preset_key="gb9704"))
        for it, o in zip(job2.items, outs):
            it.dst = o
        job2.save()
        app.current_job = job2

        multi = os.path.join(b, "批量导出")
        os.makedirs(multi, exist_ok=True)
        capd = {}

        def _fake_dir(**kw):
            capd.clear()
            capd.update(kw)
            return multi

        M.filedialog.askdirectory = _fake_dir
        ok2 = app.export_result()
        rec("多文件 export_result 返回 True", ok2 is True, ok2)
        rec("多文件走的是选目录（不是另存为）",
            bool(capd) and not os.path.exists(os.path.join(exp_dir, "勒索.docx")),
            capd.get("title"))
        names = sorted(os.listdir(multi))
        rec("3 份 docx 都导出了（不是只存第一份）",
            all(os.path.isfile(os.path.join(multi, os.path.basename(o))) for o in outs),
            names)
        rec("同名 PDF 一起带出",
            os.path.isfile(os.path.join(multi, os.path.splitext(os.path.basename(outs[0]))[0] + ".pdf")),
            names)
        def _rd(pth):
            try:
                with open(pth, "rb") as f:
                    return f.read()
            except Exception:
                return None
        rec("三份内容都对",
            all(_rd(os.path.join(multi, os.path.basename(outs[i])))
                == _rd(outs[i]) is not None for i in range(3)))
        rec("工作区里的排版结果还在（是另存不是移动）",
            all(os.path.isfile(o) for o in outs))
        rec("wiz.exported 记了三份",
            len(app.wiz.exported) == 3, sorted(app.wiz.exported.keys()))
        rec("三份都写了 exported_path",
            all(app.files[i].get("exported_path") == os.path.join(multi, os.path.basename(outs[i]))
                for i in range(3)))
        rec("导出后进第 4 步（完成）", app.wiz.step == 3, app.wiz.step)
        rec("批量导出也记了导出目录",
            os.path.abspath(job2.spec.export_dir) == os.path.abspath(multi),
            job2.spec.export_dir)
        rec("任务中心 out_dir = 批量导出目录",
            os.path.abspath(TASK.job_stats(job2)["out_dir"]) == os.path.abspath(multi),
            TASK.job_stats(job2)["out_dir"])

        # 取消选目录 → 不导出、不报错
        M.filedialog.askdirectory = lambda **kw: ""
        app.wiz.step = M.WZ.STEP_PREVIEW
        rec("取消选目录 → 返回 False 且没有半截导出", app.export_result() is False)

        # 单文件仍走另存为
        app.files[:] = [{"path": srcs[0], "out": outs[0], "status": "已完成",
                         "color": M.OK_GREEN, "err": "", "block": "A", "note": ""}]
        app.wiz.current = 0
        app.wiz.can_export = lambda: (True, "")
        single = os.path.join(exp_dir, "单个导出.docx")
        M.filedialog.asksaveasfilename = lambda **kw: single
        rec("单文件导出仍走另存为并成功", app.export_result() is True
            and os.path.isfile(single))
        M.filedialog.asksaveasfilename = real_save
        M.filedialog.askdirectory = real_dir

        # 多文件里有一份结果缺失：其余照常导出
        app.files[:] = [{"path": srcs[0], "out": outs[0], "status": "已完成",
                         "color": M.OK_GREEN, "err": "", "block": "A", "note": ""},
                        {"path": srcs[1], "out": outs[1], "status": "已完成",
                         "color": M.OK_GREEN, "err": "", "block": "A", "note": ""},
                        {"path": srcs[2], "out": os.path.join(work, "没了.docx"),
                         "status": "已完成", "color": M.OK_GREEN, "err": "",
                         "block": "A", "note": ""}]
        app.wiz.step = M.WZ.STEP_PREVIEW
        app.wiz.exported = {}
        app.wiz.can_export = lambda: (True, "")
        multi2 = os.path.join(b, "批量导出2")
        os.makedirs(multi2, exist_ok=True)
        M.filedialog.askdirectory = lambda **kw: multi2
        ok3 = app.export_result()
        got2 = sorted(os.listdir(multi2))
        rec("有 1 份结果缺失时其余 2 份照常导出",
            ok3 is True
            and all(os.path.basename(outs[k]) in got2 for k in (0, 1))
            and "没了.docx" not in got2, got2)
        M.filedialog.askdirectory = real_dir

        # ================================================ 三、进度弹窗
        print("\n[三] 节点2 开始排版的进度弹窗")
        app.files[:] = [{"path": srcs[i], "out": outs[i], "status": "已完成",
                         "color": M.OK_GREEN, "err": "", "block": "A", "note": ""}
                        for i in range(3)]
        app.wiz.current = 0
        app.wiz.step = M.WZ.STEP_PREVIEW
        pal = app._pal()
        app._prog_open([0, 1, 2], 3)
        pump(root)
        g = getattr(app, "_prog", None)
        rec("弹窗已建立", g is not None and g["win"].winfo_exists())
        rec("标题是「正在排版」", g["win"].title() == "正在排版", g["win"].title())
        rec("弹窗底色 = 主题 bg 令牌",
            g["win"].cget("bg") == pal["bg"], g["win"].cget("bg"))
        rec("进度条填充 = 主题 accent 令牌",
            g["bar"].itemcget(g["fill"], "fill") == pal["accent"],
            g["bar"].itemcget(g["fill"], "fill"))
        rec("进度条底色 = 主题 bg 令牌", g["bar"].cget("bg") == pal["bg"])
        rec("初始计数 0 / 3", g["cnt"].cget("text") == "0 / 3", g["cnt"].cget("text"))
        rec("初始百分比 0%", g["pct"].cget("text") == "0%", g["pct"].cget("text"))
        g["win"].update_idletasks()
        w0 = g["bar"].winfo_width()
        app._prog_update(1, 3)
        pump(root)
        rec("计数刷新为 1 / 3", g["cnt"].cget("text") == "1 / 3", g["cnt"].cget("text"))
        rec("百分比刷新为 33%", g["pct"].cget("text") == "33%", g["pct"].cget("text"))
        app._prog_update(name="处理中：通知一.docx")
        rec("当前文件名写进去了", "通知一.docx" in g["name"].cget("text"),
            g["name"].cget("text"))
        app._prog_update(3, 3)
        pump(root)
        rec("满进度显示 100%", g["pct"].cget("text") == "100%", g["pct"].cget("text"))
        try:
            # 进度条走补间动画：等它跑完再量
            import time as _t
            _t0 = _t.time()
            _stable, _prev = 0, -1
            while _t.time() - _t0 < 3.0:
                pump(root)
                _x = int(g["bar"].coords(g["fill"])[2] or 0)
                _stable = _stable + 1 if _x == _prev else 0
                _prev = _x
                if _stable >= 4:
                    break
                _t.sleep(0.02)
            x1 = g["bar"].coords(g["fill"])[2]
            rec("进度条宽度随进度增长（满进度到轨宽）",
                int(x1) >= int(w0 * 0.9), "%s (轨宽 %s)" % (x1, w0))
        except Exception as ex:
            rec("进度条宽度随进度增长", False, str(ex))

        # 停止按钮
        app.running = True
        app.stop_flag = False
        app._prog_stop()
        rec("弹窗「停止」置了停止标记", app.stop_flag is True)
        rec("点停止后按钮禁用并改字",
            g["win"]._prog_btn._gw["enabled"] is False
            and "正在停止" in g["win"]._prog_btn.cget("text"),
            g["win"]._prog_btn.cget("text"))

        # 结束收口：_poll 收到 finish 就关窗
        app.running = True
        app.stop_flag = False
        app.wiz.busy = True
        app.q.put(("finish", 1, 1))
        app._poll()
        pump(root)
        rec("收到 finish 后弹窗已销毁", getattr(app, "_prog", None) is None)
        rec("弹窗窗口对象已不存在", not g["win"].winfo_exists())
        app.running = False
        app.wiz.busy = False

        # 回到第一步也关窗（有残留时）
        app._prog_open([0], 1)
        pump(root)
        g2 = app._prog
        app.restart_all()
        rec("restart_all 关掉残留进度弹窗", getattr(app, "_prog", None) is None
            and not g2["win"].winfo_exists())

        # 主题切换后重开：颜色跟着主题走（不写死）
        try:
            app._prog_open([0], 1)
            pump(root)
            g3 = app._prog
            rec("重开后填充色仍是当前主题 accent",
                g3["bar"].itemcget(g3["fill"], "fill") == app._pal()["accent"],
                g3["bar"].itemcget(g3["fill"], "fill"))
            app._prog_close()
        except Exception as ex:
            rec("重开后填充色仍是当前主题 accent", False, str(ex))

        # ================================================ 四、真跑一遍 start()
        print("\n[四] 点「开始排版」到结束：弹窗随排版出现、结束即收口")
        import time as _time
        app2_files = []
        for i, nm in enumerate(("甲稿.docx", "乙稿.docx")):
            pth = os.path.join(srcdir, nm)
            with open(pth, "wb") as f:
                f.write(("s%d" % i).encode("utf-8"))
            app2_files.append({"path": pth, "block": "A", "note": "",
                               "status": "待排", "color": M.MUTED, "err": "",
                               "out": ""})
        app.files[:] = app2_files
        app.wiz.current = 0
        app.wiz.step = M.WZ.STEP_STYLE
        app.wiz.result = {}
        app.wiz.stale = False
        app.open_after.set(False)
        app.to_pdf.set(False)
        app.use_custom_dir.set(False)

        processed = []

        def _fake_process(src, out_dir, cfg, fonts=None, to_pdf=False, log=None,
                          ov=None, should_stop=None):
            processed.append(os.path.basename(src))
            os.makedirs(out_dir, exist_ok=True)
            d = os.path.join(out_dir, os.path.splitext(os.path.basename(src))[0] + "_排版.docx")
            with open(d, "wb") as f:
                f.write(b"fake-out")
            return d, None

        _real_rk = M.JOB.JobRunner._load_engine
        _real_fonts = M.E.installed_fonts
        M.JOB.JobRunner._load_engine = lambda self: _fake_process
        M.E.installed_fonts = lambda: []
        try:
            app.start()
            rec("start() 之后 running 为真", app.running is True)
            g4 = getattr(app, "_prog", None)
            rec("start() 弹出进度窗", g4 is not None and g4["win"].winfo_exists())
            rec("起初 0 / 2", g4["cnt"].cget("text") == "0 / 2", g4["cnt"].cget("text"))
            t0 = _time.time()
            while _time.time() - t0 < 20.0 and app.running:
                pump(root)
                _time.sleep(0.05)
            pump(root)
            rec("两分钟…不，2 秒级跑完：running 归 False", app.running is False)
            rec("两份都真的排了", sorted(processed) == ["乙稿.docx", "甲稿.docx"],
                processed)
            rec("结束后进度窗已销毁", getattr(app, "_prog", None) is None)
            rec("结束后回到第三步（预览）", app.wiz.step == M.WZ.STEP_PREVIEW, app.wiz.step)
            rec("两份都有结果", all(f.get("out") for f in app.files),
                [f.get("out") for f in app.files])
            rec("排版中主窗 CTA 回到可用（不是卡在「停止」）",
                getattr(app, "_cta_base", None) is not None)
        finally:
            M.JOB.JobRunner._load_engine = _real_rk
            M.E.installed_fonts = _real_fonts
    finally:
        try:
            app._prog_close()
        except Exception:
            pass
        M.filedialog.asksaveasfilename = real_save
        M.filedialog.askdirectory = real_dir
        if real_open is not None:
            os.startfile = real_open
        else:
            try:
                del os.startfile
            except Exception:
                pass
        P.jobs_dir = real_jobs
        P.work_dir = real_work
        try:
            root.destroy()
        except Exception:
            pass
        shutil.rmtree(b, ignore_errors=True)

    print("\n" + "=" * 78)
    if BAD:
        print("失败 %d 项：%s" % (len(BAD), "；".join(BAD)))
        return 1
    print("全部通过（%d 项）" % len(OK))
    return 0


if __name__ == "__main__":
    sys.exit(main())
