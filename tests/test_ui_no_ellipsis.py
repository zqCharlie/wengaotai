# -*- coding: utf-8 -*-
"""U01 验收：按钮/菜单静态文案不得使用省略号（Batch10 10F）。

规则（写死在这里，避免下一个维护者再翻口径）：

**禁止** —— 按钮文字、菜单项、菜单内状态项、工具窗头部/底部动作文字里出现
`…`（U+2026）或 `...`（三个半角点）。

**保留** ——
  · 运行时进度/状态文本：「正在下载更新…」「准备下载…」「正在连接…」
    它们表达"还在进行"，去掉省略号反而像完成态，且不是按钮/菜单项。
  · 文本溢出截断：`elide_*` 产出的单字符 …、「…另有 N 份」
    这是通用截断提示，属于运行时算出来的字。

判据只有一条：**写死的界面文案一律删，运行时算出来的字一律留**。

本文件用 AST 解析而不是 grep，因为 grep 分不清"字符串在 label 里"还是
"在注释/截断函数里"——U01 一开始就是被 grep 结果误导过：
`main.py` 全文件 20+ 处 `…`，其中只有 11 处是静态文案。

跑法：py -3.12 tests\\test_ui_no_ellipsis.py
"""
import ast
import io
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)          # source/
SRC = os.path.join(ROOT, "src")

_PASS = [0]
_FAIL = []


def rec(name, cond, detail=""):
    if cond:
        _PASS[0] += 1
        print("  [PASS] %s%s" % (name, ("  " + str(detail)) if detail != "" else ""))
    else:
        _FAIL.append(name)
        print("  [FAIL] %s%s" % (name, ("  " + str(detail)) if detail != "" else ""))
    return bool(cond)


def _has_ellipsis(s):
    return isinstance(s, str) and ("…" in s or "..." in s)


# 允许保留省略号的位置：这些函数/方法本身就是干"截断"或"写进度"的。
# 用 (文件名, 函数名) 白名单，而不是"全文件白名单"——全文件放行等于放弃整份文件的检查。
_ALLOW_FUNCS = {
    # 截断函数：产出的是运行时算出来的字
    ("main.py", "elide"), ("main.py", "elide_lines"), ("main.py", "elide_mid"),
    ("main.py", "_row_name_resize"),
    ("gw_ui.py", "elide"), ("gw_ui.py", "elide_lines"),
}
# 允许出现省略号的"标签值"特征：进度/状态描述。
# 注意这里匹配的是**字符串内容**，不是变量名——「正在下载」这类词只该出现在进度文本里。
_PROGRESS_MARKERS = ("正在", "准备", "稍等", "校验", "解压", "安装", "重启",
                     "结束", "连接", "下载", "处理")


def _collect_labels(tree, fname):
    """收集所有「被当成界面文案」的字符串字面量。

    三种写法都得抓（U01 报告点名的）：
      1. `xxx.add_command(label="打开文件…")` / `add_cascade(label=...)`
      2. `_button(..., text="...")` / `tk.Label(..., text="...")` / `.configure(text=...)`
      3. 按钮元组 `("key", "文案", cb)` —— 任务中心页脚那种写法
    """
    out = []

    def visit(node, funcname):
        for child in ast.iter_child_nodes(node):
            fn = funcname
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                fn = child.name
            if isinstance(child, ast.Call):
                # 1 & 2：关键字参数 label= / text=
                for kw in child.keywords:
                    if kw.arg in ("label", "text") and isinstance(kw.value, ast.Constant):
                        out.append((fname, fn, getattr(child.func, "attr", ""),
                                    kw.arg, kw.value.value, child.lineno))
                # .configure(text=...) 归到上面同一个分支（kw.arg 都是 text）
            # 3：元组里的字符串（按钮定义表）
            if isinstance(child, ast.Tuple):
                vals = [e for e in child.elts if isinstance(e, ast.Constant)]
                if len(vals) >= 2 and all(isinstance(v.value, str) for v in vals[:2]):
                    out.append((fname, fn, "tuple", "tuple",
                                vals[1].value, child.lineno))
            visit(child, fn)

    visit(tree, "<module>")
    return out


def _is_allowed(fname, funcname, kind, key, value):
    """该处省略号是否属于"保留"类别。返回 (allowed, why)。"""
    if not _has_ellipsis(value):
        return True, ""
    if (fname, funcname) in _ALLOW_FUNCS:
        return True, "截断函数产出"
    # 进度/状态：只在**不是**按钮/菜单 label 的地方放行。
    # 菜单 label 里出现「正在…」也不该带省略号（静态菜单项），
    # 但 `text=` 的 Label 可能是状态栏，所以对 text= 放宽。
    if kind in ("Label", "configure") and any(m in value for m in _PROGRESS_MARKERS):
        return True, "运行时状态文本"
    return False, ""


def scan_file(path):
    fname = os.path.basename(path)
    try:
        src = io.open(path, encoding="utf-8").read()
    except Exception as ex:
        return [], "%s 读取失败：%r" % (fname, ex)
    try:
        tree = ast.parse(src)
    except SyntaxError as ex:
        return [], "%s 语法错误：%s" % (fname, ex)
    bad = []
    for (f, fn, kind, key, value, line) in _collect_labels(tree, fname):
        ok, _why = _is_allowed(f, fn, kind, key, value)
        if not ok:
            bad.append((f, line, fn, kind, value))
    return bad, ""


def main():
    print("=" * 78)
    print("U01 按钮/菜单静态文案零省略号（Batch10 10F）")
    print("=" * 78)

    targets = [os.path.join(SRC, "main.py"),
               os.path.join(SRC, "wengao", "infra", "gw_update.py")]
    ui_dir = os.path.join(SRC, "wengao", "ui")
    if os.path.isdir(ui_dir):
        for n in sorted(os.listdir(ui_dir)):
            if n.endswith(".py"):
                targets.append(os.path.join(ui_dir, n))

    print("\n[1] 静态扫描")
    all_bad = []
    for p in targets:
        if not os.path.exists(p):
            rec("存在 %s" % os.path.basename(p), False, p)
            continue
        bad, err = scan_file(p)
        if err:
            rec(os.path.basename(p), False, err)
            continue
        all_bad.extend(bad)
        rec("%s 无静态文案省略号" % os.path.basename(p), not bad,
            bad[:4] if bad else "OK")
    rec("全部源文件零残留", not all_bad,
        ["%s:%d %r" % (b[0], b[1], b[4]) for b in all_bad[:6]] if all_bad else "")

    # ------------------------------------------------------ [2] 白名单有效性
    print("\n[2] 保留类确实被正确分类（不是把检查关掉换来的绿）")
    # 2026-12-25 修：第一版这里断言「截断函数里的省略号被白名单放行 命中 >=1」，
    # 实测 0 处 → 假红。查明原因后是我把 `_ALLOW_FUNCS` 的语义想错了：
    # 截断函数里的省略号写成 `return out + "…"`，**根本不经 label=/text= 参数**，
    # 所以 `_collect_labels` 压根不会收集它——它从来就不在扫描面上。
    # 也就是说 `_ALLOW_FUNCS` 对当前代码是一个"保险"（防以后有人写成
    # `text=elide(...)` 那种形式时才起作用），不是"必须命中"的东西。
    #
    # 真正该验的是**反过来的事**：扫描面确实覆盖到了这些写法，而不是漏扫后
    # 凭空白拿到全绿。做法：统计扫描器在真实源码里一共收集了多少个界面文案，
    # 数量明显偏小（比如 < 50）就说明 AST 遍历断了，全绿是假的。
    _total_labels = 0
    _per_file = {}
    for p in targets:
        if not os.path.exists(p):
            continue
        try:
            _t = ast.parse(io.open(p, encoding="utf-8").read())
        except Exception:
            continue
        _n = len(_collect_labels(_t, os.path.basename(p)))
        _per_file[os.path.basename(p)] = _n
        _total_labels += _n
    rec("扫描面覆盖到足量界面文案（少于 50 说明 AST 遍历断了）",
        _total_labels >= 50, "共 %d 个（main.py %d / gw_taskui %d）"
        % (_total_labels, _per_file.get("main.py", 0),
           _per_file.get("gw_taskui.py", 0)))
    rec("main.py 与 gw_taskui.py 都各收集到文案（不是只扫到一个文件）",
        _per_file.get("main.py", 0) > 20 and _per_file.get("gw_taskui.py", 0) > 2,
        _per_file)

    # 反向：进度文本也必须真存在，否则 _PROGRESS_MARKERS 是空转
    _prog_hits = 0
    for p in targets:
        if not os.path.exists(p):
            continue
        try:
            _t = ast.parse(io.open(p, encoding="utf-8").read())
        except Exception:
            continue
        for (f, fn, kind, key, value, line) in _collect_labels(_t, os.path.basename(p)):
            if _has_ellipsis(value) and any(m in value for m in _PROGRESS_MARKERS) \
                    and kind in ("Label", "configure"):
                _prog_hits += 1
    rec("运行时状态文本的省略号确实存在于扫描面上并放行",
        _prog_hits >= 1, "命中 %d 处" % _prog_hits)

    # ------------------------------------------------------ [3] 自我验证
    print("\n[3] 扫描器能抓到违规（对手写样本，防判定恒真）")
    # 造一段必然违规的代码，喂给同一个扫描器。抓不到说明判据坏了。
    import tempfile
    _samples = [
        ('m1 = app._menu(); m1.add_command(label="打开文件…")', True),
        ('b = app._button(p, "导出报告…", cb)', False),   # 位置参数，不是 text=，不归本扫
        ('b = app._button(p, text="导出报告…", cmd=cb)', True),
        ('lbl.configure(text="任务中心…")', True),
        ('ops = [("retry", "重试失败…", lambda: None)]', True),
        ('m.add_command(label="正在下载更新…")', True),   # 菜单里也不该有
        ('lbl.configure(text="正在下载更新…")', False),  # 状态栏，放行
    ]
    _ok_cnt = 0
    for code, should_flag in _samples:
        fd, tp = tempfile.mkstemp(suffix=".py", text=True)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(code + "\n")
            bad, _err = scan_file(tp)
            flagged = bool(bad)
            if flagged == should_flag:
                _ok_cnt += 1
            else:
                print("    ~ 样本判定不符：%s 期望=%s 实际=%s" %
                      (code, should_flag, flagged))
        finally:
            try:
                os.unlink(tp)
            except Exception:
                pass
    rec("扫描器对 7 个手写样本判定全部正确", _ok_cnt == len(_samples),
        "%d/%d" % (_ok_cnt, len(_samples)))

    print("\n" + "=" * 78)
    if _FAIL:
        print("结果：失败 %d 项：%s" % (len(_FAIL), "；".join(_FAIL)))
        return 1
    print("全部通过（%d 项）" % _PASS[0])
    return 0


if __name__ == "__main__":
    sys.exit(main())
