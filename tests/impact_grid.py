# -*- coding: utf-8 -*-
"""文档网格的影响面：把 grid_lines 打开前后各拍一次快照，只列出真正变化的键。

同一个产物，唯一的变量是「每页行数」是否写入 docGrid。看它到底改了什么、
有没有碰到别的东西，比只看"有差异"有用。

跑法：cd 回归 && python impact_grid.py [每页行数，默认 22]
"""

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
基线 = os.path.join(HERE, "baseline")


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


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 22
    tmp = tempfile.mkdtemp(prefix="gw_grid_")
    hit_keys = {}
    files = 0
    total = 0
    for name in sorted(os.listdir(样本)):
        if not name.lower().endswith(".docx") or name.startswith("~$"):
            continue
        base_json = os.path.join(基线, os.path.splitext(name)[0] + ".json")
        if not os.path.exists(base_json):
            print("%-26s 无基线，跳过" % name)
            continue
        with open(base_json, "r", encoding="utf-8") as f:
            raw = json.load(f)
        old = raw.get("doc", raw)
        cfg = dict(E.PRESETS["gb9704"])
        cfg["grid_lines"] = n
        cfg["header"] = {"enabled": False}
        dst = os.path.join(tmp, name)
        E.format_docx(os.path.join(样本, name), dst, cfg,
                      fonts=E.installed_fonts(), log=lambda *a: None)
        new = S.snapshot(dst)
        d = diff(old, new)
        files += 1
        total += len(d)
        for path, a, b in d:
            key = path.split("[")[0]
            hit_keys.setdefault(key, []).append((name, a, b))
        if d:
            print("%-26s %d 处变化：%s" % (name, len(d), "、".join(sorted(set(p for p, _a, _b in d))[:4])))
        else:
            print("%-26s 无变化" % name)

    print("\n%d 份稿子，合计 %d 处字段差异" % (files, total))
    for key in sorted(hit_keys):
        rows = hit_keys[key]
        sample = rows[0]
        print("  %s：%d 处，例（%s）改前 %r → 改后 %r" % (key, len(rows), sample[0], sample[1], sample[2]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
