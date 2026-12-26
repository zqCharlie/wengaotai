"""界面几何回归：全部主题下所有控件的位置尺寸必须一模一样。

只比几何（x/y/宽/高），不比颜色——主题该换的只有颜色和材质，
一旦几何有差，说明「只换颜色」这个承诺破了。

被两条路调用，逻辑只有这一份：
- `文稿台.exe --ui-geometry`：机器上没装 Python 也能跑（REQ-21 要的就是这条）；
- `tests/ui_geometry.py`：开发机上直接跑源码。

采集期间把 `main.SETTINGS_FILE` 临时指到空文件，用户的 settings.json 一个字都不动；
「最近文件」也清成固定空态，否则每行的宽度会随文件名变化，天天报假差异。
"""
import datetime
import json
import os
import re
import shutil
import time
import sys
import tempfile
from wengao.infra import gw_paths as P
import tkinter as tk

THEME_FALLBACK = [("gbold", "公文红调"), ("xuan", "宣纸文书"),
                  ("dark", "深色空间"), ("auto", "跟随系统")]


def _project_root():
    """项目根（开发态）。交给 gw_paths.app_dir() 判，避免各处自己数目录层级。"""
    try:
        return P.app_dir()
    except Exception:
        here = os.path.dirname(os.path.abspath(__file__))
        return os.path.dirname(here)


# 字体状态也影响布局：装齐了标准字体的机器顶部没有那条黄条，少四个控件。
# 几何回归比的是「同一台机器上换主题会不会动布局」，不是「两台机器的字体一样」，
# 所以采集时把字体报告钉成固定的一份（缺 3 款，黄条在），谁的机器都跑得出同一份快照。
FIXED_FONT_ROWS = [
    {"label": "正文", "key": "font_body", "want": "仿宋_GB2312", "got": "仿宋",
     "state": "near", "ok": False},
    {"label": "标题", "key": "font_title", "want": "方正小标宋简体", "got": "宋体",
     "state": "miss", "ok": False},
    {"label": "一级标题", "key": "font_h1", "want": "黑体", "got": "黑体",
     "state": "ok", "ok": True},
    {"label": "二级标题", "key": "font_h2", "want": "楷体_GB2312", "got": "楷体",
     "state": "near", "ok": False},
    {"label": "页码", "key": "font_pagenum", "want": "宋体", "got": "宋体",
     "state": "ok", "ok": True},
]


def theme_keys(main_mod):
    order = getattr(main_mod, "THEME_ORDER", None) or THEME_FALLBACK
    return [k for k, _ in order]


def scan(widget, prefix, depth=0):
    """按控件路径收集几何；不进子窗口，深度封顶防意外循环

    路径里的类名优先取 `geom_class`：控件可以用它声明「几何身份」。
    换实现但版位不变的控件（比如把符号 Label 换成同尺寸的自绘按钮）
    靠这个沿用原来的路径，否则类名一改，基线里这一格与后面同级的编号
    全会错位，读起来像布局动了、其实一寸没动。
    """
    out = {}
    for child in widget.winfo_children():
        cls = getattr(child, "geom_class", None) or child.winfo_class()
        path = prefix + "/" + cls + "#" + str(len(out))
        try:
            out[path] = {"xywh": [child.winfo_x(), child.winfo_y(),
                                  child.winfo_width(), child.winfo_height()],
                         "req": [child.winfo_reqwidth(), child.winfo_reqheight()]}
        except Exception:
            continue
        if depth < 14:
            out.update(scan(child, path, depth + 1))
    return out


def collect(main_mod, log=print):
    """逐套主题各扫一遍，返回 {主题: {路径: 几何}}。用户的设置文件不动。"""
    keys = theme_keys(main_mod)
    # main.SETTINGS_FILE 已改成 _settings_file() 惰性函数（gw_paths），这里整体换到临时盒
    old_settings_fn = getattr(main_mod, "_settings_file", None)
    old_dir_fn = getattr(main_mod, "_settings_dir", None)
    old_report = getattr(main_mod, "font_report", None)
    box = tempfile.mkdtemp(prefix="gwgeo_", dir=P.temp_dir())
    _tmp_settings = os.path.join(box, "settings.json")
    main_mod._settings_file = lambda: _tmp_settings
    main_mod._settings_dir = lambda: box
    # 采集期间关掉启动弹手册 / 自动更新定时器，别让弹窗和后台线程掺进布局
    old_flags = {}
    for _flag in ("DISABLE_MANUAL_AUTO", "DISABLE_UPDATE"):
        old_flags[_flag] = getattr(main_mod, _flag, None)
        try:
            setattr(main_mod, _flag, True)
        except Exception:
            pass
    with open(_tmp_settings, "w", encoding="utf-8") as f:
        f.write("{}")
    # 字体状态钉死：否则装了标准字体的机器顶部少一条黄条，跟基线比就全是假差异
    main_mod.font_report = lambda key=None: [dict(r) for r in FIXED_FONT_ROWS]
    root = tk.Tk()
    # 必须让窗口真的显示（不能 withdraw）：未映射的窗口里 Tk 不做 pack 布局，
    # 换皮重建后的子控件会一直停在 1×1，测出来是假差异。
    try:
        app = main_mod.App(root)
        try:
            app.recent = []          # 用户数据，清成固定空态
            app._refresh_rows()
        except Exception:
            pass
        root.update_idletasks()
        root.update()

        def settle(seconds=0.16):
            """等换皮重建的收尾定时器跑完再量：_rebuild 会先销毁旧控件（Tk 此刻
            把窗口临时缩到 918），再在 after(30) 里贴回原几何 943；不等就会
            量到过渡态，同一套基线在源码与 EXE 之间时而过时而不合。"""
            end = time.time() + seconds
            while time.time() < end:
                root.update_idletasks()
                root.update()
                time.sleep(0.02)

        result = {}
        for key in keys:
            app.theme_key = "__switch__"
            app.set_theme(key)
            settle()
            geo = scan(root, "root")
            geo["@窗口"] = {"xywh": [root.winfo_width(), root.winfo_height(), 0, 0],
                            "req": [root.winfo_reqwidth(), root.winfo_reqheight()]}
            result[key] = geo
        return result
    finally:
        try:
            root.destroy()
        except Exception:
            pass
        if old_settings_fn is not None:
            main_mod._settings_file = old_settings_fn
        if old_dir_fn is not None:
            main_mod._settings_dir = old_dir_fn
        if old_report is not None:
            main_mod.font_report = old_report
        for _flag, _old in old_flags.items():
            if _old is not None:
                try:
                    setattr(main_mod, _flag, _old)
                except Exception:
                    pass
        shutil.rmtree(box, ignore_errors=True)


def load_baseline(path, theme_keys_list):
    """读基线，兼容两种格式；返回 (geo 字典, 错误原因)。

    - 单主题基线（`--force-baseline` 写出）：`{"geo": {"<控件路径>": {"xywh": [...]}}}`；
    - 多主题快照（`--dump` 写出）：`{"geo": {"<主题>": {"<控件路径>": {...}}}}`。

    R14：原来是 `json.load(f)["geo"]` 直接当单主题用。拿 `--dump` 的完整快照当
    `--baseline` 时，第一层键是主题名，`compare()` 里 `base[k]["xywh"]` 立刻
    KeyError；命令行版本连堆栈带崩，窗口版更糟——弹「Unhandled exception」
    把界面堵死。现在识别格式并在缺 xywh 时给出可照着做的原因。
    """
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = json.load(f)
    except (OSError, ValueError) as exc:
        return None, "读不动或不是合法 JSON：%s" % exc
    if not isinstance(raw, dict):
        return None, "最外层应该是 JSON 对象"
    geo = raw.get("geo")
    if not isinstance(geo, dict) or not geo:
        return None, "缺少 geo 段（既不是单主题基线也不是多主题快照）"

    # 判定是不是多主题快照：值是 dict，且其下再一层是带 xywh 的控件表
    sample_key = next(iter(geo))
    sample = geo[sample_key]
    if isinstance(sample, dict) and "xywh" not in sample:
        # 多主题：优先取当前第一个主题，其次任意一个含 xywh 的
        for want in list(theme_keys_list or []) + list(geo):
            sub = geo.get(want)
            if isinstance(sub, dict) and sub and all(
                    isinstance(v, dict) and "xywh" in v for v in sub.values()):
                return sub, ""
        return None, "看起来是多主题快照，但没有任何一个主题的控件带 xywh"

    if not all(isinstance(v, dict) and "xywh" in v for v in geo.values()):
        return None, "控件条目应为 {\"xywh\": [...]} 形式，有条目缺少 xywh"
    return geo, ""


def default_baseline():
    """找几何基线，三处依次看：

    1. exe 旁边（或项目根）的 `tests/baseline/ui_geometry.json` —— 开发机上就是这份；
    2. 打包进 exe 的那份 —— 单文件拷到别的机器上也能给出判定，而不是只出快照；
    3. 都没有就返回第一处的路径，由 run() 报「没找到基线」。
    """
    if getattr(sys, "frozen", False):
        base_dir = os.path.dirname(os.path.abspath(sys.executable))
    else:
        base_dir = _project_root()
    outer = os.path.join(base_dir, "tests", "baseline", "ui_geometry.json")
    if os.path.exists(outer):
        return outer
    # 老布局（v4.1.8 及更早）里测试目录叫 回归，升级后机器上可能还留着
    legacy = os.path.join(base_dir, "回归", "baseline", "ui_geometry.json")
    if os.path.exists(legacy):
        return legacy
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        inner = os.path.join(meipass, "ui_geometry.json")
        if os.path.exists(inner):
            return inner
    return outer


def compare(base, cur, theme):
    """只比布局结果（x/y/宽/高）。需求尺寸随控件文字变化，单列成提示不作差异。

    **路径口径**：`scan()` 用「同名兄弟的累积序号」拼路径（`Frame#25` 表示
    root 下第 26 个 Frame）。所以**新增一个控件会让它之后所有同名兄弟编号 +1**，
    底座一点没动也会整片报「路径消失 + 路径新增」。

    v4.1.9 Batch4 给日志抽屉加滚动条时实测到这一点：271 → 272 个控件，
    直接比报 5357 处差异；按序号位移还原后逐条比对，270 个控件 xywh 全部相等，
    真实差异 0。因此这里内建一层「按序号顺序配对」：同一父节点下同类控件按
    出现顺序一一配对，多出来的才算新增/移除。配对后仍不相等的才算真差异。
    """
    diff, hint = [], []
    pairs, added, removed = _pair_up(base, cur)

    def _wh(entry):
        if isinstance(entry, dict):
            box = entry.get("xywh")
            if isinstance(box, (list, tuple)) and len(box) == 4:
                return list(box)
        return None

    for bk, ck in pairs:
        b_wh, c_wh = _wh(base[bk]), _wh(cur[ck])
        if b_wh is None or c_wh is None:
            diff.append((ck, b_wh or "<格式不对>", c_wh or "<格式不对>"))
        elif b_wh != c_wh:
            diff.append((ck, b_wh, c_wh))
        elif base[bk].get("req") != cur[ck].get("req"):
            hint.append((ck, base[bk].get("req"), cur[ck].get("req")))
    for k in added:
        wh = _wh(cur[k])
        # 新增的「零占位」控件（宽高均 <=1，如 fill="y" 的滚动条轨道）不影响
        # 任何已有控件的位置，列成提示即可；只要它一占位（宽或高 >1）就算差异。
        if wh is not None and wh[2] <= 1 and wh[3] <= 1:
            hint.append((k, "<无>", wh))
        else:
            diff.append((k, "<无>", wh))
    for k in removed:
        wh = _wh(base[k])
        if wh is not None and wh[2] <= 1 and wh[3] <= 1:
            hint.append((k, wh, "<无>"))
        else:
            diff.append((k, wh, "<无>"))
    return [(theme,) + d for d in diff], [(theme,) + d for d in hint]


_SEG_RE = re.compile(r"^(.*?)#(\d+)$")


def _pair_up(base, cur):
    """把两侧控件一一配对，容忍「同级兄弟序号整体平移」。

    做法是**自上而下逐层配对**：先配 root 的直接子节点（按类名分组、按序号排序
    一一对应），再只对「配上了的一对」递归它们的子节点。因为只在配对成功的
    父节点下继续，路径编号的平移不会跨层传播——这正是 `scan()` 累积序号
    带来的假差异来源。

    返回 `(配对列表 [(base键, cur键)], 仅 cur 有的键, 仅 base 有的键)`。
    """
    pairs, added, removed = [], set(), set()

    def split(path):
        return [s for s in str(path).split("/") if s]

    def children_of(m, prefix_parts):
        """{完整路径: 条目} 里，父路径正好等于 prefix_parts 的那些。"""
        out = {}
        depth = len(prefix_parts)
        for k in m:
            parts = split(k)
            if len(parts) == depth + 1 and parts[:depth] == prefix_parts:
                out[k] = m[k]
        return out

    def group_by_class(m, prefix_parts):
        g = {}
        for k in children_of(m, prefix_parts):
            s = split(k)[-1]
            mm = _SEG_RE.match(s)
            if mm:
                g.setdefault(mm.group(1), []).append((int(mm.group(2)), k))
            else:
                g.setdefault(s, []).append((None, k))
        for v in g.values():
            v.sort(key=lambda x: (x[0] is None, x[0]))
        return g

    # 逐层 BFS：队列元素是「已配对的 (base父, cur父)」
    stack = [("root", "root")]
    guard = 0
    while stack and guard < 20000:
        guard += 1
        bparent, cparent = stack.pop()
        gb = group_by_class(base, split(bparent))
        gc = group_by_class(cur, split(cparent))
        for cls in sorted(set(gb) | set(gc)):
            bl, cl = gb.get(cls, []), gc.get(cls, [])
            n = min(len(bl), len(cl))
            for i in range(n):
                bk, ck = bl[i][1], cl[i][1]
                pairs.append((bk, ck))
                stack.append((bk, ck))
            for _, k in bl[n:]:
                removed.add(k)
            for _, k in cl[n:]:
                added.add(k)
    # 祖先已被判增删的，子节点不再逐个重复报
    def under(k, roots):
        return any(k == r or k.startswith(r + "/") for r in roots)
    if added:
        removed = {k for k in removed if not under(k, added)}
    if removed:
        added = {k for k in added if not under(k, removed)}
    return pairs, added, removed


def run(main_mod, argv, baseline=None, snap_dir=None, log=print):
    """命令行入口。返回 0 全等 / 1 有差异 / 2 用法错。"""
    try:
        sys.stdout.reconfigure(encoding="utf-8")      # 中文 Windows 控制台默认 GBK，日志会花
    except Exception:
        pass
    dump = "--dump" in argv
    force = "--force-baseline" in argv
    out_json = None
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--baseline" and i + 1 < len(argv):
            baseline = argv[i + 1]
            i += 2
            continue
        if a in ("-o", "--out") and i + 1 < len(argv):
            out_json = argv[i + 1]
            i += 2
            continue
        i += 1

    keys = theme_keys(main_mod)
    if not keys:
        log("没读到主题表")
        return 2
    baseline = baseline or default_baseline()
    snap_dir = snap_dir or os.path.join(os.path.dirname(baseline), "ui_snap")

    log("采集主题：" + "、".join(keys))
    result = collect(main_mod, log)
    for key in keys:
        log("  %-6s 控件 %d 个，窗口 %s" % (key, len(result[key]), result[key].get("@窗口")))

    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    if out_json is None:
        out_json = os.path.join(P.temp_dir(), "ui_geometry_%s.json" % stamp)
    payload = {"meta": {"theme_base": keys[0], "themes": keys,
                        "engine": getattr(main_mod, "VERSION", None),
                        "stamp": stamp, "host": os.environ.get("COMPUTERNAME", "")},
               "geo": result}
    folder = os.path.dirname(os.path.abspath(out_json))
    os.makedirs(folder, exist_ok=True)
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=1)
    log("快照：" + out_json)

    if dump:
        return 0

    if force:
        os.makedirs(snap_dir, exist_ok=True)
        for key in keys:
            with open(os.path.join(snap_dir, "ui_%s.json" % key), "w", encoding="utf-8") as f:
                json.dump(result[key], f, ensure_ascii=False, indent=1)
        base_payload = {"meta": {"theme_base": keys[0], "themes": keys,
                                 "engine": getattr(main_mod, "VERSION", None)},
                        "geo": result[keys[0]]}
        os.makedirs(os.path.dirname(os.path.abspath(baseline)), exist_ok=True)
        with open(baseline, "w", encoding="utf-8") as f:
            json.dump(base_payload, f, ensure_ascii=False, indent=1)
        log("已写入几何基线：%s" % baseline)
        return 0

    if not os.path.exists(baseline):
        log("没找到几何基线（用 --baseline 指定）；本次只出快照，不判定")
        return 0

    base, why = load_baseline(baseline, keys)
    if why:
        # R14：格式不对就明说用法后退出码 2，不要抛 KeyError 让窗口版弹
        # 「Unhandled exception in script」把整个程序卡在那里。
        log("基线文件用不了：%s" % why)
        log("用法：--baseline 接受 ①`--force-baseline` 写出的单主题基线"
            "（含 geo.<控件>.xywh）②`--dump` 写出的多主题快照"
            "（含 geo.<主题>.<控件>.xywh）。")
        log("提示：直接拿 `--dump` 的产物当基线是支持的，会自动取当前主题那一份。")
        return 2

    all_diff, rows, hint_total = [], [], 0
    for key in keys:
        diff, hint = compare(base, result[key], key)
        rows.append((key, len(diff), diff[:3]))
        all_diff.extend(diff)
        hint_total += len(hint)
    log("%-8s %-6s %s" % ("主题", "差异", "示例"))
    log("-" * 90)
    for key, n, ex in rows:
        note = "；".join("%s 基准%s→现在%s" % (d[1], d[2], d[3]) for d in ex)
        if len(note) > 100:
            note = note[:100] + "…"
        log("%-8s %-6s %s" % (key, n, note))
    log("-" * 90)
    if all_diff:
        log("共 %d 处几何差异：主题改色的同时动了布局" % len(all_diff))
        return 1
    if hint_total:
        log("（另有 %d 处需求尺寸随文字变化，位置尺寸未变，不影响布局）" % hint_total)
    log("%d 套主题几何完全一致（%d 个控件）" % (len(keys), len(base)))
    return 0
