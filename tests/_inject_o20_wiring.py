# -*- coding: utf-8 -*-
"""O20 接入层缺陷注入：把修复逐条拆掉，看断言是否真的会红。

判据：每处注入必须打中 ≥1 条断言；一处都不中的说明那条断言形同虚设。
跑法：py -3.12 tests\\_inject_o20_wiring.py（不要进 regression 自动发现，前缀是 _）
"""
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "..", "src")
MAIN = os.path.join(SRC, "main.py")
SETTINGS = os.path.join(SRC, "wengao", "infra", "gw_settings.py")
PY = sys.executable

JOBS = [
    # name, 目标文件, old, new
    ("A1 让 _peek_settings 退回旧写法（损坏文件会被改名搬走）", MAIN,
     "    data, _info = S.load(_settings_file(), write_back=False, recover=False)",
     "    data, _info = S.load(_settings_file(), write_back=False)"),

    ("A2 让 _load_settings 吞掉损坏、不给用户提示", MAIN,
     '        if status == S.RECOVERED:',
     '        if False:'),

    ("A3 关掉高版本写回闸（save_settings 照旧覆盖）", MAIN,
     '        if not getattr(self, "_settings_writable", True):',
     '        if False:'),

    ("A4 写失败静默吞掉（回到 except: pass）", MAIN,
     '        except Exception as exc:               # noqa: BLE001  SettingsError 及意外都要报\n'
     '            if not getattr(self, "_settings_save_failed", False):',
     '        except Exception as exc:               # noqa: BLE001  SettingsError 及意外都要报\n'
     '            if False:'),

    ("A5 保存不写 schema_version", MAIN,
     '        s["schema_version"] = S.SCHEMA\n', ''),

    ("A6 save_settings 退回自己 open 写文件", MAIN,
     '        try:\n            S.save(_settings_file(), s)\n            self._settings_save_failed = False',
     '        try:\n            with open(_settings_file(), "w", encoding="utf-8") as f:\n'
     '                json.dump(s, f, ensure_ascii=False, indent=2)\n'
     '            self._settings_save_failed = False'),

    ("A7 让 _save_win_sizes 无视高版本闸（拖窗就抹掉新版键）", MAIN,
     '            if not getattr(self, "_settings_writable", True):\n                return\n'
     '            path = _settings_file()',
     '            path = _settings_file()'),

    # ── 第 5 条：一次读盘 + 只读快照 ──────────────────────────────
    ("B1 取消快照缓存（退回每次读盘 5 次）", MAIN,
     '        snap = getattr(self, "_settings_snapshot", None)\n'
     '        if snap is not None:\n            return snap\n',
     ''),

    ("B2 让 _load_win_sizes 自己读盘（第 5 次读回来）", MAIN,
     '            data = self._peek_settings()\n'
     '            if not isinstance(data, dict):\n                return out\n'
     '            raw = data.get("win_sizes") or {}',
     '            data, _i = S.load(_settings_file(), allow_migrate=False,\n'
     '                              write_back=False, recover=False)\n'
     '            if not isinstance(data, dict):\n                return out\n'
     '            raw = data.get("win_sizes") or {}'),

    ("B3 让快照可写（只读视图失效）", MAIN,
     '    __setitem__ = _deny\n    __delitem__ = _deny\n',
     ''),

    ("B4 不做未知键并集（重建式写入抹掉新版键）", MAIN,
     '            for _k, _v in _unknown.items():\n                s.setdefault(_k, _v)',
     '            pass'),

    ("B5 不记录未知键", MAIN,
     '            self._settings_unknown = S.split_unknown(s, save_settings_keys())',
     '            self._settings_unknown = {}'),

    ("B6 快照改成普通 dict（不再只读）", MAIN,
     '            self._settings_snapshot = ReadOnlySettings(s)',
     '            self._settings_snapshot = dict(s)'),
]


def snapshot(paths):
    return dict((p, open(p, "rb").read()) for p in paths if os.path.isfile(p))


def restore(snap):
    for p, b in snap.items():
        with open(p, "wb") as f:
            f.write(b)


def run_suite():
    r = subprocess.run([PY, os.path.join(HERE, "test_o20_wiring.py")],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    out = (r.stdout or "") + (r.stderr or "")
    fails = [ln.strip() for ln in out.splitlines() if "[FAIL]" in ln]
    # 崩溃也算「断言抓到了」，但要分开标注：crash 说明脚本没走完，
    # fails 为空时不能当「没打中」——否则注入会造成假绿判定。
    crashed = ("Traceback (most recent call last)" in out) or (r.returncode not in (0, 1))
    return r.returncode, fails, out, crashed


def main():
    snap = snapshot([MAIN, SETTINGS])
    results = []
    try:
        rc, fails, out, crashed = run_suite()
        print("基线：rc=%d 失败 %d 项" % (rc, len(fails)))
        if rc != 0 or crashed:
            print("基线本身就是红的，先修好再注入：")
            for f in fails:
                print("  " + f)
            return 1

        for name, target, old, new in JOBS:
            src = open(target, encoding="utf-8").read()
            if old not in src:
                print("\n%s\n  [跳过] 锚点找不到，注入代码可能已变" % name)
                results.append((name, None, "anchor-missing"))
                continue
            broken = src.replace(old, new, 1)
            with open(target, "w", encoding="utf-8", newline="") as f:
                f.write(broken)
            try:
                rc2, fails2, out2, crashed2 = run_suite()
            finally:
                restore(snap)
            if "SyntaxError" in out2 or "IndentationError" in out2:
                print("\n%s\n  [注入语法错] 需要调整注入写法" % name)
                results.append((name, 0, "syntax"))
                continue
            if crashed2 and not fails2:
                # 直接崩了：断言没机会打印。这仍算「被抓到」，但要如实说明，
                # 不能悄悄当成通过（否则下次有人真把测试改崩了也看不出来）。
                print("\n%s\n  [测试崩溃] 断言没跑到就退出了，需先让脚本能跑完" % name)
                tail = [ln for ln in out2.splitlines() if ln.strip()][-3:]
                for ln in tail:
                    print("    " + ln[:140])
                results.append((name, 0, "crash"))
                continue
            print("\n%s\n  打中 %d 条：" % (name, len(fails2)))
            for f in fails2[:6]:
                print("    " + f.replace("[FAIL] ", ""))
            results.append((name, len(fails2), "ok" if fails2 else "MISSED"))
    finally:
        restore(snap)
        print("\n已还原源文件。")

    print("\n" + "=" * 66)
    bad = [r for r in results if r[2] in ("MISSED", "anchor-missing", "syntax", "crash")]
    for name, n, st in results:
        print("  %-52s %s %s" % (name[:52], n if n is not None else "-", st))
    if bad:
        print("\n有 %d 处注入没被正常捕获 —— 见上表状态列" % len(bad))
        return 1
    print("\n全部 %d 处注入均被断言捕获，无恒真。" % len(results))
    return 0


if __name__ == "__main__":
    sys.exit(main())
