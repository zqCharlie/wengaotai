# -*- coding: utf-8 -*-
"""R12 对比度审计：11 套主题 × 按钮三要素（文字/边框/危险填充）× 单/双表面。

判定口径（报告 R12）：
- 文字按钮默认字色（accent）：阈值 4.5（WCAG AA 正文）
- 次按钮 1px 描边（line_strong）：阈值 3.0（WCAG AA 非文字）
- 危险按钮默认字色（danger）：阈值 4.5
- 危险按钮 hover 填底后的前景（on_accent 白字 vs danger）：阈值 4.5

跑法：py -3.12 tests/audit_contrast.py
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "src"))

from wengao.infra import gw_tokens as T  # noqa: E402


def _rgb(h):
    h = str(h or "").strip().lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    if len(h) != 6:
        return None
    try:
        return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
    except ValueError:
        return None


def _lum(c):
    def ch(v):
        v = v / 255.0
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (_rgb(c) or (0, 0, 0))
    return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)


def contrast(a, b):
    """两色对比度（1..21）。"""
    la, lb = _lum(a), _lum(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def surfaces(pal):
    """按钮实际会出现的两种底：卡片 surface 与页底 bg（去重）。"""
    out = []
    for key in ("surface", "bg"):
        c = pal.get(key)
        if c and c not in out:
            out.append(c)
    return out


CASES = [
    ("文字按钮字色 accent_text", "accent_text", 4.5),
    ("次按钮描边 line_strong", "line_strong", 3.0),
    ("危险按钮字色 danger", "danger", 4.5),
    ("聚焦环 focus", "focus", 3.0),
    ("主按钮字 on_accent/accent", None, 4.5),      # 特殊：填充对
]


def main():
    keys = [k for k in T.THEMES if k not in ("auto", "auto_dark")]
    fails = []
    print("%-12s %-24s %-10s %-10s %s" % ("主题", "项目", "对比度", "阈值", "结果"))
    print("-" * 68)
    for k in keys:
        pal = T.THEMES[k]
        for label, token, need in CASES:
            if token is None:
                # 主按钮：on_accent 对 accent 填充
                for bg in surfaces(pal):
                    pass
                ratio = contrast(pal.get("on_accent"), pal.get("accent"))
                bad = ratio < need
                print("%-12s %-24s %-10.2f %-10.1f %s (%s on %s)"
                      % (k, label, ratio, need, "FAIL" if bad else "ok",
                         pal.get("on_accent"), pal.get("accent")))
                if bad:
                    fails.append((k, label, ratio, need,
                                  pal.get("on_accent"), pal.get("accent")))
                continue
            val = pal.get(token)
            if val is None:
                fails.append((k, label, 0.0, need, "<缺令牌>", "-"))
                print("%-12s %-24s %-10s %-10.1f FAIL (缺令牌 %s)" % (k, label, "-", need, token))
                continue
            for bg in surfaces(pal):
                ratio = contrast(val, bg)
                bad = ratio < need
                mark = "FAIL" if bad else "ok"
                print("%-12s %-24s %-10.2f %-10.1f %s (%s on %s)"
                      % (k, label, ratio, need, mark, val, bg))
                if bad:
                    fails.append((k, label, ratio, need, val, bg))
        # 危险按钮悬停填底：前景 on_danger vs danger
        fg = pal.get("on_danger")
        if fg is None:
            fails.append((k, "危险悬停 on_danger/danger", 0.0, 4.5, "<缺令牌>", "-"))
            print("%-12s %-24s %-10s %-10.1f FAIL (缺令牌 on_danger)" % (k, "危险悬停", "-", 4.5))
        else:
            ratio = contrast(fg, pal.get("danger"))
            bad = ratio < 4.5
            print("%-12s %-24s %-10.2f %-10.1f %s (%s on %s)"
                  % (k, "危险悬停 on_danger/danger", ratio, 4.5,
                     "FAIL" if bad else "ok", fg, pal.get("danger")))
            if bad:
                fails.append((k, "危险悬停 on_danger/danger", ratio, 4.5,
                              fg, pal.get("danger")))
        print("-" * 68)

    print("")
    if fails:
        print("未达标 %d 处：" % len(fails))
        for k, label, ratio, need, fg, bg in fails:
            print("  %-12s %-22s %.2f < %.1f   %s on %s" % (k, label, ratio, need, fg, bg))
        return 1
    print("全部达标")
    return 0


if __name__ == "__main__":
    sys.exit(main())
