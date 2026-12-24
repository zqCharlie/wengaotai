# -*- coding: utf-8 -*-
"""作业领域服务：一个批次的唯一真相。

**为什么要重写**（报告 O09）：原来仓库里有三套互不相干的批次状态——
`main.py` 的 `_worker` + `self.files` + `self.q`、`ui/gw_job.py` 的
`new_job/run`、`infra/gw_journal.py` 的 JSONL。`gw_job` 写得挺好但**从未被
主程序 import**（"已写却休眠"），于是三套对"取消""失败""跳过"的理解各说各话，
重启后能不能接着排也全靠 journal 那句文案。

**现在只有一个真源**：本模块。它不 import Tk，界面只做适配。

设计要点
--------
1. **分层**：放在 `infra`（下层），因为 `doc/gw_engine` 要读它的状态枚举、
   界面层也要用；放 `ui` 会让 `doc` 反向依赖上层。
2. **落盘两件套**：`jobs/<job_id>/manifest.json` 是快照+汇总（人读、可追溯），
   `jobs/<job_id>/events.jsonl` 是追加事件流（崩溃后能看出卡在哪一步）。
   不再用「固定单文件 + 全批覆盖」的写法，两个批次交错也不会互相踩。
3. **指纹**：每项记 `src`/`dst` 的 size + mtime + sha256（sha 可按需关闭以省时）。
   `O14` 的续跑就靠它判断「完成项是否还作数」——源改了要重排，
   产物被删了要重跑，不能只看状态字段。
4. **取消不是失败**：`cancelled` 独立成一种状态，未完成项回 `pending`
   （供"继续未完成"重跑），不写进 failed 也不计进成功数。
5. **原子落盘**：manifest 与事件都走 `gw_atomic`，断电不会写出半个 JSON。
"""

import datetime
import hashlib
import json
import os
import random
import time

from wengao.infra import gw_atomic as ATOMIC
from wengao.infra import gw_naming as NAMING
from wengao.infra import gw_paths as P
from wengao.infra import gw_perf as PERF

# ---------------------------------------------------------------- 状态枚举
# 六个状态，界面只展示不判定；判定全在这里。
PENDING = "pending"
RUNNING = "running"
DONE = "done"
FAIL = "fail"
CANCELLED = "cancelled"
SKIPPED = "skipped"
MISSING = "missing"          # 源文件已不在（O14 续跑时才会出现）

ALL_STATES = (PENDING, RUNNING, DONE, FAIL, CANCELLED, SKIPPED, MISSING)
# 这些状态算「这一批有结局了」，不再需要用户处理
SETTLED = (DONE, SKIPPED, CANCELLED)
# 这些状态算「该重跑的」
NEEDS_RUN = (PENDING, FAIL, MISSING, RUNNING)

STATE_CN = {
    PENDING: "待排", RUNNING: "处理中", DONE: "已完成",
    FAIL: "失败", CANCELLED: "已取消", SKIPPED: "已跳过", MISSING: "源文件不在",
}

SCHEMA = "gw_job_v1"
MANIFEST = "manifest.json"
EVENTS = "events.jsonl"


def now():
    return datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")


def new_id():
    """时间戳 + 随机短码：同一秒里连开两批也不会撞 id。"""
    return "%s-%04x" % (time.strftime("%Y%m%d-%H%M%S"), random.getrandbits(16))


def _size_of(path):
    """文件字节数，取不到就 0。计时埋点只用它做「大稿/小稿」的粗分类。"""
    try:
        return os.path.getsize(path)
    except Exception:
        return 0


# ---------------------------------------------------------------- 指纹

def fingerprint(path, want_sha=True):
    """(size, mtime, sha256 前 16 位)；取不到时对应位为 None，绝不抛。

    mtime 用整数秒：不同文件系统的小数位精度不一样，比出假差异没意义。
    """
    info = {"size": None, "mtime": None, "sha256": None}
    try:
        st = os.stat(path)
        info["size"] = int(st.st_size)
        info["mtime"] = int(st.st_mtime)
    except OSError:
        return info
    if not want_sha:
        return info
    h = hashlib.sha256()
    try:
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        info["sha256"] = h.hexdigest()[:16]
    except OSError:
        pass
    return info


def same_fp(a, b, strict_sha=False):
    """两份指纹是否等价。sha 都有时优先比 sha（改名/mtime 变但内容没变也算没变）。"""
    if not a or not b:
        return False
    if a.get("sha256") and b.get("sha256"):
        return a["sha256"] == b["sha256"]
    if strict_sha:
        return False
    return a.get("size") == b.get("size") and a.get("mtime") == b.get("mtime")


# ---------------------------------------------------------------- 数据对象

class JobItem(object):
    """一条作业项。`dict` 兼容，界面可以当普通字典用。"""

    __slots__ = ("src", "dst", "status", "error", "code", "seconds",
                 "src_fp", "dst_fp", "check", "note", "started", "ended")

    def __init__(self, src, dst="", status=PENDING, error="", code="",
                 seconds=0.0, src_fp=None, dst_fp=None, check=None, note="",
                 started="", ended=""):
        self.src = src
        self.dst = dst
        self.status = status
        self.error = error
        self.code = code
        self.seconds = seconds
        self.src_fp = src_fp or {}
        self.dst_fp = dst_fp or {}
        self.check = check
        self.note = note
        self.started = started
        self.ended = ended

    # dict 协议：老代码（含界面）按 it["src"] 取值，不必全改
    _FIELDS = ("src", "dst", "status", "error", "code", "seconds",
               "src_fp", "dst_fp", "check", "note", "started", "ended")

    def __getitem__(self, k):
        if k in self._FIELDS:
            return getattr(self, k)
        raise KeyError(k)

    def __setitem__(self, k, v):
        if k not in self._FIELDS:
            raise KeyError(k)
        setattr(self, k, v)

    def get(self, k, default=None):
        try:
            return self[k]
        except KeyError:
            return default

    def __contains__(self, k):
        return k in self._FIELDS

    def update(self, **kw):
        for k, v in kw.items():
            self[k] = v

    def to_dict(self):
        return {k: getattr(self, k) for k in self._FIELDS}

    @classmethod
    def from_dict(cls, d):
        d = d or {}
        return cls(src=d.get("src", ""), dst=d.get("dst", ""),
                   status=d.get("status", PENDING), error=d.get("error", ""),
                   code=d.get("code", ""), seconds=float(d.get("seconds") or 0),
                   src_fp=d.get("src_fp") or {}, dst_fp=d.get("dst_fp") or {},
                   check=d.get("check"), note=d.get("note", ""),
                   started=d.get("started", ""), ended=d.get("ended", ""))

    @property
    def name(self):
        return os.path.basename(self.src or "")

    @property
    def status_cn(self):
        return STATE_CN.get(self.status, self.status)


class JobSpec(object):
    """开一批活要的全部输入。`cfg` 是成品参数字典（引擎认），不做深拷贝由调用方保证只读。"""

    def __init__(self, items, cfg=None, out_dir="", to_pdf=False, auto_check=False,
                 preset_key="gb9704", rule_hash="", app_version="",
                 overrides=None, name="", want_sha=True):
        self.items = list(items or [])
        self.cfg = cfg or {}
        self.out_dir = out_dir
        self.to_pdf = bool(to_pdf)
        self.auto_check = bool(auto_check)
        self.preset_key = preset_key
        self.rule_hash = rule_hash
        self.app_version = app_version
        self.overrides = overrides or {}
        self.name = name
        self.want_sha = bool(want_sha)


class Job(object):
    """一个批次的全部状态 + 落盘。构造后第一件事是 `save()`。

    `paths` 之外的一切都由 `JobSpec` 决定，`Job` 只管「现在到哪了」。
    """

    def __init__(self, spec, job_id=None, created=None, items=None,
                 events_path=None):
        self.id = job_id or new_id()
        self.spec = spec
        self.created = created or now()
        self.updated = self.created
        self.finished = ""
        self.items = items if items is not None else [
            JobItem(src=p, dst=self._dst_for(p)) for p in spec.items]
        self.dir = os.path.join(P.jobs_dir(), self.id)
        self.manifest_path = os.path.join(self.dir, MANIFEST)
        self.events_path = events_path or os.path.join(self.dir, EVENTS)
        self.stage = "created"
        self._event_seq = 0

    # ---- 路径
    def _dst_for(self, src):
        """预测成品落点。

        O10：名字走 `gw_naming`，**与引擎同一个函数**。以前这里自己拼
        `_排版.docx`，用户在设置里改了命名模板之后，清单里记的落点就指向一个
        永远不会出现的文件，续跑每次判「成品不在」，白排一遍。
        """
        folder = self.spec.out_dir or os.path.dirname(os.path.abspath(src or ""))
        return os.path.join(folder, NAMING.out_name(src, self.spec.cfg))

    # ---- 汇总
    def counts(self):
        out = {k: 0 for k in ALL_STATES}
        for it in self.items:
            out[it.status if it.status in out else FAIL] = \
                out.get(it.status if it.status in out else FAIL, 0) + 1
        return out

    def total(self):
        return len(self.items)

    def todo(self):
        """还需要跑的项（索引列表）。`done/skipped/cancelled` 不动。"""
        return [i for i, it in enumerate(self.items) if it.status in NEEDS_RUN]

    def failed(self):
        return [i for i, it in enumerate(self.items) if it.status == FAIL]

    def duration(self):
        try:
            a = datetime.datetime.strptime(self.created, "%Y-%m-%dT%H:%M:%S")
            b = (datetime.datetime.strptime(self.finished, "%Y-%m-%dT%H:%M:%S")
                 if self.finished else datetime.datetime.now())
            return max(0, int((b - a).total_seconds()))
        except Exception:
            return 0

    def summary_line(self):
        c = self.counts()
        bits = ["%d 份" % self.total()]
        for k in (DONE, FAIL, CANCELLED, SKIPPED, PENDING, MISSING):
            if c.get(k):
                bits.append("%s %d" % (STATE_CN[k], c[k]))
        if self.duration():
            bits.append("耗时 %ds" % self.duration())
        return "，".join(bits)

    # ---- 序列化
    def to_dict(self):
        c = self.counts()
        return {
            "schema": SCHEMA,
            "id": self.id,
            "created": self.created,
            "updated": self.updated,
            "finished": self.finished,
            "stage": self.stage,
            "name": self.spec.name,
            "environment": {
                "app_version": self.spec.app_version,
                "preset_key": self.spec.preset_key,
                "rule_hash": self.spec.rule_hash,
                "out_dir": self.spec.out_dir,
                "to_pdf": self.spec.to_pdf,
            },
            "summary": dict(c, total=self.total(), seconds=self.duration()),
            "items": [it.to_dict() for it in self.items],
        }

    @classmethod
    def from_dict(cls, d, spec=None):
        d = d or {}
        env = d.get("environment") or {}
        items = [JobItem.from_dict(x) for x in (d.get("items") or [])]
        spec = spec or JobSpec(
            items=[it.src for it in items],
            cfg={}, out_dir=env.get("out_dir", ""), to_pdf=env.get("to_pdf", False),
            preset_key=env.get("preset_key", "gb9704"),
            rule_hash=env.get("rule_hash", ""),
            app_version=env.get("app_version", ""), name=d.get("name", ""))
        job = cls(spec, job_id=d.get("id"), created=d.get("created"), items=items)
        job.updated = d.get("updated") or job.created
        job.finished = d.get("finished") or ""
        job.stage = d.get("stage") or "created"
        return job

    # ---- 落盘
    def save(self, event=None, **fields):
        """写 manifest（原子），可选追加一条事件。返回 manifest 路径。

        写盘失败**不再静默**：返回 None 并把原因留在 `self.last_error` 上，
        由调用方决定是提示还是记日志。旧实现 `except: pass`，
        结果「清单写了但其实没写」查都没法查。
        """
        self.updated = now()
        if fields:
            for k, v in fields.items():
                if hasattr(self, k):
                    setattr(self, k, v)
        payload = json.dumps(self.to_dict(), ensure_ascii=False, indent=1)
        self.last_error = ""
        try:
            os.makedirs(self.dir, exist_ok=True)
            ATOMIC.write_text(self.manifest_path, payload + "\n")
        except Exception as exc:                      # noqa: BLE001
            self.last_error = "%s: %s" % (type(exc).__name__, exc)
            return None
        if event:
            self.event(event)
        return self.manifest_path

    def event(self, kind, **fields):
        """追加一条事件（JSONL）。坏一行也只坏那一行，load 时跳过。"""
        row = {"t": now(), "seq": self._event_seq, "kind": kind, "job": self.id}
        self._event_seq += 1
        row.update(fields)
        try:
            os.makedirs(self.dir, exist_ok=True)
            with open(self.events_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
        except Exception:
            pass
        return row

    def events(self):
        out = []
        try:
            with open(self.events_path, encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        out.append(json.loads(line))
                    except Exception:
                        continue
        except OSError:
            pass
        return out


# ---------------------------------------------------------------- 存取

def jobs_root():
    return P.jobs_dir()


def find_manifest(job_id):
    """兼容两种布局：新布局 `jobs/<id>/manifest.json`，旧布局 `jobs/<id>.json`。"""
    new = os.path.join(jobs_root(), job_id, MANIFEST)
    if os.path.isfile(new):
        return new
    old = os.path.join(jobs_root(), job_id + ".json")
    if os.path.isfile(old):
        return old
    return None


def load(job_id, spec=None):
    """读一个作业；找不到返回 None。旧格式（顶层 items，无 schema）也能读。"""
    path = find_manifest(job_id)
    if not path:
        return None
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
    except Exception:
        return None
    if not isinstance(d, dict):
        return None
    if not d.get("schema"):
        # 旧格式：{id, 标准, created, items:[{src,dst,status,error}]}
        d.setdefault("id", job_id)
        d.setdefault("name", d.get("标准") or "")
        d["environment"] = {"preset_key": d.get("标准") or "gb9704"}
    job = Job.from_dict(d, spec=spec)
    if path.endswith(".json") and os.path.basename(os.path.dirname(path)) != job_id:
        job.dir = os.path.dirname(path)                # 旧布局：目录就是 jobs/
        job.manifest_path = path
        job.events_path = os.path.join(job.dir, job_id + ".jsonl")
    return job


def list_jobs(limit=None):
    """全部作业 id，新的在前。旧布局的 `<id>.json` 与新布局目录都收。"""
    root = jobs_root()
    ids = []
    try:
        names = os.listdir(root)
    except OSError:
        return []
    for name in names:
        p = os.path.join(root, name)
        if os.path.isdir(p) and os.path.isfile(os.path.join(p, MANIFEST)):
            ids.append(name)
        elif name.endswith(".json") and not name.startswith("."):
            # 旧布局；跳过 .文稿台-批次.jsonl 之类
            ids.append(name[:-5])
    ids.sort(reverse=True)
    return ids[:limit] if limit else ids


def recent_jobs(limit=10):
    """给任务中心用：[(job, 摘要行)]，按 created 倒序，坏文件跳过。"""
    out = []
    for jid in list_jobs(limit=limit * 3):
        job = load(jid)
        if job is None:
            continue
        out.append(job)
        if len(out) >= limit:
            break
    out.sort(key=lambda j: j.created or "", reverse=True)
    return out


def unsettled_jobs():
    """未收尾的作业（有 pending/running/fail/missing 且没标 finished）。

    O14 启动时用它给「发现未完成批次」的提示。**只找不跑**：
    自动开始执行是另一回事，必须用户点。
    """
    out = []
    for jid in list_jobs(limit=60):
        job = load(jid)
        if job is None or job.finished:
            continue
        c = job.counts()
        if c.get(PENDING) or c.get(RUNNING) or c.get(FAIL) or c.get(MISSING):
            out.append(job)
    return out


# ---------------------------------------------------------------- 续跑判定

def resume_plan(job, want_sha=True):
    """续跑前逐项核验，返回 [(index, 动作, 原因)]。

    动作只有三种：
      - `skip`：状态 done 且**源未变、产物仍在且完整**——可以不重跑；
      - `run` ：要重跑（含源已改、产物被删/被改、原状态就是 pending/fail）；
      - `missing`：源文件已经不在了，用户得自己处理（不自动删记录）。

    这条是 O14 的核心：老实现只看「状态 done 且 dst 存在」，
    于是「改了源稿再继续」会错误跳过，用户以为重排了其实还是旧的。
    """
    plan = []
    for i, it in enumerate(job.items):
        if it.status in (SKIPPED, CANCELLED):
            plan.append((i, "run", "上次没跑完（%s）" % it.status_cn))
            continue
        if it.status != DONE:
            if not os.path.exists(it.src):
                plan.append((i, "missing", "源文件不在了"))
            else:
                plan.append((i, "run", "上次状态：%s" % it.status_cn))
            continue
        # done 项：三重核验
        if not os.path.exists(it.src):
            plan.append((i, "missing", "源文件不在了"))
            continue
        if not it.dst or not os.path.exists(it.dst):
            plan.append((i, "run", "成品不在了"))
            continue
        now_src = fingerprint(it.src, want_sha)
        if it.src_fp and not same_fp(now_src, it.src_fp):
            plan.append((i, "run", "源稿改过了"))
            continue
        now_dst = fingerprint(it.dst, want_sha)
        if it.dst_fp and not same_fp(now_dst, it.dst_fp):
            plan.append((i, "run", "成品被改过或损坏了"))
            continue
        plan.append((i, "skip", "已完成且源稿与成品都没动"))
    return plan


def mark_missing(job, plan=None):
    """把 `missing` 的项状态改掉（供界面明确显示，不静默跳过）。"""
    plan = plan if plan is not None else resume_plan(job)
    changed = 0
    for i, action, _why in plan:
        if action == "missing":
            job.items[i].status = MISSING
            job.items[i].error = "源文件不在了"
            changed += 1
    if changed:
        job.save(event="missing", n=changed)
    return changed


# ---------------------------------------------------------------- 执行

class Cancelled(Exception):
    """用户取消（与引擎的 `E.Cancelled` 区分：这里指「批次层面停下」）。"""


class JobRunner(object):
    """跑一个 `Job`。不依赖 Tk：事件通过 `on_event(kind, payload)` 回抛。

    `should_stop` 可以是可调用对象（真值即停），也可以是 `threading.Event`。
    停的时候：正在跑的那项回 `pending`（成品若已完整写出仍保留），
    后面没开始的保持 `pending`，整批标 `cancelled`——**不记失败**。

    参数
    ----
    process  : 可替换的执行函数，签名 `(src, out_dir, cfg, fonts, to_pdf, log,
               overrides, should_stop) -> (dst, pdf)`。默认走 `E.process_file`；
               测试注入假函数就不用起 Word。
    check    : 可替换的校验函数，`(dst, cfg, preset_key, pdf, log) -> Report`。
    """

    def __init__(self, job, process=None, check=None, on_event=None,
                 should_stop=None, log=None, fonts=None, want_sha=None,
                 timeout=None):
        self.job = job
        self._process = process
        self._check = check
        self.on_event = on_event or (lambda kind, payload: None)
        self.should_stop = should_stop or (lambda: False)
        self.log = log or (lambda msg: None)
        self.fonts = fonts
        self.want_sha = job.spec.want_sha if want_sha is None else bool(want_sha)
        self.timeout = timeout                  # 单份文件的软超时（秒），None 不限

    # ---- 停止判定
    def _stopping(self):
        s = self.should_stop
        if s is None:
            return False
        if callable(s):
            try:
                return bool(s())
            except Exception:
                return False
        return bool(getattr(s, "is_set", lambda: False)())

    def _emit(self, kind, **payload):
        try:
            self.on_event(kind, payload)
        except Exception:
            pass

    def _load_engine(self):
        if self._process is not None:
            return self._process
        from wengao.doc import gw_engine as E
        return E.process_file

    def _cancel_exc(self):
        from wengao.doc import gw_engine as E
        return E.Cancelled

    def run(self, only=None, resume=True):
        """跑一批。`only` 指定索引子集（重试失败项用）；`resume` 为真时按核验跳过。

        返回汇总 dict：`{"done","fail","cancelled","skipped","missing","total",
        "seconds"}`。
        """
        job = self.job
        process = self._load_engine()
        canceled_exc = self._cancel_exc()
        cfg = job.spec.cfg or {}
        out_dir_default = job.spec.out_dir or ""

        plan = {}
        if resume:
            for i, action, why in resume_plan(job, self.want_sha):
                plan[i] = (action, why)
        targets = list(only) if only is not None else list(range(job.total()))

        job.stage = "running"
        job.finished = ""
        job.save(event="start", n=len(targets), only=only is not None)
        self._emit("start", total=len(targets), job=job)

        started_at = time.time()
        stopped = False
        for pos, i in enumerate(targets):
            if self._stopping():
                stopped = True
                # 后面还没开始的保持 pending；已完成的绝不能回退成 pending，
                # 否则「取消」会把已经排好的成果标成没跑（用户会以为白跑了）。
                for j in targets[pos:]:
                    if job.items[j].status == RUNNING:
                        job.items[j].status = PENDING
                job.save(event="stop", at=i)
                self._emit("stop", at=i)
                break
            it = job.items[i]
            action, why = plan.get(i, ("run", ""))
            if action == "skip":
                it.status = DONE
                it.note = why
                job.save(event="skip", i=i, why=why)
                self._emit("skip", i=i, why=why)
                continue
            if action == "missing":
                it.status = MISSING
                it.error = "源文件不在了"
                job.save(event="missing", i=i, src=it.src)
                self._emit("missing", i=i, src=it.src)
                continue

            it.status = RUNNING
            it.started = now()
            it.error = ""
            it.code = ""
            it.src_fp = fingerprint(it.src, self.want_sha)
            job.stage = "run:%d" % i
            job.save(event="item_start", i=i, src=it.src)
            self._emit("item_start", i=i, src=it.src, pos=pos, total=len(targets))

            t0 = time.time()
            try:
                got = self._run_one(process, it, cfg, out_dir_default, canceled_exc,
                                    pos, len(targets))
                dst, pdf = got[0], got[1] if len(got) > 1 else None
                it.dst = dst or it.dst
                it.dst_fp = fingerprint(it.dst, self.want_sha) if it.dst else {}
                it.status = DONE
                it.seconds = round(time.time() - t0, 2)
                it.ended = now()
                job.save(event="item_done", i=i, dst=it.dst, s=it.seconds)
                self._emit("item_done", i=i, dst=it.dst, pdf=pdf, pos=pos,
                           total=len(targets))
                if job.spec.auto_check and self._check is not None:
                    self._do_check(i, cfg, pdf)
            except canceled_exc as exc:
                it.status = PENDING
                it.error = "已取消：%s" % exc
                it.seconds = round(time.time() - t0, 2)
                it.ended = now()
                job.save(event="item_cancel", i=i)
                self._emit("item_cancel", i=i, why=str(exc))
                stopped = True
                for j in targets[pos + 1:]:
                    if job.items[j].status == RUNNING:
                        job.items[j].status = PENDING
                job.save(event="stop", at=i)
                break
            except Exception as exc:                    # noqa: BLE001
                code = getattr(exc, "code", "UNKNOWN")
                it.status = FAIL
                it.code = code
                it.error = getattr(exc, "message", "") or str(exc)
                it.seconds = round(time.time() - t0, 2)
                it.ended = now()
                job.save(event="item_fail", i=i, code=code, err=it.error)
                self._emit("item_fail", i=i, code=code, msg=it.error,
                           hint=getattr(exc, "hint", ""), pos=pos, total=len(targets))
                continue
            self._emit("progress", done=self._done_count(), total=len(targets), pos=pos)

        c = job.counts()
        if stopped:
            job.finished = now()
            job.stage = "cancelled"
            job.save(event="cancelled")
        else:
            job.finished = now()
            job.stage = "done" if not c.get(FAIL) else "done_with_failures"
            job.save(event="finish")
        seconds = round(time.time() - started_at, 2)
        summary = {
            "done": c.get(DONE, 0), "fail": c.get(FAIL, 0),
            "cancelled": 1 if stopped else 0,
            "skipped": c.get(SKIPPED, 0), "missing": c.get(MISSING, 0),
            "pending": c.get(PENDING, 0), "total": job.total(), "seconds": seconds,
        }
        self._emit("finish", job=job, summary=summary, stopped=stopped)
        return summary

    def _run_one(self, process, it, cfg, out_dir_default, canceled_exc, pos, total):
        out_dir = out_dir_default or os.path.dirname(os.path.abspath(it.src))
        ov = (self.job.spec.overrides or {}).get(it.src)
        # O19：给每一次排版计时。这里是最合适的埋点——它是排版唯一的执行入口，
        # 界面直跑、任务中心重试、CLI 续跑都从这里过，一处接入三处都有数。
        # 只记耗时与字节数，**不记文件名之外的东西**（路径里常带客户名）。
        with PERF.span("排版", size=_size_of(it.src)):
            return process(it.src, out_dir, cfg, self.fonts, self.job.spec.to_pdf,
                           self._mk_log(pos, total), ov, self._stopping)

    def _mk_log(self, pos, total):
        def _log(msg):
            text = str(msg).strip()
            if text:
                self.log(text)
                self._emit("log", i=pos, msg=text)
        return _log

    def _done_count(self):
        return self.job.counts().get(DONE, 0)

    def _do_check(self, i, cfg, pdf):
        it = self.job.items[i]
        try:
            fn = self._check
            # O19：校验也计时。校验慢是「点了没反应」最常见的来源（要读整份 docx），
            # 但以前只有总耗时，看不出是排版慢还是校验慢。
            with PERF.span("校验", size=_size_of(it.dst)):
                rep = fn(it.dst, cfg=cfg, preset_key=self.job.spec.preset_key,
                         pdf=pdf, log=self._mk_log(i, self.job.total()))
            if rep is not None:
                it.check = {"verdict": getattr(rep, "verdict", ""),
                            "err": rep.count("ERR") if hasattr(rep, "count") else None}
                self.job.save(event="checked", i=i, verdict=it.check.get("verdict"))
                self._emit("checked", i=i, report=rep)
        except Exception as exc:                       # noqa: BLE001
            self._emit("log", i=i, msg="校验失败：%s" % exc)


# ---------------------------------------------------------------- 历史维护

def cleanup_jobs(keep_days=0, keep_ids=None):
    """清作业记录（**不删成品**）。`keep_ids` 里的永不删。

    返回 {"removed": [...], "errors": [...]}。只删 `jobs/<id>/` 目录与
    旧布局的 `<id>.json`；`.文稿台-批次.jsonl` 不在此列（那是旧版遗留的单文件流）。
    """
    keep_ids = set(keep_ids or ())
    gone, errors = [], []
    cutoff = time.time() - keep_days * 86400 if keep_days else None
    root = jobs_root()
    try:
        names = os.listdir(root)
    except OSError:
        return {"removed": gone, "errors": errors}
    for name in names:
        p = os.path.join(root, name)
        jid = name if os.path.isdir(p) else (name[:-5] if name.endswith(".json") else "")
        if not jid or jid in keep_ids or name.startswith("."):
            continue
        if not (os.path.isdir(p) or name.endswith(".json")):
            continue
        if cutoff is not None:
            try:
                if os.path.getmtime(p) > cutoff:
                    continue
            except OSError:
                pass
        try:
            if os.path.isdir(p):
                import shutil as _sh
                _sh.rmtree(p)
            else:
                os.remove(p)
            gone.append(jid)
        except OSError as exc:
            errors.append("%s: %s" % (jid, exc))
    return {"removed": gone, "errors": errors}


def export_report(job, fmt="json", path=None):
    """作业报告：json / csv / md。与 `check_report_v1` 风格保持一致（字段显式）。"""
    fmt = (fmt or "json").lower()
    rows = []
    for it in job.items:
        rows.append({
            "src": it.src, "name": it.name, "dst": it.dst,
            "status": it.status, "status_cn": it.status_cn,
            "seconds": it.seconds, "code": it.code, "error": it.error,
            "verdict": (it.check or {}).get("verdict", "") if it.check else "",
        })
    if fmt == "json":
        payload = {"schema": SCHEMA, "id": job.id, "created": job.created,
                   "finished": job.finished, "environment": job.to_dict()["environment"],
                   "summary": job.to_dict()["summary"], "items": rows}
        text = json.dumps(payload, ensure_ascii=False, indent=1)
    elif fmt == "csv":
        head = ["文件名", "状态", "耗时(秒)", "错误码", "错误说明", "校验结论", "源文件", "成品"]
        lines = [",".join(head)]
        for r in rows:
            cells = [r["name"], r["status_cn"], "%g" % (r["seconds"] or 0),
                     r["code"], (r["error"] or ""), r["verdict"], r["src"], r["dst"]]
            lines.append(",".join('"%s"' % str(c).replace('"', '""') for c in cells))
        text = "\n".join(lines) + "\n"
    else:
        lines = ["# 作业报告 %s" % job.id, "",
                 "- 创建：%s" % job.created,
                 "- 结束：%s" % (job.finished or "（未收尾）"),
                 "- 汇总：%s" % job.summary_line(),
                 "- 标准：%s  规则指纹：%s" % (job.spec.preset_key or "-",
                                        job.spec.rule_hash or "-"), "",
                 "| 文件 | 状态 | 耗时 | 错误 | 校验 |", "|---|---|---|---|---|"]
        for r in rows:
            lines.append("| %s | %s | %ss | %s | %s |" % (
                r["name"], r["status_cn"], "%g" % (r["seconds"] or 0),
                (r["error"] or "").replace("|", "\\|"),
                r["verdict"] or "-"))
        text = "\n".join(lines) + "\n"
    if not path:
        return text
    ATOMIC.write_text(path, text)
    return path
