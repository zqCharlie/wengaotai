# -*- coding: utf-8 -*-
"""S11/S03 令牌完整性守卫（质检报告第8章 S11、S03）。

守的是「令牌层不缺键、不退化」——不是视觉截图，而是可机检的硬约束：
  1. 每套主题都有 11 个色令牌 + 6 个状态令牌，一个都不缺；
  2. 柔和底（ok_soft/warn_soft/...）**不是**强色本身（回归 S11 的老 bug：
     success_soft 曾被别名到强色 ok，铺成底把字压得看不清）；
  3. 柔和底上的正文对比度 ≥ 4.5（可访问性优先于装饰）；
  4. 高对比主题强制：soft 底极深、focus_width=3、radius 全 0；
  5. THEME_STYLE 字段齐全，且 hc 是 0 圆角 + 2px 边 + fill 图标。

跑法：py -3.12 tests/test_tokens_s11.py
"""
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_SRC = os.path.join(os.path.dirname(_HERE), "src")
for p in (_SRC,):
    if p not in sys.path:
        sys.path.insert(0, p)

from wengao.infra import gw_tokens as T     # noqa: E402

_FAIL = []


def ok(name, cond, detail=""):
    if cond:
        print("  \u2713 %s" % name)
    else:
        print("  \u2717 %s  %s" % (name, detail))
        _FAIL.append(name)


def eq(name, got, want):
    ok(name, got == want, "期望 %r 实际 %r" % (want, got))


COLOR_KEYS = ("bg", "surface", "surface2", "paper", "line", "line_strong",
              "text", "text_muted", "text_faint", "accent", "on_accent")
STATE_KEYS = ("ok_soft", "warn_soft", "danger_soft", "info_soft",
              "disabled_bg", "disabled_fg")

KEYS = ("gbold", "xuan", "glass", "fluent", "dark", "nord", "dracula",
        "catppuccin", "one", "hc", "auto", "auto_dark")


print("\n一、每套主题的令牌齐全")
for k in KEYS:
    t = T.THEMES[k]
    missing = [n for n in COLOR_KEYS + STATE_KEYS if not t.get(n)]
    eq("%s 令牌齐全" % k, missing, [])


print("\n二、柔和底不是强色本身（S11 老 bug 回归）")
for k in KEYS:
    t = T.THEMES[k]
    for soft, strong in (("ok_soft", "ok"), ("warn_soft", "warn"),
                         ("danger_soft", "danger"), ("info_soft", "focus")):
        ok("%s %s 与 %s 不同色" % (k, soft, strong),
           t[soft].upper() != t[strong].upper(),
           "soft=%s strong=%s" % (t[soft], t[strong]))


print("\n三、柔和底上的正文对比度 ≥ 4.5")
worst = (99.0, "")
for k in KEYS:
    t = T.THEMES[k]
    for n in ("ok_soft", "warn_soft", "danger_soft", "info_soft"):
        r = T.contrast_ratio(t["text"], t[n])
        if r < worst[0]:
            worst = (r, "%s/%s" % (k, n))
        ok("%s %s 上的正文 ≥4.5" % (k, n), r >= 4.5, "实测 %.2f" % r)
print("    最低：%.2f  (%s)" % (worst[0], worst[1]))


print("\n四、柔和底与所在表面可分辨（≥1.1，不是同色块）")
for k in KEYS:
    t = T.THEMES[k]
    for n in ("ok_soft", "warn_soft", "danger_soft", "info_soft"):
        r = T.contrast_ratio(t[n], t["surface"])
        ok("%s %s 可分辨" % (k, n), r >= 1.1, "实测 %.2f" % r)


print("\n五、高对比主题强制实色规范")
hc = T.THEMES["hc"]
eq("hc focus_width = 3", hc["focus_width"], 3)
ok("hc soft 底都极深（亮度 <0.03）",
   all(T.relative_luminance(hc[n]) < 0.03
       for n in ("ok_soft", "warn_soft", "danger_soft", "info_soft")),
   str([round(T.relative_luminance(hc[n]), 4) for n in
        ("ok_soft", "warn_soft", "danger_soft", "info_soft")]))
eq("hc 边框 2px", T.theme_style("hc")["border"], 2)
eq("hc 圆角全 0", T.theme_style("hc")["radius"], {"sm": 0, "md": 0, "lg": 0})
eq("hc 图标 fill", T.theme_style("hc")["icon"], "fill")
eq("hc 选中 block", T.theme_style("hc")["selection"], "block")


print("\n六、THEME_STYLE 字段齐全且每主题至少 2 个签名元素")
_FIELDS = ("surface", "radius", "border", "selection", "ornament", "icon",
           "display_font", "shadow")
for k in ("gbold", "xuan", "glass", "fluent", "dark", "nord", "dracula",
          "catppuccin", "one", "hc"):
    st = T.theme_style(k)
    eq("%s 风格字段齐全" % k, [f for f in _FIELDS if f not in st], [])
    # 签名元素 = 与默认值不同的字段数（不含 display_font=None 这类空值）
    sig = [f for f in _FIELDS
           if st[f] != T._DEFAULT_STYLE[f] and st[f] not in (None, "none")]
    ok("%s 至少 2 个签名元素" % k, len(sig) >= 2, "实际 %d 个：%s" % (len(sig), sig))


print("\n七、auto 与 auto_dark 继承且拿到完整令牌")
eq("auto 名", T.THEMES["auto"]["name"], "跟随系统")
eq("auto 派生于 gbold", T.THEMES["auto"]["bg"], T.THEMES["gbold"]["bg"])
eq("auto_dark 派生于 dark", T.THEMES["auto_dark"]["bg"], T.THEMES["dark"]["bg"])
eq("auto 也带 soft 令牌",
   bool(T.THEMES["auto"].get("ok_soft")), True)
eq("auto_dark 也带 soft 令牌",
   bool(T.THEMES["auto_dark"].get("ok_soft")), True)
eq("theme_style(auto) 继承 gbold",
   T.theme_style("auto")["ornament"], T.theme_style("gbold")["ornament"])


print("\n八、色值格式合法（#RRGGBB）")
import re as _re
_bad = []
for k in KEYS:
    for n, v in T.THEMES[k].items():
        if isinstance(v, str) and v.startswith("#"):
            if not _re.fullmatch(r"#[0-9A-Fa-f]{6}", v):
                _bad.append("%s.%s=%s" % (k, n, v))
eq("全部色值为 #RRGGBB", _bad, [])


print("\n九、相对亮度与对比度工具可用（S07 依赖它判标题栏）")
ok("深色主题 bg 亮度 <0.5", T.relative_luminance(T.THEMES["dark"]["bg"]) < 0.5,
   "%.3f" % T.relative_luminance(T.THEMES["dark"]["bg"]))
ok("浅色主题 bg 亮度 >0.5", T.relative_luminance(T.THEMES["gbold"]["bg"]) > 0.5,
   "%.3f" % T.relative_luminance(T.THEMES["gbold"]["bg"]))
eq("对比度黑/白 = 21", round(T.contrast_ratio("#000000", "#FFFFFF"), 0), 21)
eq("对比度同色 = 1", round(T.contrast_ratio("#123456", "#123456"), 2), 1.0)


print("\n" + "=" * 60)
if _FAIL:
    print("失败 %d 项：" % len(_FAIL))
    for n in _FAIL:
        print("  - %s" % n)
    sys.exit(1)
print("S11/S03 令牌完整性：全部通过")
