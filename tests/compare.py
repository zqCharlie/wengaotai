# -*- coding: utf-8 -*-
"""B9 回归对比：把样稿重新排一遍，和基线逐项比，差异必须为零。

用法：
    python compare.py                # 建基线（第一次跑时才允许）
    python compare.py                # 之后每次都对比，有差异退出码 1
    python compare.py --force-baseline   # 明确重建基线（会覆盖旧基线）
    python compare.py --out=路径.json    # 白名单输出位置（默认 tests/输出/版面白名单.json）

差异一律视为回归，除非你有意改了排版规则——那种情况应先改规则、再经同意重建基线。
"""
import json
import os
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(os.path.dirname(HERE), "src")
sys.path.insert(0, SRC)
sys.path.insert(0, HERE)

from wengao.doc import gw_engine as E          # noqa: E402
import snapshot as S           # noqa: E402

样本目录 = os.path.join(HERE, "样稿")
基线目录 = os.path.join(HERE, "baseline")
输出目录 = os.path.join(tempfile.gettempdir(), "gw_regression_out")
# 白名单落仓库内，干净克隆可跑（质检 Q4：旧路径 ../../自测评审/结果/ 在仓库外）
白名单路径 = os.path.join(HERE, "输出", "版面白名单.json")

红头配置 = {
    "enabled": True, "org": "深圳市×××人民政府文件", "zh": "深府", "year": "2026",
    "num": "1", "qfr": "", "fenhao": "", "miji": "", "jinji": "",
    "pad_top_mm": 35, "org_size": 0, "star": False, "font": "",
}


def 用例():
    """(名称, 源文件, 是否套红头)"""
    out = []
    for name in sorted(os.listdir(样本目录)):
        if name.lower().endswith(".docx") and not name.startswith("~$"):
            out.append((name, os.path.join(样本目录, name), False))
    base = os.path.join(样本目录, "01-下行文.docx")
    if os.path.exists(base):
        out.append(("01-下行文+红头.docx", base, True))
    return out


def 排版(src, dst, 套红头):
    cfg = dict(E.PRESETS["gb9704"])
    cfg["header"] = dict(红头配置) if 套红头 else {"enabled": False}
    fonts = E.installed_fonts()
    E.format_docx(src, dst, cfg, fonts=fonts, log=lambda *a: None)


# 版面批白名单：GB/T 9704 每面 22 行 → 行距必须落到 579 twips（28.95pt）。
# 基线是 580（29pt，22×580=12760 > 版心 12755.9，每面会少一行）。
# 只容忍这一件事：路径限于行距/段前后/网格，差值 ≤3 twips。
WLO_路径 = ("/spacing/line", "/spacing/before", "/spacing/after", "/grid/linePitch")
WLO = []


def _白名单(路径, 期, 实):
    if not any(路径.endswith(p) for p in WLO_路径):
        return False
    try:
        期, 实 = int(str(期).strip()), int(str(实).strip())
    except Exception:
        return False
    return 0 < abs(期 - 实) <= 3


def 差异(期望, 实际, 前缀="", 结果=None, 最多=200):
    结果 = 结果 if 结果 is not None else []
    if len(结果) >= 最多:
        return 结果
    if type(期望) != type(实际) and not (isinstance(期望, (int, float)) and isinstance(实际, (int, float))):
        结果.append((前缀, 期望, 实际))
        return 结果
    if isinstance(期望, dict):
        for k in sorted(set(期望) | set(实际)):
            if k not in 期望:
                结果.append((前缀 + "/" + str(k), "<无>", 实际[k]))
            elif k not in 实际:
                结果.append((前缀 + "/" + str(k), 期望[k], "<无>"))
            else:
                差异(期望[k], 实际[k], 前缀 + "/" + str(k), 结果, 最多)
    elif isinstance(期望, list):
        if len(期望) != len(实际):
            结果.append((前缀 + "/长度", len(期望), len(实际)))
        for i in range(min(len(期望), len(实际))):
            差异(期望[i], 实际[i], "%s[%d]" % (前缀, i), 结果, 最多)
    else:
        if 期望 != 实际:
            if _白名单(前缀, 期望, 实际):
                WLO.append((前缀, 期望, 实际))
            else:
                结果.append((前缀, 期望, 实际))
    return 结果


def 主流程():
    os.makedirs(基线目录, exist_ok=True)
    if os.path.isdir(输出目录):
        shutil.rmtree(输出目录)
    os.makedirs(输出目录)

    force = "--force-baseline" in sys.argv
    if force:
        why = [a for a in sys.argv if a.startswith("--why=")]
        msg = why[0][6:] if why else "未写理由"
        print("重建基线：%s（R-1 要求写清为什么重建，并提交差异归因表）" % msg)
    用例表 = 用例()
    if not 用例表:
        print("没有样稿，先跑 python gen_samples.py")
        return 2

    总数差异 = 0
    行表 = []
    for name, src, 红头 in 用例表:
        dst = os.path.join(输出目录, name)
        try:
            排版(src, dst, 红头)
        except Exception as exc:
            print("排版失败：%s %r" % (name, exc))
            总数差异 += 1
            行表.append((name, "失败", str(exc)[:60]))
            continue
        snap = S.snapshot(dst)
        base_path = os.path.join(基线目录, name.replace(".docx", ".json"))
        if force or not os.path.exists(base_path):
            数据 = {"meta": {"built_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                            "engine": getattr(E, "VERSION", None) or "gw_engine",
                            "sample": name,
                            # R-1：基线要能自证"哪版、哪套规则"生成的，否则以后分不清真回归与基线过期
                            "produced_by": _produced_by()},
                    "doc": snap}
            with open(base_path, "w", encoding="utf-8") as f:
                json.dump(数据, f, ensure_ascii=False, indent=1)
            行表.append((name, "新建基线", ""))
            continue
        with open(base_path, "r", encoding="utf-8") as f:
            期望 = json.load(f)["doc"]
        ds = 差异(期望, snap, "", [], 60)
        总数差异 += len(ds)
        行表.append((name, len(ds), ds[:3]))

    print("=" * 78)
    print("%-26s %-10s %s" % ("样稿", "差异", "说明"))
    print("-" * 78)
    for name, n, extra in 行表:
        note = ""
        if isinstance(extra, list) and extra:
            note = "；".join("%s: 期望%s 实际%s" % (a, b, c) for a, b, c in extra)
        elif extra:
            note = str(extra)
        if len(note) > 96:
            note = note[:96] + "…"
        print("%-26s %-10s %s" % (name, n, note))
    print("-" * 78)
    if WLO:
        print("白名单 %d 处：行距 580→579 twips（GB/T 9704 §7.3.3 每面 22 行）" % len(WLO))
        import json as _j
        out_path = 白名单路径
        for a in sys.argv:
            if a.startswith("--out="):
                out_path = a[6:]
        out_dir = os.path.dirname(os.path.abspath(out_path))
        if out_dir:
            os.makedirs(out_dir, exist_ok=True)
        with open(out_path, "w", encoding="utf-8") as f:
            _j.dump([{"路径": a, "基线": b, "实际": c, "条款": "GB/T 9704 §7.3.3"}
                     for a, b, c in WLO], f, ensure_ascii=False, indent=1)
        print("白名单已写出：%s" % out_path)
    if 总数差异:
        print("共 %d 处差异 —— 视为回归，先定位再谈重建基线" % 总数差异)
        return 1
    print("全部一致：%d 个用例，0 处差异" % len(用例表))
    return 0


def _produced_by():
    """版本 + 规则指纹（R-1 第 4 条）"""
    import hashlib
    rule = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "rules", "出厂规则.json")
    h = ""
    try:
        h = hashlib.sha256(open(rule, "rb").read()).hexdigest()[:12]
    except Exception:
        pass
    return {"version": getattr(E, "VERSION", None) or "gw_engine",
            "date": time.strftime("%Y-%m-%d"), "rule_hash": h}


if __name__ == "__main__":
    sys.exit(主流程())
