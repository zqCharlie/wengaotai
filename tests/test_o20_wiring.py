# -*- coding: utf-8 -*-
"""O20 接入层：main.py 真的走了 gw_settings 服务，且行为对得上。

`test_o20_settings.py` 验的是**服务本身**（72 项）。但服务写得再好，只要 `main.py`
还在自己 `open()` 写文件，一切等于没做。这个文件专门验「接线」：

- [一] 静态闸门：main.py 里不再有 `open(_settings_file()...)` 直接读写；
- [二] `_peek_settings()` 只瞄一眼：损坏文件**一个字节都不动**（不改名、不清空）；
- [三] `_load_settings()` 才是恢复点：损坏文件被留存为 `.corrupt-*`，原路径让位，
      并给出用户能看懂的一句话（不是英文异常）；
- [四] 高版本文件：`_settings_writable` 被关掉，`save_settings()` **不写盘**、
      磁盘字节完全不变，且只提示一次；
- [五] 写入失败：`save_settings()` 必须提示（旧实现是 `except Exception: pass`）；
- [六] `save_settings()` 写出的文件带 `schema_version`，且能原样读回。

跑法：py -3.12 tests\\test_o20_wiring.py
"""
import json
import os
import re
import shutil
import sys
import tempfile
import time
import tkinter as tk

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(os.path.dirname(HERE), "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)

from wengao.infra import gw_settings as S       # noqa: E402

FAILS = []
OKS = 0


def ok(name, cond, detail=""):
    global OKS
    if cond:
        OKS += 1
        print("  [PASS] %s" % name)
    else:
        FAILS.append(name)
        print("  [FAIL] %s  %s" % (name, detail))


def eq(name, got, want):
    ok(name, got == want, "got=%r want=%r" % (got, want))


def read_raw(path):
    """读原始字节。文件不存在时返回 b"" 而不是抛异常。

    这一条是给缺陷注入用的：注入「_peek_settings 会改名搬走文件」之后，
    文件真的会不见。若这里抛 FileNotFoundError，整个测试文件直接崩掉退出，
    断言一行都不会打印——看日志的人只会看到一段 traceback，反而不知道
    「原文件被搬走了」这个事实。返回 b"" 能让断言自己红在那一条上。
    """
    if not os.path.isfile(path):
        return b""
    with open(path, "rb") as f:
        return f.read()


# ---------------------------------------------------------------- [一] 静态闸门
def check_static():
    print("\n[一] main.py 不再自己 open 设置文件")
    src = open(os.path.join(SRC, "main.py"), encoding="utf-8").read()

    # 逐行找 `open(_settings_file()` 的真实调用（注释里提到不算）
    hits = []
    for ln in src.splitlines():
        s = ln.strip()
        if s.startswith("#"):
            continue
        if re.search(r"open\(\s*_settings_file\(\)", s):
            hits.append(s)
    ok("main.py 里没有 open(_settings_file()) 直接读写", not hits, repr(hits[:3]))

    # 反向确认：确实在用服务（不是靠删掉所有读写来「通过」的）
    ok("main.py 引了 gw_settings 服务", "gw_settings as S" in src)
    for fn in ("S.load(_settings_file()", "S.save(_settings_file()"):
        ok("main.py 调用了 %s" % fn, fn in src.replace("\n", " ").replace("  ", " ")
           or re.search(re.escape("S.load") + r"\(\s*_settings_file\(\)", src) is not None
           or re.search(re.escape("S.save") + r"\(\s*_settings_file\(\)", src) is not None,
           "未找到")

    # 曾经三宗罪的直接痕迹必须消失
    bad = [
        ("save_settings 里的 except Exception: pass",
         re.search(r"json\.dump\(s, f, ensure_ascii", src) is not None),
        ("写设置时 json.dump 到文件",
         re.search(r"with open\([^)]*settings[^)]*,\s*\"w\"", src) is not None),
    ]
    for name, found in bad:
        ok("已消除：%s" % name, not found)


# ---------------------------------------------------------------- 临时 app
def make_app(box, sp):
    """把 main 的设置路径指到临时目录后起一个 App（同 test_s05 的做法）"""
    import main as m
    m._settings_file = lambda: sp
    m._settings_dir = lambda: box
    root = tk.Tk()
    root.geometry("1100x760+40+40")
    app = m.App(root)
    root.update()
    return m, root, app


def pump(root, ms=300):
    end = time.time() + ms / 1000.0
    while time.time() < end:
        try:
            root.update()
        except Exception:
            return
        time.sleep(0.01)


def main():
    TMP = tempfile.mkdtemp(prefix="o20w-")
    try:
        check_static()

        # ═══════════════════════════════════════════ 二、_peek_settings 只看不动
        print("\n[二] _peek_settings() 对损坏文件一个字节都不动")
        sp = os.path.join(TMP, "settings.json")
        broken = b'{"theme": "dark", "line": "28"'         # 截断的 JSON

        # 起点必须是「没有设置文件」：App 构造期就会先 _peek_* 再 _load_settings，
        # 若一开始就把损坏文件摆在那里，构造完已经被恢复搬走了，验不到 peek 的行为。
        m, root, app = make_app(TMP, sp)
        try:
            with open(sp, "wb") as f:
                f.write(broken)
            got = app._peek_settings()
            eq("只看一眼时读不出内容（损坏）", got, {})
            eq("_peek_theme 退回默认", app._peek_theme(), "gbold")
            eq("损坏文件字节完全没变", read_raw(sp), broken)
            eq("没有生成 .corrupt-* 留存（早期不该动手）",
               [n for n in os.listdir(TMP) if ".corrupt-" in n], [])

            # ═══════════════════════════════════════════ 三、_load_settings 才是恢复点
            print("\n[三] _load_settings() 承担恢复：留存 + 一句话告知")
            app._load_settings()
            keepers = [n for n in os.listdir(TMP) if ".corrupt-" in n]
            ok("损坏文件被留存为 .corrupt-*", len(keepers) == 1, keepers)
            if keepers:
                keep_path = os.path.join(TMP, keepers[0])
                eq("留存文件内容与原文逐字节一致", read_raw(keep_path), broken)
                ok("原路径已让位（不再有损坏内容）",
                   not os.path.exists(sp) or read_raw(sp) != broken)
            notice = app._settings_notice or ""
            ok("攒了一句给用户的话", bool(notice), repr(notice))
            ok("那句话说的是「损坏已恢复」", "损坏" in notice and "默认" in notice, notice)
            ok("那句话里带留存文件名（用户能去捞）", ".corrupt-" in notice, notice)
            # 不能把内部异常/路径泄漏给用户
            ok("那句话不含英文技术栈",
               not any(t in notice for t in ("JSONDecodeError", "ValueError", "Traceback",
                                              "Expecting", "line 1")), notice)
            ok("那句话不含本机绝对路径",
               TMP.lower() not in notice.lower() and "C:\\" not in notice, notice)
        finally:
            root.destroy()

        # ═══════════════════════════════════════════ 四、高版本只读
        print("\n[四] 高版本设置：读了但不写回")
        sp2 = os.path.join(TMP, "settings2.json")
        future = {"schema_version": S.SCHEMA + 5, "theme": "dark",
                  "brand_new_key_from_future": {"x": 1}}
        with open(sp2, "w", encoding="utf-8") as f:
            json.dump(future, f, ensure_ascii=False, indent=2)
        before2 = read_raw(sp2)
        m._settings_file = lambda: sp2
        m._settings_dir = lambda: TMP
        root2 = tk.Tk()
        root2.geometry("1100x760+40+40")
        app2 = m.App(root2)
        pump(root2, 200)
        try:
            eq("写回闸已关掉", getattr(app2, "_settings_writable", None), False)
            ok("用户被告知「版本更高」",
               "版本" in (app2._settings_notice or ""), app2._settings_notice)
            # 触发一次真正的保存（换主题是最轻的路径）
            app2.theme_key = "nord"
            app2.save_settings()
            pump(root2, 120)
            eq("save_settings 后磁盘字节完全不变", read_raw(sp2), before2)
            back = json.loads(read_raw(sp2).decode("utf-8"))
            eq("新版才有的键还在（没被旧结构抹掉）",
               back.get("brand_new_key_from_future"), {"x": 1})
            ok("运行时标了「已提示过保存失败」避免刷屏",
               getattr(app2, "_settings_save_failed", False) is True)

            # `_save_win_sizes` 是另一条独立写路径（读全量 → 加一段 → 写回），
            # 必须与 save_settings 守同一道闸。拖动一次设置窗就够触发，
            # 比「改设置」更容易撞上高版本文件，不能漏。
            before3 = read_raw(sp2)
            app2._win_sizes = {"settings": (1040, 720)}
            app2._save_win_sizes()
            pump(root2, 120)
            eq("高版本下 _save_win_sizes 也不写盘", read_raw(sp2), before3)
            back2 = json.loads(read_raw(sp2).decode("utf-8"))
            eq("尺寸没被写进去（新版结构没被动过）",
               back2.get("win_sizes"), None)
            eq("新版才有的键也还在",
               back2.get("brand_new_key_from_future"), {"x": 1})
        finally:
            root2.destroy()

        # ═══════════════════════════════════════════ 五、写失败必须提示
        print("\n[五] 写入失败必须让用户知道（旧实现 except: pass）")
        sp3 = os.path.join(TMP, "settings3.json")
        m._settings_file = lambda: sp3
        m._settings_dir = lambda: TMP
        root3 = tk.Tk()
        root3.geometry("1100x760+40+40")
        app3 = m.App(root3)
        pump(root3, 200)
        real_save = S.save
        try:
            def boom(path, data, keep_last_good=True):
                raise S.SettingsError("WRITE", "设置保存失败：磁盘已满",
                                      "磁盘可能已满或数据目录只读，改动没有被保存。")
            S.save = boom
            app3._settings_save_failed = False
            app3.theme_key = "nord"
            app3.save_settings()
            pump(root3, 120)
            ok("写失败时置了失败标记", app3._settings_save_failed is True)
            ok("失败没有把异常抛给调用方（界面不该崩）", True)
        finally:
            S.save = real_save
            root3.destroy()

        # ═══════════════════════════════ 五B、启动只读一次 + 只读快照（第 5 条）
        print("\n[五B] 启动期只读一次 / 快照只读 / 未知键保留")
        sp5 = os.path.join(TMP, "settings5.json")
        seeded = {"schema_version": S.SCHEMA, "theme": "nord", "line": "28",
                  "win_sizes": {"settings": [1040, 720]},
                  # 模拟「更新版本才有的键 + 用户自定义键」
                  "future_only": {"a": 1}, "my_own_key": "用户自己加的"}
        with open(sp5, "w", encoding="utf-8") as f:
            json.dump(seeded, f, ensure_ascii=False, indent=2)

        real_load = S.load
        loads = []

        def counting_load(path, *a, **kw):
            loads.append(kw)
            return real_load(path, *a, **kw)

        S.load = counting_load
        m._settings_file = lambda: sp5
        m._settings_dir = lambda: TMP
        root5 = tk.Tk()
        root5.geometry("1100x760+40+40")
        try:
            app5 = m.App(root5)
            pump(root5, 250)
        finally:
            S.load = real_load

        # 启动期原本读 5 次（_peek_theme/_peek_motion/_peek_engine/_load_settings/_load_win_sizes）
        eq("启动期读盘次数从 5 降到 2", len(loads), 2)
        ok("第一次是「只看一眼」（不写回、不恢复）",
           len(loads) == 2 and loads[0].get("write_back") is False
           and loads[0].get("recover") is False, repr(loads[:1]))
        ok("第二次是正经读取（会迁移/恢复，用默认参数）",
           len(loads) == 2 and loads[1] == {}, repr(loads[1:]))

        # 各读取入口再被调用时不该再碰磁盘
        n_before = len(loads)
        S.load = counting_load
        try:
            app5._peek_theme()
            app5._peek_motion()
            app5._peek_engine()
            app5._load_win_sizes()
        finally:
            S.load = real_load
        eq("重复调用 _peek_* / _load_win_sizes 不再读盘", len(loads) - n_before, 0)

        # 快照类型与只读性
        snap = getattr(app5, "_settings_snapshot", None)
        ok("存在设置快照", snap is not None, type(snap).__name__)
        ok("快照仍是 dict 实例（否则 _load_settings 里的 isinstance 分支会走错）",
           isinstance(snap, dict), type(snap))
        eq("快照类型是 ReadOnlySettings", type(snap).__name__, "ReadOnlySettings")
        eq("快照里有磁盘上的内容", snap.get("theme"), "nord")
        eq("win_sizes 从快照读回（不再单独读盘）",
           tuple(app5._win_sizes.get("settings") or ()), (1040, 720))

        # 只读：所有写入口都该抛 TypeError
        for op, call in (("__setitem__", lambda: snap.__setitem__("theme", "hc")),
                         ("__delitem__", lambda: snap.__delitem__("theme")),
                         ("pop", lambda: snap.pop("theme")),
                         ("update", lambda: snap.update({"theme": "hc"})),
                         ("clear", lambda: snap.clear()),
                         ("setdefault", lambda: snap.setdefault("x", 1)),
                         ("popitem", lambda: snap.popitem())):
            raised = False
            try:
                call()
            except TypeError:
                raised = True
            ok("快照拒绝 %s（不会被就地改写）" % op, raised)
        eq("拒绝写入后内容没变", snap.get("theme"), "nord")

        # 未知键必须在重建式写入后保住——这是 v2 那个「并集」逻辑的验证
        eq("读到了未知键", app5._settings_unknown,
           {"future_only": {"a": 1}, "my_own_key": "用户自己加的"})
        app5.theme_key = "hc"
        app5.save_settings()
        pump(root5, 150)
        d5 = json.loads(read_raw(sp5).decode("utf-8"))
        eq("保存后 future_only 仍在", d5.get("future_only"), {"a": 1})
        eq("保存后用户自定义键仍在", d5.get("my_own_key"), "用户自己加的")
        eq("保存后已知键按新值写（新块优先）", d5.get("theme"), "hc")
        eq("保存后 schema_version 仍是当前版本", d5.get("schema_version"), S.SCHEMA)
        # 保存不该把未知键重复写进快照或污染它
        eq("保存后快照本身没被改动", snap.get("theme"), "nord")

        # 已知键清单必须与真实写出的文件吻合，否则「未知」判断会漂。
        # 注意：上面这份文件里**故意带了两个未知键**（future_only / my_own_key），
        # 它们会被并集带回来，所以不能用它核对清单——那两条本来就该出现在文件里、
        # 却不该在已知清单中。核对清单要用一份**干净的**设置（见 [六]）。
        known = set(m.save_settings_keys())
        ok("清单包含 win_sizes（它由 _save_win_sizes 写）", "win_sizes" in known)
        ok("清单包含 schema_version", "schema_version" in known)
        ok("清单不包含这次带回来的未知键",
           not ({"future_only", "my_own_key"} & known),
           sorted({"future_only", "my_own_key"} & known))

        try:
            root5.destroy()
        except Exception:
            pass

        # ═══════════════════════════════════════════ 六、正常保存：带 schema_version，能原样读回
        print("\n[六] 正常保存：带 schema_version，能原样读回")
        sp4 = os.path.join(TMP, "settings4.json")
        m._settings_file = lambda: sp4
        m._settings_dir = lambda: TMP
        root4 = tk.Tk()
        root4.geometry("1100x760+40+40")
        app4 = m.App(root4)
        pump(root4, 200)
        try:
            app4.theme_key = "nord"
            app4.save_settings()
            ok("文件已写出", os.path.isfile(sp4))
            back4, info4 = S.load(sp4)
            eq("读回状态 OK", info4["status"], S.OK)
            eq("带 schema_version", back4.get("schema_version"), S.SCHEMA)
            eq("theme 存下来了", back4.get("theme"), "nord")
            # 老版本要读的镜像键还在（不能因为走服务就丢掉兼容性）
            for k in ("font", "size", "line", "margins", "styles"):
                ok("兼容镜像键 %s 仍在" % k, k in back4, sorted(back4)[:8])
            ok("中文不转义（用户可手改）",
               "\\u" not in read_raw(sp4).decode("utf-8"))
            ok("没有 .gwpart / .gwtmp 临时文件残留",
               not [n for n in os.listdir(TMP) if ".gwpart" in n or ".gwtmp" in n],
               [n for n in os.listdir(TMP) if ".gwpart" in n or ".gwtmp" in n])

            # 已知键清单核对：这份文件是干净起步的（无未知键），
            # 所以写出的每个键都必须落在清单里，清单也不许多出没写的键。
            # 清单是判断「什么是未知键」的唯一依据，漂一格就会把某个真键
            # 当成未知键反复搬来搬去，或者反过来把未知键当已知而抹掉。
            _known = set(m.save_settings_keys())
            _written = set(back4)
            eq("干净设置写出的键全在清单里", sorted(_written - _known), [])
            eq("清单没有多出未写的键（win_sizes 由另一条路径写）",
               sorted(_known - _written - {"win_sizes"}), [])
        finally:
            root4.destroy()

    finally:
        shutil.rmtree(TMP, ignore_errors=True)

    print("\n" + "=" * 60)
    if FAILS:
        print("未通过 %d 项：" % len(FAILS))
        for f in FAILS:
            print("  ✗ " + f)
        sys.exit(1)
    print("全部通过（%d 项）：O20 接入层已守稳" % OKS)


if __name__ == "__main__":
    main()
