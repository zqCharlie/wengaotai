# -*- coding: utf-8 -*-
"""标题回行：只算「这几行字怎么切」，不碰 docx。

输入是一段标题文字 + 版式参数（版心宽、字号、字体、每行上限、递减、末行下限），
输出是切成几行、每行几个字。写进段落是 gw_docx.set_title_lines 的事。

有 `gw_measure` 就按真实字宽量（GDI，见 14 批次），量不了自动退回按字数估。
**纯函数**：不读全局、不写盘、不 import docx——测试里可以直接喂字符串。
"""

from wengao.doc import gw_measure as ME


def _ascii(ch):
    """算不算「西文/数字」——标题折行时不能从中间劈开"""
    return bool(ch) and (ch.isascii() and (ch.isalnum() or ch in "/-_.%"))


def text_width_pt(cfg):
    """版心宽度（磅）：纸张宽减去左右页边距"""
    m = cfg["margins_mm"]
    return (float(cfg["paper_w_mm"]) - float(m["left"]) - float(m["right"])) * 72.0 / 25.4


def _cut_by_width(text, pos, max_w, measure):
    """从 pos 起能塞进 max_w 的最远断点；不劈开 2026、GB/T 这类西文串"""
    end = pos + 1
    while end <= len(text):
        w = measure(text[pos:end])
        if w is None or w > max_w:
            break
        end += 1
    cut = max(pos + 1, end - 1)
    if cut < len(text) and _ascii(text[cut - 1]) and _ascii(text[cut]):
        j = cut
        while j > pos and _ascii(text[j - 1]):
            j -= 1
        if j > pos:
            cut = j
    return cut


NO_START = "，。、；：！？）”’》」』】〕%"


NO_END = "“‘（《「『【〔("


def _balance_quotes(lines, measure, W):
    """引号别跨行：「台风“海 / 葵”」这种要把后半句连同右引号拉回上一行"""
    for i in range(len(lines) - 1):
        guard = 0
        while guard < 6 and lines[i].count("“") > lines[i].count("”") and lines[i + 1]:
            guard += 1
            take = len(lines[i + 1])
            for j, ch in enumerate(lines[i + 1]):
                if ch == "”":
                    take = j + 1
                    break
            seg = lines[i + 1][:take]
            if not seg or measure(lines[i] + seg) > W:
                break
            lines[i] = lines[i] + seg
            lines[i + 1] = lines[i + 1][take:]
    return [x for x in lines if x]


def _fix_punct_breaks(lines, measure, W):
    """行首别留收尾标点，行尾别留起首标点（“海葵 / ”防御 这种要并回去）"""
    for i in range(len(lines) - 1):
        guard = 0
        while guard < 20 and lines[i + 1] and lines[i + 1][0] in NO_START:
            guard += 1
            ch = lines[i + 1][0]
            if measure(lines[i] + ch) > W:
                break
            lines[i] = lines[i] + ch
            lines[i + 1] = lines[i + 1][1:]
        guard = 0
        while guard < 20 and lines[i] and lines[i][-1] in NO_END:
            guard += 1
            if len(lines[i]) < 2:
                break
            lines[i + 1] = lines[i][-1] + lines[i + 1]
            lines[i] = lines[i][:-1]
    return [x for x in lines if x]


def _layout_title_by_width(text, cfg, size, font, dec, ratio):
    """按真实字宽排标题：每行不超版心，逐行略微收窄，末行不塌成几个字"""
    W = text_width_pt(cfg)
    unit = ME.text_width_pt("国", font, size) or size     # 一个汉字的宽度

    def measure(s):
        return ME.text_width_pt(s, font, size)

    if measure(text) is None:
        return None
    dec_w = dec * unit
    lines, pos = [], 0
    while pos < len(text):
        i = len(lines)
        cap = max(W * 0.62, W - dec_w * i)                # 逐行收窄，但每行至少留版心 62%
        cut = _cut_by_width(text, pos, min(W, cap), measure)
        if cut <= pos:
            cut = pos + 1
        lines.append(text[pos:cut])
        pos = cut
    if len(lines) < 2:
        return None

    # 先把断点上的标点、引号修好，再按末行下限挪字（顺序反了会把引号重新拆开）
    lines = _balance_quotes(lines, measure, W)
    lines = _fix_punct_breaks(lines, measure, W)
    if len(lines) < 2:
        return None

    # 末行下限：不够就从上一行末尾挪字过来（保持梯形，别把上一行掏空）
    floor = max(2, int(round(len(lines[0]) * ratio)))
    guard = 0
    while len(lines[-1]) < floor and len(lines) > 1 and guard < 200:
        guard += 1
        prev = lines[-2]
        if len(prev) <= floor:
            break
        # 上一行末尾是收尾标点就把它和前面那个字一起挪；跨了「…」就整段挪
        take = 1
        if prev[-1] in NO_START:
            k = prev.rfind("“")
            if k != -1 and 0 < len(prev) - k <= 6:
                take = len(prev) - k          # 末尾是「…”」，整段一起挪
            elif len(prev) >= 3:
                take = 2
        if len(prev) - take < 2:
            break
        ch = prev[-take:]
        if measure(lines[-1] + ch) is not None and measure(lines[-1] + ch) > W:
            break
        lines[-2] = prev[:-take]
        lines[-1] = ch + lines[-1]

    # 上长下短：某一行比下一行还宽就把字往上挪（不越过版心）
    for i in range(len(lines) - 1):
        guard = 0
        while guard < 60:
            guard += 1
            a, b = lines[i], lines[i + 1]
            if len(b) < 2 or ME.text_width_pt(b, font, size) <= ME.text_width_pt(a, font, size):
                break
            ch = b[0]
            if ME.text_width_pt(a + ch, font, size) > W:
                break
            lines[i] = a + ch
            lines[i + 1] = b[1:]
    lines = _balance_quotes(lines, measure, W)
    lines = _fix_punct_breaks(lines, measure, W)
    return [x for x in lines if x] or None


def title_lines(text, cfg, size_pt=None, font=None):
    """标题梯形回行：返回按行切好的文字列表；不需要回行时返回 None。

    公文的标题多行要「上长下短」，避免末行只剩两三个字。
    给了 font 就按真实字体量宽（gw_measure），量不了才回落「版心宽 ÷ 字号」估字数。
    每行字数也可在规则里用「每行最多_字」钉死；第二行起逐行递减「递减_字」，
    末行不少于首行 × 「末行下限_比例」。
    """
    opt = (cfg.get("要素") or {}).get("标题回行") or {}
    if not opt.get("启用", True):
        return None
    text = (text or "").strip()
    size = float(size_pt or cfg["size_title"])
    cap = int(opt.get("每行最多_字") or 0)
    if not cap:
        cap = int(text_width_pt(cfg) // size) or 1
    dec = max(1, int(opt.get("递减_字") or 2))
    ratio = float(opt.get("末行下限_比例") or 0.5)
    if len(text) <= cap and not font:
        return None

    if font:
        got = _layout_title_by_width(text, cfg, size, font, dec, ratio)
        if got:
            return got

    if len(text) <= cap:
        return None
    # 先定行数：最少几行装得下（每行容量逐行递减 dec 字）
    k, room = 1, 0
    while room < len(text):
        room += max(1, cap - dec * (k - 1))
        k += 1
    k -= 1

    # 按「每行容量」的比例分字，避免最后一行只剩一两个字
    weights = [max(1, cap - dec * i) for i in range(k)]
    total_w = float(sum(weights))
    lens = [max(1, int(round(len(text) * w / total_w))) for w in weights]
    # 把误差摊掉（多退少补，从最长的行里挪）
    while sum(lens) != len(text):
        i = lens.index(max(lens)) if sum(lens) > len(text) else lens.index(min(lens))
        lens[i] += -1 if sum(lens) > len(text) else 1
    # 末行不低于首行 × 比例
    floor = max(2, int(round(lens[0] * ratio)))
    if lens[-1] < floor and k > 1:
        need = floor - lens[-1]
        for i in range(k - 2, -1, -1):
            if not need:
                break
            give = min(need, max(0, lens[i] - floor))
            lens[i] -= give
            lens[-1] += give
            need -= give

    lines, pos = [], 0
    for n in lens:
        cut = pos + n
        if 0 < cut < len(text) and _ascii(text[cut - 1]) and _ascii(text[cut]):
            # 别把 2026、GB/T 这类西文串劈成两半：断点往前挪到串首
            j = cut
            while j > pos and _ascii(text[j - 1]):
                j -= 1
            cut = j if j > pos else cut
        lines.append(text[pos:cut])
        pos = cut
    if pos < len(text):
        lines[-1] += text[pos:]
    return [x for x in lines if x] or None
