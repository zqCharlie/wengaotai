# -*- coding: utf-8 -*-
"""O20：设置文件的 schema / 迁移 / 原子写 / 损坏恢复。

对应 Batch10 O20 的验证步骤：
- 合法 v1 roundtrip；
- 无 schema 旧文件迁移并生成备份；
- 截断 / 非法 JSON 恢复默认且原文件留存；
- 高版本不被覆盖；
- 写入中途异常时旧文件字节不变且无临时文件残留。

跑法：py -3.12 tests\\test_o20_settings.py
"""
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))

from wengao.infra import gw_settings as S       # noqa: E402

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


def read_raw(path):
    with open(path, "rb") as f:
        return f.read()


def main():
    TMP = tempfile.mkdtemp(prefix="o20-")
    try:
        # ═══════════════════════════════════════════ 一、合法 v1 roundtrip
        print("[一] 合法 v1 roundtrip")
        p = os.path.join(TMP, "settings.json")
        data = S.new_document()
        data.update({"theme": "dark", "line": "28", "margins": {"top": "37"}})
        S.save(p, data)
        ok("文件已写出", os.path.isfile(p))
        back, info = S.load(p)
        eq("读回状态是 OK", info["status"], S.OK)
        eq("读回版本", info["version"], S.SCHEMA)
        eq("theme 原样", back.get("theme"), "dark")
        eq("嵌套 margins 原样", back.get("margins"), {"top": "37"})
        eq("schema_version 在里面", back.get("schema_version"), S.SCHEMA)
        # 写出来是带缩进的、可直接阅读的 JSON
        raw = read_raw(p).decode("utf-8")
        ok("是缩进过的可读 JSON", "\n  " in raw, raw[:40])
        ok("中文不转义（用户手改能看懂）",
           "\\u" not in raw, raw[:60] if "\\u" in raw else "")

        # ═══════════════════════════════════════════ 二、last-good 备份
        print("\n[二] last-good：替换前留存上一份")
        data2 = dict(data)
        data2["theme"] = "nord"
        S.save(p, data2)
        lg = p + S.LAST_GOOD_SUFFIX
        ok("last-good 已生成", os.path.isfile(lg))
        lg_data = json.loads(read_raw(lg).decode("utf-8"))
        eq("last-good 存的是**上一份**（dark 而非 nord）", lg_data.get("theme"), "dark")
        back2, _ = S.load(p)
        eq("当前文件是新内容", back2.get("theme"), "nord")

        # ═══════════════════════════════════════════ 三、v0 旧文件迁移
        print("\n[三] 无 schema_version 的旧文件：迁移 + 备份")
        p3 = os.path.join(TMP, "old.json")
        old = {"font": "仿宋_GB2312", "size": "16", "title_font": "方正小标宋简体",
               "title_size": "22", "theme": "xuan", "line": "30",
               "unknown_future_key": {"keep": "me"}}
        with open(p3, "w", encoding="utf-8") as f:
            json.dump(old, f, ensure_ascii=False)
        ok("迁移前没有 schema_version", "schema_version" not in old)
        got, info3 = S.load(p3)
        eq("状态是已迁移", info3["status"], S.MIGRATED)
        eq("原版本读作 v0", info3["version"], 0)
        eq("迁移后到当前版本", got.get("schema_version"), S.SCHEMA)
        eq("老平铺 font 保留", got.get("font"), "仿宋_GB2312")
        eq("theme 不丢", got.get("theme"), "xuan")
        # 关键：不认识的键必须保留，否则用户配置/新版本字段会被抹掉
        eq("未知的新键被保留（不丢用户配置）",
           got.get("unknown_future_key"), {"keep": "me"})
        # v0→v1 补出了 styles 全槽位
        styles = got.get("styles") or {}
        ok("补出了 styles 槽位", bool(styles), repr(styles))
        eq("styles.body.font 来自老 font", (styles.get("body") or {}).get("font"),
           "仿宋_GB2312")
        eq("styles.title.font 来自 title_font",
           (styles.get("title") or {}).get("font"), "方正小标宋简体")
        # 备份文件
        baks = [n for n in os.listdir(TMP) if n.startswith("old.json.bak-v0-")]
        ok("生成了 v0 备份文件", len(baks) == 1, repr(baks))
        if baks:
            bak_data = json.loads(read_raw(os.path.join(TMP, baks[0])).decode("utf-8"))
            eq("备份里是**原始**内容（没有 schema_version）",
               "schema_version" in bak_data, False)
            eq("备份里老 font 在", bak_data.get("font"), "仿宋_GB2312")
        # 写回后文件里确实是当前版本
        disk = json.loads(read_raw(p3).decode("utf-8"))
        eq("写回后磁盘上是当前版本", disk.get("schema_version"), S.SCHEMA)
        # 再读一次：已是当前版本，不该再备份
        _, info3b = S.load(p3)
        eq("二次读取状态 OK（不再重复迁移）", info3b["status"], S.OK)
        baks2 = [n for n in os.listdir(TMP) if n.startswith("old.json.bak-v0-")]
        eq("没有产生第二份备份", len(baks2), 1)

        # 只迁移不写回
        p3c = os.path.join(TMP, "readonly.json")
        with open(p3c, "w", encoding="utf-8") as f:
            json.dump({"font": "楷体_GB2312", "size": "16"}, f, ensure_ascii=False)
        before = read_raw(p3c)
        got3c, info3c = S.load(p3c, write_back=False)
        eq("write_back=False 状态仍报 MIGRATED", info3c["status"], S.MIGRATED)
        eq("内存里已迁移", got3c.get("schema_version"), S.SCHEMA)
        eq("磁盘字节没动", read_raw(p3c), before)

        # ═══════════════════════════════════════ 三B、v1 → v2（10C 新增）
        #
        # O09–O19 整改记录第 367 行明确要求：「O20 做迁移链时要能认出这两个键」。
        # 这一组就是那条要求的落地验证。
        # 10G（U05）：v3 加进迁移链（`task_history`），所以这里的「当前版本」断言
        # 改成与 S.SCHEMA 同步比较，不写死数字 —— 写死 2 的那几条会在加 v3 时
        # 全部变红，而它们要验的是「迁到**当前**版本」不是「只有两级」。
        print("\n[三B] v1 → v2：补出 O19/O10 新增键 + 清掉废弃更新键")
        ok("SCHEMA 至少是 2（v2 已存在）", S.SCHEMA >= 2, S.SCHEMA)
        ok("迁移链上有 0→1 与 1→2", {0, 1}.issubset(set(S.MIGRATIONS)),
           sorted(S.MIGRATIONS))

        p2 = os.path.join(TMP, "v1.json")
        v1doc = {"schema_version": 1, "theme": "nord", "line": "27",
                 # v1 时代还没有这两个键
                 # 废弃的更新配置（保留它们会误导用户去改）
                 "auto_update": True, "update_urls": ["https://old.example/x"],
                 "update_allow_local": True, "update_interval": 6,
                 # 用户自定义键，必须留
                 "my_custom": {"a": 1}}
        with open(p2, "w", encoding="utf-8") as f:
            json.dump(v1doc, f, ensure_ascii=False)
        got2, info2 = S.load(p2)
        eq("状态是已迁移", info2["status"], S.MIGRATED)
        eq("原版本读作 v1", info2["version"], 1)
        eq("升到 v2", got2.get("schema_version"), S.SCHEMA)
        # 报告要求的两个键
        eq("补出 perf_log 默认 False", got2.get("perf_log"), False)
        ok("补出 name_rule 默认值（非空字符串）",
           isinstance(got2.get("name_rule"), str) and got2.get("name_rule"),
           repr(got2.get("name_rule")))
        # 直接和命名模块的默认模板比，不从 gw_settings 里挖私有变量——
        # 挖私有变量的写法在默认值改掉时仍会「自己跟自己相等」，等于假绿。
        from wengao.infra import gw_naming as NAMING
        eq("name_rule 用的是 gw_naming.DEFAULT",
           got2.get("name_rule"), NAMING.DEFAULT)
        # **不认识的键仍然是「键名以代码为准」的证明**：报告写的 `naming` 不是设置键，
        # 迁移里不该凭空造出它
        eq("没有凭空造出报告里写的 naming 键", "naming" in got2, False)
        # 废弃键被清掉
        for k in ("auto_update", "update_urls", "update_allow_local", "update_interval"):
            eq("废弃键 %s 已清掉" % k, k in got2, False)
        # 用户键与业务键不受影响
        eq("用户自定义键保留", got2.get("my_custom"), {"a": 1})
        eq("theme 不丢", got2.get("theme"), "nord")
        eq("line 不丢", got2.get("line"), "27")
        # 备份是迁移**前**的 v1 原样
        baksv1 = [n for n in os.listdir(TMP) if n.startswith("v1.json.bak-v1-")]
        ok("生成了 v1 备份", len(baksv1) == 1, repr(baksv1))
        if baksv1:
            raw = json.loads(read_raw(os.path.join(TMP, baksv1[0])).decode("utf-8"))
            eq("备份里保留着废弃键（原件不动）", raw.get("auto_update"), True)
            eq("备份里还是 v1", raw.get("schema_version"), 1)
        # 写回磁盘的也是当前版本
        d2 = json.loads(read_raw(p2).decode("utf-8"))
        eq("磁盘上已是当前版本", d2.get("schema_version"), S.SCHEMA)
        eq("磁盘上也没有废弃键", "auto_update" in d2, False)
        # 再读一次不该再迁
        _, info2b = S.load(p2)
        eq("二次读取 OK（不重复迁移）", info2b["status"], S.OK)

        # migrate() 单独调用：v0 要一路跳到当前版本
        conf0 = {"font": "仿宋", "size": "16", "auto_update": True}
        m0, start0, notes0 = S.migrate(dict(conf0))
        eq("v0 一次跳到当前版本", m0.get("schema_version"), S.SCHEMA)
        eq("起始版本记作 v0", start0, 0)
        eq("每条迁移都记了一笔", len(notes0), S.SCHEMA)
        eq("跳级后 styles 与 perf_log 都补了",
           (bool(m0.get("styles")), m0.get("perf_log")), (True, False))
        eq("跳级后废弃键也清了", "auto_update" in m0, False)

        # 缺迁移函数时必须停手（宁可不迁，不许猜字段）
        real_mig = dict(S.MIGRATIONS)
        try:
            S.MIGRATIONS.pop(0, None)
            S.MIGRATIONS.pop(1, None)
            S.MIGRATIONS[0] = real_mig[0]        # 留 0→1，抽掉 1→2
            raised = False
            try:
                S.migrate({"schema_version": 1})
            except S.SettingsError as exc:
                raised = True
                eq("缺迁移时错误码是 MIGRATION_MISSING", exc.code, "MIGRATION_MISSING")
            ok("缺 1→2 迁移函数时停手抛错（不猜字段）", raised)
        finally:
            S.MIGRATIONS.clear()
            S.MIGRATIONS.update(real_mig)

        # ═══════════════════════════════════════ 三C、v2 → v3（10G · U05 新增）
        print("\n[三C] v2 → v3：补出 U05 的 task_history 保留策略")
        ok("SCHEMA 已是 3", S.SCHEMA == 3, S.SCHEMA)
        ok("迁移链有 0→1 / 1→2 / 2→3",
           {0, 1, 2}.issubset(set(S.MIGRATIONS)), sorted(S.MIGRATIONS))
        pv2 = os.path.join(TMP, "v2.json")
        v2doc = {"schema_version": 2, "theme": "dark", "perf_log": True,
                 "name_rule": "{原名}_排版", "my_custom": 1}
        with open(pv2, "w", encoding="utf-8") as f:
            json.dump(v2doc, f, ensure_ascii=False)
        got3, info3v = S.load(pv2)
        eq("状态是已迁移", info3v["status"], S.MIGRATED)
        eq("原版本 v2", info3v["version"], 2)
        eq("升到 v3", got3.get("schema_version"), S.SCHEMA)
        eq("补出 task_history 默认值", got3.get("task_history"),
           {"mode": "count", "keep": 100, "days": 90})
        eq("原有键一个不动（perf_log）", got3.get("perf_log"), True)
        eq("用户自定义键保留", got3.get("my_custom"), 1)
        # 非法值：加载时回退默认 + 给出 warn 说明，绝不抛
        bad, warn = S.check_task_history({"mode": "weird", "keep": 0,
                                          "days": 99999})
        eq("check_task_history 非法全回退", bad,
           {"mode": "count", "keep": 100, "days": 90})
        ok("非法时给出可读说明", bool(warn) and "keep" in warn, repr(warn))
        good, warn2 = S.check_task_history({"mode": "days", "keep": "x",
                                            "days": 30})
        eq("只坏一个：days 保留、mode 保留", (good["mode"], good["days"]),
           ("days", 30))
        eq("坏掉的那个回退默认 keep=100", good["keep"], 100)
        eq("布尔 true 不当整数 1", S.check_task_history({"keep": True})[0]["keep"],
           100)
        eq("范围边界：keep=1 合法", S.check_task_history({"keep": 1})[0]["keep"], 1)
        eq("范围边界：days=3650 合法",
           S.check_task_history({"days": 3650})[0]["days"], 3650)
        eq("非对象 → 回默认", S.check_task_history("oops")[0],
           {"mode": "count", "keep": 100, "days": 90})

        # ═══════════════════════════════════════════ 四、损坏恢复
        print("\n[四] 损坏文件：留存原文件 + 回默认值")
        cases = [
            ("截断的 JSON", '{"theme": "dark", "line":'),
            ("完全不是 JSON", "this is not json at all"),
            ("顶层是数组", '["a", "b"]'),
            ("顶层是字符串", '"just a string"'),
        ]
        for label, content in cases:
            pc = os.path.join(TMP, "corrupt-%s.json" % abs(hash(label)))
            with open(pc, "w", encoding="utf-8") as f:
                f.write(content)
            before_c = read_raw(pc)
            gotc, infoc = S.load(pc)
            ok("%s → 状态 RECOVERED" % label, infoc["status"] == S.RECOVERED,
               infoc["status"])
            eq("%s → 回默认值" % label, gotc, {})
            ok("%s → 原文件被留存（不删）" % label, bool(infoc.get("corrupt")),
               infoc.get("corrupt"))
            if infoc.get("corrupt"):
                ok("%s → 留存文件内容与原文一致" % label,
                   read_raw(infoc["corrupt"]) == before_c)
                ok("%s → 原路径已空出（可重新写入）" % label,
                   not os.path.exists(pc))

        # 空文件：按「首次运行」处理，不算损坏
        pe = os.path.join(TMP, "empty.json")
        open(pe, "w").close()
        gote, info_e = S.load(pe)
        eq("空文件 → 状态 ABSENT（不是损坏）", info_e["status"], S.ABSENT)
        eq("空文件 → 回默认值", gote, {})
        ok("空文件 → 没有被改名留存", os.path.exists(pe))

        # 文件不存在
        gotm, info_m = S.load(os.path.join(TMP, "no-such.json"))
        eq("不存在 → 状态 ABSENT", info_m["status"], S.ABSENT)
        eq("不存在 → 空配置", gotm, {})

        # ═══════════════════════════════════════════ 五、高版本不覆盖
        print("\n[五] 更高版本的设置文件：只读、绝不覆盖")
        pn = os.path.join(TMP, "future.json")
        future = {"schema_version": 99, "theme": "dark",
                  "brand_new_key": {"v99": True}}
        with open(pn, "w", encoding="utf-8") as f:
            json.dump(future, f, ensure_ascii=False)
        before_n = read_raw(pn)
        gotn, infon = S.load(pn)
        eq("状态是 TOO_NEW", infon["status"], S.TOO_NEW)
        eq("原版本号读得到", infon["version"], 99)
        eq("已知键照读（theme）", gotn.get("theme"), "dark")
        eq("磁盘字节完全没动", read_raw(pn), before_n)
        eq("高版本文件没有被备份（没写就没备份）",
           [n for n in os.listdir(TMP) if n.startswith("future.json.bak")], [])
        # 迁移函数也要拒绝
        migrated, start, notes = S.migrate(dict(future))
        eq("migrate() 对高版本原样返回", migrated.get("schema_version"), 99)
        ok("migrate() 给出只读说明", any("只读" in n for n in notes), repr(notes))

        # ═══════════════════════════════════════════ 六、写入失败必须抛出
        print("\n[六] 写入失败必须抛异常（不许 except: pass）")
        try:
            S.save(os.path.join(TMP, "bad.json"), ["not", "a", "dict"])
            ok("非对象内容被拒绝（抛 SettingsError）", False, "竟然写成功了")
        except S.SettingsError as exc:
            ok("非对象内容被拒绝（抛 SettingsError）", True)
            eq("错误码 BAD_DATA", exc.code, "BAD_DATA")

        # 目录不可写：用一个「同名文件」占住目录位置，模拟建目录失败
        blocker = os.path.join(TMP, "blocked")
        with open(blocker, "w", encoding="utf-8") as f:
            f.write("x")
        target = os.path.join(blocker, "settings.json")   # blocker 是文件，建不了子目录
        raised = None
        try:
            S.save(target, {"a": 1})
        except S.SettingsError as exc:
            raised = exc
        except OSError as exc:
            raised = exc
        ok("目录建不出来时抛出（不是静默失败）", raised is not None,
           type(raised).__name__ if raised else "没抛")
        ok("异常带用户可读说明",
           raised is not None and bool(getattr(raised, "hint", "") or str(raised)),
           str(raised)[:60] if raised else "")

        # ═══════════════════════════════════════════ 七、原子性：无临时残留
        print("\n[七] 原子写：不留 .gwpart 临时文件")
        pa = os.path.join(TMP, "atomic.json")
        S.save(pa, {"schema_version": S.SCHEMA, "theme": "one"})
        S.save(pa, {"schema_version": S.SCHEMA, "theme": "hc"})
        leftovers = [n for n in os.listdir(TMP) if ".gwpart" in n]
        eq("没有 .gwpart 残留", leftovers, [])
        gota, _ = S.load(pa)
        eq("最后一次写入生效", gota.get("theme"), "hc")

        # 写坏一次（模拟中途异常）后旧文件仍完好
        before_a = read_raw(pa)
        real_write = S.A.write_text

        def boom(*a, **kw):
            raise S.A.AtomicError("VERIFY", "模拟中途失败")

        S.A.write_text = boom
        try:
            S.save(pa, {"schema_version": S.SCHEMA, "theme": "SHOULD-NOT-LAND"})
            ok("写入失败被抛出", False, "没抛")
        except S.SettingsError as exc:
            ok("写入失败被抛出", True)
            ok("错误文案说明改动没保存",
               "没有" in str(exc) or "失败" in str(exc), str(exc)[:60])
        finally:
            S.A.write_text = real_write
        eq("失败后旧文件字节完全不变", read_raw(pa), before_a)
        gota2, _ = S.load(pa)
        eq("旧内容仍是 hc（没有被半成品污染）", gota2.get("theme"), "hc")

    finally:
        shutil.rmtree(TMP, ignore_errors=True)

    print("\n" + "=" * 60)
    if FAILS:
        print("未通过 %d 项：" % len(FAILS))
        for f in FAILS:
            print("  ✗ " + f)
        sys.exit(1)
    print("全部通过（%d 项）：O20 设置文件服务已守稳" % OKS)


if __name__ == "__main__":
    main()
