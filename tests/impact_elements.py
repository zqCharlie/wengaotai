# -*- coding: utf-8 -*-
"""批次 09 的影响面：附注 / 附件起页 / 标题回行，开与关各跑一遍。

两组对照：
  关掉三项要素 → 必须与旧基线逐字段一致（证明只有这三项改了东西）；
  打开三项要素 → 列出每份稿子真正变化的键，并说明为什么变。

跑法：cd 回归 && python impact_elements.py
"""

import copy
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, HERE)

from wengao.doc import gw_engine as E      # noqa: E402
import snapshot as S       # noqa: E402

样本 = os.path.join(HERE, "样稿")
基线 = os.environ.get("GW_BASE") or os.path.join(HERE, "baseline")


def diff(a, b, path="", out=None):
    out = out if out is not None else []
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b)):
            diff(a.get(k), b.get(k), path + "/" + str(k), out)
    elif isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        for i in range(len(a)):
            diff(a[i], b[i], "%s[%d]" % (path, i), out)
    elif a != b:
        out.append((path, a, b))
    return out


def cfg_with(on):
    cfg = copy.deepcopy(dict(E.PRESETS["gb9704"]))
    cfg["header"] = {"enabled": False}
    el = copy.deepcopy(cfg.get("要素") or {})
    for k in ("附注", "附件", "标题回行"):
        el.setdefault(k, {})["启用"] = bool(on)
    cfg["要素"] = el
    return cfg


def run(name, cfg, tmp):
    dst = os.path.join(tmp, name)
    E.format_docx(os.path.join(样本, name), dst, cfg, fonts=E.installed_fonts(),
                  log=lambda *a: None)
    return S.snapshot(dst)


def main():
    tmp = tempfile.mkdtemp(prefix="gw_elem_")
    print("== 第一组：三项要素全关，应与旧基线一致")
    bad = 0
    for name in sorted(os.listdir(样本)):
        if not name.lower().endswith(".docx") or name.startswith("~$"):
            continue
        base_json = os.path.join(基线, os.path.splitext(name)[0] + ".json")
        if not os.path.exists(base_json):
            print("%-26s 无基线（新样稿），跳过" % name)
            continue
        with open(base_json, "r", encoding="utf-8") as f:
            raw = json.load(f)
        old = raw.get("doc", raw)
        d = diff(old, run(name, cfg_with(False), tmp))
        print("%-26s %s" % (name, "一致" if not d else "%d 处差异（不该有）" % len(d)))
        bad += 0 if not d else 1
    print("关掉后的差异文件数：%d（应为 0）\n" % bad)

    print("== 第二组：同一份稿子，三项要素开/关各排一遍，看变了什么")
    files = total = 0
    for name in sorted(os.listdir(样本)):
        if not name.lower().endswith(".docx") or name.startswith("~$"):
            continue
        off = run(name, cfg_with(False), tmp)
        on = run(name, cfg_with(True), tmp)
        d = diff(off, on)
        files += 1
        total += len(d)
        if d:
            keys = sorted(set(p.split("[")[0] for p, _a, _b in d))
            print("%-26s %d 处：%s" % (name, len(d), "、".join(keys)))
            for path, a, b in d[:3]:
                print("      %s：%r → %r" % (path, a, b))
        else:
            print("%-26s 无变化" % name)
    print("\n%d 份稿子，合计 %d 处字段差异" % (files, total))
    return 0


if __name__ == "__main__":
    sys.exit(main())
