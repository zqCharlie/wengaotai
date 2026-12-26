# -*- coding: utf-8 -*-
"""2026-12-26 验收：导出默认目录 = 源文件所在目录（用户要求）。

用户原话：「排版后文件存放在在tmp文件夹，导出的时候另外导出一份，默认打开
目录为：源文件夹目录。现在全部存放在源文件夹，容易产生多个垃圾文件」。

前半句（排版落点改 tmp 工作区）在 `test_o10_task.py` 第九段验；
本文件固化后半句——**导出对话框的默认目录必须是源文件所在目录**：

  1. `export_result()` 弹保存框时 `initialdir` == 源文件目录（不是工作区、
     不是自定义输出目录、不是 cwd）；
  2. 导出后：成品另存一份在用户选的路径，**工作区里的排版结果仍在**
     （不是「移动」而是「另存」）；
  3. 任务中心/校验报告走的 `asksave()` 默认目录也是源文件目录；
  4. `_export_dir_for_result(结果路径)` 能反查回源文件目录；
  5. 源文件已删除（目录不在）时才退到自定义目录 / cwd，不抛异常。

跑法：py -3.12 tests\\test_ui_export_dir.py
"""
import os
import shutil
import sys
import tempfile
import tkinter as tk

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "src"))

import main as M       # noqa: E402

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
    print("导出默认目录 = 源文件目录（2026-12-26）")
    print("=" * 78)

    root = tk.Tk()
    root.geometry("1200x800+60+60")
    app = M.App(root)
    pump(root)

    b = tempfile.mkdtemp(prefix="exportdir-")
    srcdir = os.path.join(b, "源文件夹")
    workdir = os.path.join(b, "tmp工作区")
    outdir = os.path.join(b, "自定义输出")
    expdir = os.path.join(b, "导出目的地")
    for d in (srcdir, workdir, outdir, expdir):
        os.makedirs(d, exist_ok=True)
    src = os.path.join(srcdir, "源稿.docx")
    out = os.path.join(workdir, "源稿_排版.docx")
    with open(src, "wb") as f:
        f.write(b"src-bytes")
    with open(out, "wb") as f:
        f.write(b"result-bytes")

    _real_save = M.filedialog.asksaveasfilename
    cap = {}

    def _fake_save(**kw):
        cap.clear()
        cap.update(kw)
        return ""

    try:
        app.files = [{"path": src, "out": out}]
        app.wiz.current = 0
        app.wiz.stale = False
        app.wiz.can_export = lambda: (True, "")
        app.use_custom_dir.set(False)

        print("\n[1] export_result 的 initialdir = 源文件目录")
        M.filedialog.asksaveasfilename = _fake_save
        cap.clear()
        app.export_result()
        _id = cap.get("initialdir") or ""
        rec("export_result 弹了保存框", bool(cap), cap.get("title"))
        rec("initialdir == 源文件所在目录",
            os.path.abspath(_id) == os.path.abspath(srcdir),
            "%r vs %r" % (_id, srcdir))
        rec("initialdir 不是工作区（tmp 排版结果）",
            os.path.abspath(_id) != os.path.abspath(workdir), _id)
        rec("initialfile 仍是结果文件名", cap.get("initialfile") == "源稿_排版.docx",
            cap.get("initialfile"))

        print("\n[2] 导出 = 另存一份（工作区结果保留，源目录不产生垃圾）")
        _dst = os.path.join(expdir, "导出稿.docx")
        _before_src = sorted(os.listdir(srcdir))

        def _fake_save_ok(**kw):
            cap.clear()
            cap.update(kw)
            return _dst

        M.filedialog.asksaveasfilename = _fake_save_ok
        ok = app.export_result()
        rec("export_result 返回 True", ok is True, ok)
        rec("成品另存到了用户选定路径", os.path.isfile(_dst), _dst)
        rec("工作区里的排版结果还在（是另存不是移动）", os.path.isfile(out), out)
        rec("导出后源文件目录没有多出文件", sorted(os.listdir(srcdir)) == _before_src,
            os.listdir(srcdir))
        with open(_dst, "rb") as f:
            rec("导出内容与工作区结果一致", f.read() == b"result-bytes", "")

        print("\n[3] 任务中心/校验报告用的 asksave 默认也是源文件目录")
        app.sel_idx = 0
        M.filedialog.asksaveasfilename = _fake_save
        cap.clear()
        app.asksave(default="报告.md", filetypes=[("Markdown", "*.md")],
                    title="导出报告")
        rec("asksave initialdir == 源文件所在目录",
            os.path.abspath(cap.get("initialdir") or "") == os.path.abspath(srcdir),
            cap.get("initialdir"))
        app.sel_idx = -1
        cap.clear()
        app.asksave(default="报告.md", filetypes=[("Markdown", "*.md")],
                    title="导出报告")
        rec("无选中文件时 asksave 不抛异常（有兜底目录）", bool(cap), cap.get("initialdir"))

        print("\n[4] 从结果路径反查回源文件目录")
        rec("_export_dir_for_result(工作区结果) == 源目录",
            os.path.abspath(app._export_dir_for_result(out)) == os.path.abspath(srcdir),
            app._export_dir_for_result(out))
        rec("_export_dir_for(结果文件条目) == 源目录（反查 path）",
            os.path.abspath(app._export_dir_for({"path": src, "out": out}))
            == os.path.abspath(srcdir),
            app._export_dir_for({"path": src, "out": out}))
        rec("_export_dir_for_result(源文件) == 源目录",
            os.path.abspath(app._export_dir_for_result(src)) == os.path.abspath(srcdir),
            app._export_dir_for_result(src))
        # 自定义输出目录打开时，源文件优先（用户要求：默认打开源文件夹目录）
        app.use_custom_dir.set(True)
        app.out_dir = outdir
        rec("开了自定义输出目录时仍优先源文件目录",
            os.path.abspath(app._export_dir_for({"path": src})) == os.path.abspath(srcdir),
            app._export_dir_for({"path": src}))
        app.use_custom_dir.set(False)

        print("\n[5] 源文件被删后的兜底不抛异常")
        os.remove(src)
        os.rmdir(srcdir)
        _fb = app._export_dir_for({"path": src})
        rec("源文件与目录都没了 → 退回 cwd（不抛、也不返回已不存在的源目录）",
            isinstance(_fb, str) and os.path.abspath(_fb) == os.path.abspath(os.getcwd()),
            _fb)
        os.makedirs(srcdir, exist_ok=True)
        # 路径既不是 work_dir 也不是已知源 → 返回它自己的目录（不能返回 ~）
        _other = os.path.join(b, "别处")
        os.makedirs(_other, exist_ok=True)
        _unknown = os.path.join(_other, "文件_排版.docx")
        with open(_unknown, "wb") as f:
            f.write(b"x")
        rec("未知结果路径反查回它自己的目录（不是 ~）",
            os.path.abspath(app._export_dir_for_result(_unknown)) == os.path.abspath(_other),
            app._export_dir_for_result(_unknown))
        # 落在 work_dir 里的未知文件 → 返回 ~（不能把 tmp 工作区当默认目录）
        _wd = M.P.work_dir()
        _inwork = os.path.join(_wd, "陌生_排版.docx")
        with open(_inwork, "wb") as f:
            f.write(b"x")
        try:
            rec("工作区里反查不到源的结果 → 退回 ~（不给 tmp 目录）",
                os.path.abspath(app._export_dir_for_result(_inwork))
                == os.path.abspath(os.path.expanduser("~")),
                app._export_dir_for_result(_inwork))
        finally:
            try:
                os.remove(_inwork)
            except Exception:
                pass
    finally:
        M.filedialog.asksaveasfilename = _real_save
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
