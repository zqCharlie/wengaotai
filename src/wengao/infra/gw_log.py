# -*- coding: utf-8 -*-
"""结构化日志 + 一键诊断包。

机关环境不让装远程工具，出问题只能靠用户把"诊断包"发回来。所以：
- 日志一律 JSONL（时间/模块/级别/事件/关键参数），人能读、脚本也能读；
- 按天一个文件，保留 7 天，第 8 天自动删（不许无限长）；
- 诊断包 = 日志 + 当前规则副本 + 环境信息 + 最近 3 次产物的 XML 摘要，一个 zip。
"""

import json
import os
import platform
import time
import zipfile

from wengao.infra import gw_paths as P

KEEP_DAYS = 7


def _root():
    """日志目录（gw_paths 统一解析，落在 EXE 旁 data/logs）"""
    return P.logs_dir()


def _today():
    return time.strftime("%Y%m%d")


def log(event, module="app", level="info", **kw):
    """写一条结构化日志；失败绝不能影响排版主流程"""
    try:
        os.makedirs(_root(), exist_ok=True)
        rec = {"t": time.strftime("%Y-%m-%dT%H:%M:%S"), "lv": level,
               "m": module, "e": event}
        rec.update({k: (str(v)[:300] if not isinstance(v, (int, float, bool)) else v)
                    for k, v in kw.items()})
        with open(os.path.join(_root(), "%s.jsonl" % _today()), "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        return rec
    except Exception:
        return None


def rotate(keep=KEEP_DAYS):
    """删掉超过 keep 天的日志文件"""
    if not os.path.isdir(_root()):
        return []
    cut = time.time() - keep * 86400
    gone = []
    for f in os.listdir(_root()):
        p = os.path.join(_root(), f)
        if f.endswith(".jsonl") and os.path.getmtime(p) < cut:
            try:
                os.remove(p)
                gone.append(f)
            except Exception:
                pass
    return gone


def env_info():
    return {
        "python": platform.python_version(),
        "os": "%s %s" % (platform.system(), platform.release()),
        "machine": platform.machine(),
        "frozen": bool(getattr(__import__("sys"), "frozen", False)),
        "tk": _tk_version(),
        "time": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }


def _tk_version():
    try:
        import tkinter
        return str(tkinter.TkVersion)
    except Exception:
        return "n/a"


def diag_package(out_zip, rules_path=None, artifacts=(), extra=None):
    """打包诊断包：日志 + 规则副本 + 环境 + 最近产物 XML 摘要"""
    os.makedirs(os.path.dirname(os.path.abspath(out_zip)) or ".", exist_ok=True)
    logs = sorted([os.path.join(_root(), f) for f in os.listdir(_root()) if f.endswith(".jsonl")])[-7:] \
        if os.path.isdir(_root()) else []
    with zipfile.ZipFile(out_zip, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("env.json", json.dumps(env_info(), ensure_ascii=False, indent=1))
        for p in logs:
            z.write(p, "logs/" + os.path.basename(p))
        if rules_path and os.path.exists(rules_path):
            z.write(rules_path, "rules/" + os.path.basename(rules_path))
        for a in list(artifacts)[-3:]:
            if not os.path.exists(a):
                continue
            try:
                with zipfile.ZipFile(a) as src_zip:
                    xml = src_zip.read("word/document.xml").decode("utf-8", "ignore")
                z.writestr("产物/%s.xml摘要" % os.path.basename(a),
                           xml[:20000] + "\n<!-- 截断：仅前 20000 字符 -->")
            except Exception as exc:
                z.writestr("产物/%s.错误.txt" % os.path.basename(a), str(exc))
        if extra:
            z.writestr("extra.json", json.dumps(extra, ensure_ascii=False, indent=1))
    return out_zip
