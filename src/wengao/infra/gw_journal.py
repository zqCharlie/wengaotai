# -*- coding: utf-8 -*-
"""批次清单（journal）：崩了、断电了、点错了，重开还能接着排。

设计三条：
1. 只追加不改写：每处理完一个文件往 `<清单文件>` 追加一行，写坏也只是最后一行。
   （迭代17 起 GUI 默认写到 `<data>/jobs/.文稿台-批次.jsonl`，不再落到源文件目录；
   自定义输出目录时也统一放数据目录，源文件旁边不再出现清单。）
2. 以"产物还在不在"为准：清单说完成、文件却被删了，仍然重排（产物是事实，清单是线索）。
3. 取消不是失败：取消的点记 `cancelled`，重开时当"待排"处理。

对外只有四个函数：`path_for / load / record / pending`。
"""

import datetime
import json
import os

NAME = ".文稿台-批次.jsonl"


def path_for(out_dir):
    return os.path.join(out_dir, NAME)


def _now():
    return datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")


def record(journal_path, src, state, dst="", note=""):
    """追加一条状态。state: start / done / fail / cancelled"""
    row = {"t": _now(), "src": os.path.abspath(src), "state": state,
           "dst": os.path.abspath(dst) if dst else "", "note": note[:300]}
    try:
        os.makedirs(os.path.dirname(journal_path), exist_ok=True)
        with open(journal_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    except Exception:
        pass                      # 清单写不进去不能拖垮排版
    return row


def load(journal_path):
    """读成 {源文件绝对路径: 最后一次状态行}；坏行跳过，不中断"""
    out = {}
    if not os.path.exists(journal_path):
        return out
    with open(journal_path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
                out[row["src"]] = row
            except Exception:
                continue
    return out


def pending(journal_path, files):
    """给一批文件，返回 (可直接跳过 [(path, dst)], 仍需处理 [path])"""
    state = load(journal_path)
    skip, todo = [], []
    for p in files:
        ap = os.path.abspath(p)
        row = state.get(ap)
        if row and row["state"] == "done" and row["dst"] and os.path.exists(row["dst"]):
            skip.append((p, row["dst"]))
        else:
            todo.append(p)
    return skip, todo


def summary(journal_path):
    """给人看的一句话：上次共 X 个，完成 Y，失败 Z，中断未收尾 W"""
    state = load(journal_path)
    if not state:
        return ""
    cnt = {"done": 0, "fail": 0, "start": 0, "cancelled": 0}
    for row in state.values():
        cnt[row.get("state", "start")] = cnt.get(row.get("state", "start"), 0) + 1
    return ("上次批次：共 %d 个，完成 %d，失败 %d，未收尾 %d，取消 %d"
            % (len(state), cnt["done"], cnt["fail"], cnt["start"], cnt["cancelled"]))


if __name__ == "__main__":
    import sys
    jp = sys.argv[1] if len(sys.argv) > 1 else path_for(os.getcwd())
    print(summary(jp) or "没有批次清单：%s" % jp)
