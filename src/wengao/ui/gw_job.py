# -*- coding: utf-8 -*-
"""批处理作业与崩溃恢复：断了能续，取消能立刻停。

三件事：
1. 每批生成一个作业清单（`~/.gongwenstudio/jobs/<id>.json`），逐条落盘状态；
2. 重开软件读清单，只跑 pending / failed，不用整批重来；
3. `取消` 变成引擎检查点（`should_stop` 回调），不再"点了等当前文件跑完"。
"""

import json
import os
import shutil
import time

from wengao.doc import gw_engine as E
from wengao.infra import gw_log as LOG
from wengao.infra import gw_paths as P

TMP_PREFIX = "gongwen-"


def JOBS():
    """作业清单目录（gw_paths 统一解析）。旧代码里的 JOBS 常量改成同名函数。"""
    return P.jobs_dir()


def _dir():
    d = JOBS()
    os.makedirs(d, exist_ok=True)
    return d


def new_job(paths, cfg_name="gb9704", outdir=None):
    jid = time.strftime("%Y%m%d-%H%M%S")
    if outdir:
        os.makedirs(outdir, exist_ok=True)
    items = []
    for p in paths:
        base = os.path.splitext(os.path.basename(p))[0]
        out = os.path.join(outdir or os.path.dirname(p), base + "_排版.docx")
        items.append({"src": p, "dst": out, "status": "pending", "error": ""})
    job = {"id": jid, "标准": cfg_name, "created": time.strftime("%Y-%m-%dT%H:%M:%S"),
           "items": items}
    _save(job)
    LOG.log("作业创建", "job", id=jid, n=len(items))
    return job


def _save(job):
    with open(os.path.join(_dir(), job["id"] + ".json"), "w", encoding="utf-8") as f:
        json.dump(job, f, ensure_ascii=False, indent=1)


def load(jid):
    with open(os.path.join(_dir(), jid + ".json"), encoding="utf-8") as f:
        return json.load(f)


def list_jobs():
    return sorted(f[:-5] for f in os.listdir(_dir()) if f.endswith(".json"))


def run(job, cfg, fonts=None, should_stop=None, log=print, only_unfinished=True):
    """跑作业：逐条更新状态；取消后已完成的保留，未完成的留 pending"""
    stopped = False
    for it in job["items"]:
        if only_unfinished and it["status"] == "done":
            continue
        if should_stop is not None and should_stop():
            stopped = True
            break
        it["status"] = "running"
        _save(job)
        try:
            E.format_docx(it["src"], it["dst"], cfg, fonts=fonts, log=log,
                          should_stop=should_stop)
            it["status"] = "done"
            it["error"] = ""
            LOG.log("单篇完成", "job", id=job["id"], src=it["src"])
        except E.Cancelled as exc:
            it["status"] = "pending"
            it["error"] = "用户取消：%s" % exc
            stopped = True
            _save(job)
            break
        except Exception as exc:
            it["status"] = "failed"
            it["error"] = "%s: %s" % (type(exc).__name__, exc)
            LOG.log("单篇失败", "job", level="error", src=it["src"], err=str(exc))
        _save(job)
    summary = {k: sum(1 for i in job["items"] if i["status"] == k)
               for k in ("done", "failed", "pending", "running")}
    summary["cancelled"] = stopped
    LOG.log("作业结束", "job", id=job["id"], **summary)
    return summary


def cleanup_temp(days=1):
    """启动清理：删掉上次崩溃留下的临时目录（默认 1 天前的）"""
    tmp = os.environ.get("TEMP") or os.environ.get("TMPDIR") or "/tmp"
    cut = time.time() - days * 86400
    gone = []
    try:
        for name in os.listdir(tmp):
            p = os.path.join(tmp, name)
            if name.startswith(TMP_PREFIX) and os.path.isdir(p) and os.path.getmtime(p) < cut:
                shutil.rmtree(p, ignore_errors=True)
                gone.append(name)
    except Exception:
        pass
    if gone:
        LOG.log("清理临时目录", "job", n=len(gone))
    return gone
