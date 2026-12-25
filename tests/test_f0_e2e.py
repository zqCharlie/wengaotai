# -*- coding: utf-8 -*-
"""F0 端到端验证：真签名清单 → 真验签 → min_version 归一 → 落盘 → 强制态。

不打桩 app_updater 的验签逻辑（报告 4.3 WP2 硬约束），用 Ed25519 现签一份
`min_version > current` 的清单，走 `AutoUpdater.check()` 真实链路，确认：
1. 清单验签 VALID；
2. `min_version` 让 app_updater 把 `manifest["mandatory"]` 归为 True；
3. UpdateManager 把它落进 required_update.json；
4. 重启（新建管理器）后仍为强制态；
5. 版本追平后缓存自动清除。

跑法：py -3.12 tests\\test_f0_e2e.py
"""
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(os.path.dirname(HERE), "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)
REPO = os.path.dirname(HERE)

from wengao.infra import app_updater as AU          # noqa: E402
from wengao.infra import gw_update as U             # noqa: E402
from wengao.infra import gw_update_config as CFG    # noqa: E402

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


def main():
    tmp = tempfile.mkdtemp(prefix="f0e2e-")
    cfg_dir = os.path.join(tmp, "config")
    os.makedirs(cfg_dir, exist_ok=True)
    U.P.config_dir = lambda: cfg_dir

    try:
        # ---------------------------------------------------------- 造清单
        print("[1] 用真实 Ed25519 私钥签一份 min_version > current 的清单")
        seed = os.urandom(32)
        pub = AU.ed25519_publickey(seed)
        kid = AU.public_key_id(pub)
        cur = CFG.APP_VERSION
        target = "9.9.9"        # 保证远高于当前版本

        payload_path = os.path.join(tmp, "文稿台-9.9.9.zip")
        with open(payload_path, "wb") as f:
            f.write(b"PK\x05\x06" + b"\x00" * 18)     # 空 zip 骨架，只为算 sha256/size
        import hashlib
        sha = hashlib.sha256(open(payload_path, "rb").read()).hexdigest()

        manifest = {
            "version": target,
            "url": payload_path,          # 本地源
            "sha256": sha,
            "size": os.path.getsize(payload_path),
            "exe": CFG.EXE_NAME,
            "notes": "· 必须升级到新主版本\n· 新版版式引擎",
            "mandatory": False,           # 故意写 False：靠 min_version 归一
            "min_version": target,
            "published_at": "2026-12-22T10:00:00Z",
        }
        sig = AU.ed25519_sign(seed, AU.canonical_manifest_bytes(manifest))
        manifest["signature"] = sig.hex()
        manifest["key_id"] = kid

        mpath = os.path.join(tmp, "latest.json")
        with open(mpath, "w", encoding="utf-8") as f:
            json.dump(manifest, f, ensure_ascii=False, indent=2)
        ok("清单已签名", os.path.isfile(mpath))
        ok("清单 mandatory 原始值为 False", manifest["mandatory"] is False)

        # ---------------------------------------------------------- 真验签
        print("[2] 走 AutoUpdater.check() 真实链路")
        upd = AU.AutoUpdater(
            app_name=CFG.APP_NAME,
            current_version=cur,
            exe_name=CFG.EXE_NAME,
            manifest_urls=[mpath],
            trusted_keys={kid: pub.hex()},
            channel=getattr(CFG, "STATE_CHANNEL", "stable"),
            check_interval=1,
            allow_local_sources=True,
            log=lambda m: None,
        )
        got = upd.check(force=True)
        ok("真实链路拿到清单", bool(got), got)
        if not got:
            return 1
        ok("验签后 mandatory 被 min_version 归一为 True",
           got.get("mandatory") is True, got.get("mandatory"))
        ok("清单 version 正确", got.get("version") == target, got.get("version"))
        st = upd.get_last_check_status()
        ok("检查状态非失败", st.get("status") not in ("failed", "not_checked"), st)

        # ---------------------------------------------------------- 落盘
        print("[3] UpdateManager 落盘 + 强制态")

        class FakeRoot(object):
            @staticmethod
            def after(ms, fn=None):
                return "job"

            @staticmethod
            def after_cancel(j):
                pass

            @staticmethod
            def winfo_exists():
                return True

        class FakeApp(object):
            root = FakeRoot()

            def __init__(self):
                self.ss = 0

            def save_settings(self):
                self.ss += 1

            def stop_polling(self):
                pass

        app = FakeApp()
        mgr = U.UpdateManager(app, log=lambda *a, **k: None)
        shown = []

        class D(object):
            def __init__(self):
                self._prog = (0, 0)

            def exists(self):
                return True

            def show_available(self, m):
                shown.append(m)

            def show_up_to_date(self, latest=""):
                pass
        mgr.dialog = D()

        mgr._handle_checked({"manifest": got, "status": st, "manual": False})
        eq_path = U._required_file()
        ok("required_update.json 已写入", os.path.isfile(eq_path), eq_path)
        data = json.load(open(eq_path, encoding="utf-8"))
        ok("缓存 min_version = 9.9.9", data.get("min_version") == target, data)
        ok("缓存 schema_version 跟随常量", data.get("schema_version") == U._REQUIRED_SCHEMA)
        ok("缓存 source_version 有值", bool(data.get("source_version")))
        ok("mgr 已是强制态", mgr.is_mandatory())
        ok("弹出了 available 窗", len(shown) == 1)

        # ---------------------------------------------------------- 重启
        print("[4] 模拟重启（断网，读缓存）")
        mgr2 = U.UpdateManager(FakeApp(), log=lambda *a, **k: None)
        ok("重启后仍强制", mgr2.is_mandatory())
        ok("重启后最低版本 = 9.9.9", mgr2.required_min_version() == target)

        # 无源时走强制失败
        failed = []
        mgr2._show_required_failure = lambda msg: failed.append(msg)
        mgr2.sources = lambda: []
        mgr2._auto_tick()
        ok("重启+无源 → 强制失败窗", len(failed) == 1, failed)
        ok("失败窗提示最低版本", target in failed[0], failed[0][:60])

        # ---------------------------------------------------------- 追平
        print("[5] 权威检查返回 up_to_date → 自动清缓存")
        mgr2._handle_checked({"manifest": None,
                              "status": {"status": "up_to_date", "latest": target},
                              "manual": False})
        ok("up_to_date 后缓存被清", not os.path.isfile(eq_path))
        ok("up_to_date 后不再强制", not mgr2.is_mandatory())

        # ---------------------------------------------------------- 篡改检测
        print("[6] 篡改清单验签必失败（确认没削弱验签）")
        bad = dict(manifest)
        bad["version"] = "9.9.10"          # 改版本，签名不变
        badp = os.path.join(tmp, "bad.json")
        with open(badp, "w", encoding="utf-8") as f:
            json.dump(bad, f, ensure_ascii=False)
        upd2 = AU.AutoUpdater(
            app_name=CFG.APP_NAME, current_version=cur, exe_name=CFG.EXE_NAME,
            manifest_urls=[badp], trusted_keys={kid: pub.hex()},
            channel=getattr(CFG, "STATE_CHANNEL", "stable"), check_interval=1,
            allow_local_sources=True, log=lambda m: None)
        r = upd2.check(force=True)
        ok("篡改后的清单不被接受", r is None, r)
        st2 = upd2.get_last_check_status()
        ok("状态为失败/无有效清单",
           st2.get("status") in ("failed", "not_checked", "bad_signature"), st2)

        return 1 if FAILS else 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def eq(name, got, want):
    ok(name, got == want, "got=%r want=%r" % (got, want))


if __name__ == "__main__":
    rc = main()
    print("")
    if FAILS:
        print("失败 %d 项：" % len(FAILS))
        for n in FAILS:
            print("  - %s" % n)
        sys.exit(1)
    print("全部通过（%d 项）" % OKS)
    sys.exit(0)
