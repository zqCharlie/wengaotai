# -*- coding: utf-8 -*-
"""界面设计令牌（方向 B · 现代工具）。

规矩只有一条：**界面上任何颜色、圆角、间距、字号、时长都必须从这里取**，
组件里写死数值就是要返工的信号。

主题键名沿用 gbold / xuan / dark / auto 等早期四套的键（用户设置文件里存的就是这些键，
改名会让老用户的主题选择丢失）。同一套令牌在每一套主题下都必须有值。
*（高对比适配不新增主题：同一个色表经 contrast() 换算，主题数量不变。）*
"""

# ---------------------------------------------------------------- 尺度（与主题无关）
SPACE = {"s1": 4, "s2": 8, "s3": 12, "s4": 16, "s5": 24, "s6": 32, "s7": 48, "s8": 64}
CONTROL = {"sm": 24, "md": 28, "lg": 36}   # 控件：小 24 / 常规 28 / 主 36
# 按钮高度只有三档：24（行内小与纯文字按钮，xs）/ 28（次操作、描边、危险，sm）/
# 36（主按钮，md）。三档以上会让并排的按钮对不齐基线，也更像「网页拼出来的」。
# 注：键名 lg 保留为 md 的同值别名（历史兼容），当前全仓无 size="lg" 调用；
#     不要再给 lg 单独设值——那会让 m 与 l 意外不同高，破坏「同档等高」。
BTN = {"xs": 24, "sm": 28, "md": 36, "lg": 36}
# R13：文字按钮（level="text"）另立一档。不能沿用 BTN["xs"]=24——12pt 中文的行高
# 下限实测就是 29 物理像素（pady=0、无环），24 设计像素换算后仍低于行高，
# `_btn_fit` 永远收敛不到，只会空转。
# 这里的值走 px() 换算，所以要填「设计像素」而不是物理像素：
#   29 物理像素 @1.25 缩放 → 设计像素 29/1.25 ≈ 23，取 23 后 px(23)=29 恰好命中。
TEXT_BTN_H = {"plain": 23}
# 圆角：Label 画不出真圆角，但自绘 Canvas 控件（B/I 钮、复选、下拉、主题卡）可以。
# 只给自绘物用，别在 tk.Label 上声明 radius——那是「声明了却没人用」的信号。
RADIUS = {"sm": 4, "md": 6, "lg": 10, "xl": 14}
TYPE = {"t11": 11, "t12": 12, "t14": 14, "t25": 25}
LINE_HEIGHT = 1.4          # 界面文字行高倍率；文档行高由公文规则决定，不在此列
DURATION = {"fast": 100, "base": 160, "slow": 260}   # 毫秒

# 降级断点（设计像素，用时经 px 换算）：比这更窄就收左栏，比这更矮就压底栏
# left 从 1070 降到 1000：默认窗宽 1108，125% 缩放下窗口落定前会短暂量到 1066，
# 1070 这条线正好卡在中间，右栏会闪一下再回来。1000 留出 68 的余量，且离最小窗 900 仍有余地。
BREAK = {"left": 1000, "short": 690}
# 窗口最小尺寸（设计像素）：再小就只剩预览了，没有意义
MINWIN = {"w": 900, "h": 640}
EASE = (0.2, 0.0, 0.0, 1.0)                         # 标准曲线，进入/离开用同一条的镜像
ICON_GRID = 24             # 图标画在 24×24 网格上
ICON_STROKE = 1.5          # 线宽（按 24 网格计）

# 文档区固定色：纸张恒纯白、墨色恒黑、党政公文红恒为 E60000。这四色不随主题变。
PAPER_FIXED = "#FFFFFF"
DOC_INK = "#000000"
DOC_META = "#3A3A3A"
DOC_RED = "#E60000"
DOC_BAR_TITLE = "#E7E3D8"      # 预览里的标题占位条
DOC_BAR_BODY = "#EFECE5"       # 预览里的正文占位条
DOC_DASH = "#D5D0C4"

# 圆角：Tk 原生控件画不出真圆角（要圆角得换自绘，等于重写全部控件）。
# 方案 A —— 诚实全直角：不留 RADIUS 常量、不留 radius() 函数，避免「声明了却没人用」。
# 间距用在哪
SPACE_ROLE = {"tight": "s1", "label_gap": "s2", "field_gap": "s3", "block": "s4",
              "section": "s5", "page_pad": "s6", "gutter": "s7", "hero": "s8"}

# ---------------------------------------------------------------- 主题令牌
# 23 个颜色令牌 + 四组尺寸，见《主题统一与版面精修提示词》附录 A。
# 旧键名（border / success / warning / selection）保留为别名，指向同一值——
# 同一件事只有一个真相，但老调用点不用全部改写。
THEMES = {
    # 默认：冷灰底 + 单一强调红（"现代工具"的主形态）
    "gbold": {
        "name": "公文红调",
        "bg": "#EFF1F3", "surface": "#FFFFFF", "surface2": "#E7EAEE",
        "paper": "#FFFFFF",
        "line": "#D8DCE2", "line_strong": "#767F8C",
        "text": "#1B1F24", "text_muted": "#5B6472", "text_faint": "#707987",
        "accent": "#A5372A", "accent_hover": "#8E2E23", "accent_press": "#77261D",
        "on_accent": "#FFFFFF",
        "accent_text": "#A5372A",
        "danger": "#B42318", "warn": "#8A5A00", "ok": "#1F6B3A", "on_danger": "#FFFFFF",
        "focus": "#1F5FA8",
        "sel_bar": "#A5372A", "sel_bg": "#E7EAEE",
        "shadow1": "#DDE0E4", "shadow2": "#D3D6DA", "shadow3": "#C6CACE",
        "scrim": "#000000",
        "doc_text": "#000000",
        "hair": "#EFF1F3", "tooltip_bg": "#2B3138", "tooltip_fg": "#F5F7F9",
        "seg_on": "#FFFFFF", "field": "#E7EAEE", "accent_soft": "#F3E6E0",
    },
    # 宣纸文书：暖白纸感（唯一保留暖调的一套，作为"纸感"对照）
    "xuan": {
        "name": "宣纸文书",
        "bg": "#F2EFE6", "surface": "#FFFFFF", "surface2": "#E6E0D1",
        "paper": "#FFFDF7",
        "line": "#DFD9CB", "line_strong": "#918676",
        "text": "#2B2620", "text_muted": "#6B6156", "text_faint": "#7F7466",
        "accent": "#A5372A", "accent_hover": "#8E2E23", "accent_press": "#77261D",
        "on_accent": "#FFFFFF",
        "accent_text": "#A5372A",
        "danger": "#B42318", "warn": "#8A5A00", "ok": "#1F6B3A", "on_danger": "#FFFFFF",
        "focus": "#1F5FA8",
        "sel_bar": "#A5372A", "sel_bg": "#E6E0D1",
        "shadow1": "#DDD7C8", "shadow2": "#D3CDBF", "shadow3": "#C8C2B5",
        "scrim": "#000000",
        "doc_text": "#000000",
        "hair": "#EDE8DC", "tooltip_bg": "#3A342B", "tooltip_fg": "#FBF6EA",
        "seg_on": "#FFFFFF", "field": "#E6E0D1", "accent_soft": "#F3E6E0",
    },
    # 深色工作台：近黑底 + 提亮强调
    "dark": {
        "name": "深色空间",
        "bg": "#14161A", "surface": "#1E2228", "surface2": "#2C3138",
        "paper": "#FFFFFF",
        "line": "#3A4048", "line_strong": "#6C7480",
        "text": "#E6E8EB", "text_muted": "#A2AAB5", "text_faint": "#8B94A0",
        "accent": "#C4342A", "accent_hover": "#CE3B31", "accent_press": "#A82C23",
        "on_accent": "#FFFFFF",
        "accent_text": "#FF8A7A",
        "danger": "#F0594C", "warn": "#D9A441", "ok": "#5FBF86", "on_danger": "#14161A",
        "focus": "#7FB2F0",
        "sel_bar": "#C4342A", "sel_bg": "#2C3138",
        "shadow1": "#353A41", "shadow2": "#3F434A", "shadow3": "#4A4E55",
        "scrim": "#000000",
        "doc_text": "#000000",
        "hair": "#24282E", "tooltip_bg": "#31363E", "tooltip_fg": "#EFF2F5",
        "seg_on": "#2C3138", "field": "#2C3138", "accent_soft": "#3A2320",
    },
    # 高对比：黑底白字、亮红强调、黄色危险 —— 色相 + 形状双编码
    "hc": {
        "name": "高对比度",
        "bg": "#000000", "surface": "#000000", "surface2": "#141414",
        "paper": "#FFFFFF",
        "line": "#FFFFFF", "line_strong": "#FFFFFF",
        "text": "#FFFFFF", "text_muted": "#E6E6E6", "text_faint": "#BDBDBD",
        "accent": "#FF6B5A", "accent_hover": "#FF8A7A", "accent_press": "#E8503F",
        "on_accent": "#000000",
        "accent_text": "#FF6B5A",
        "danger": "#FFD400", "warn": "#FFD400", "ok": "#6BE59B", "on_danger": "#000000",
        "focus": "#7FDCFF",
        "sel_bar": "#FF6B5A", "sel_bg": "#141414",
        "shadow1": "#FFFFFF", "shadow2": "#FFFFFF", "shadow3": "#FFFFFF",
        "scrim": "#000000",
        "doc_text": "#000000",
        "hair": "#B0B0B0", "tooltip_bg": "#000000", "tooltip_fg": "#FFFFFF",
        "seg_on": "#141414", "field": "#141414", "accent_soft": "#3A1010",
    },
    # ---------------------------------------------------------------- 迭代5 新增
    # iOS 玻璃拟态：冷白玻璃 + 系统蓝。Tk 做不了真模糊，用「高亮面 + 发丝边 +
    # 浅阴影 + 大圆角」近似毛玻璃的层次感；不要往里塞渐变，假得很。
    "glass": {
        "name": "玻璃拟态",
        "group": "浅色",
        "bg": "#EEF1F6", "surface": "#F8FAFC", "surface2": "#E4E9F1",
        "paper": "#FFFFFF",
        "line": "#D5DCE8", "line_strong": "#6B7C98",
        "text": "#1C2430", "text_muted": "#5B6779", "text_faint": "#7A8699",
        "accent": "#2F6FED", "accent_hover": "#255ED1", "accent_press": "#1E4EAF",
        "on_accent": "#FFFFFF",
        "accent_text": "#1F5FD0",
        "danger": "#C9251A", "warn": "#B54708", "ok": "#0E9384", "on_danger": "#FFFFFF",
        "focus": "#2F6FED",
        "sel_bar": "#2F6FED", "sel_bg": "#E4E9F1",
        "shadow1": "#D9E0EB", "shadow2": "#C9D2E0", "shadow3": "#B7C1D2",
        "scrim": "#1C2430",
        "doc_text": "#000000",
        "hair": "#E8EDF4", "tooltip_bg": "#1C2430", "tooltip_fg": "#F5F8FC",
        "seg_on": "#FFFFFF", "field": "#E9EEF6", "accent_soft": "#E3ECFC",
    },
    # Windows 11 流光：中性灰蓝 + 强调蓝，比玻璃更「办公」，比公文红更轻。
    "fluent": {
        "name": "流光蓝调",
        "group": "浅色",
        "bg": "#F3F3F3", "surface": "#FFFFFF", "surface2": "#E8E8E8",
        "paper": "#FFFFFF",
        "line": "#E0E0E0", "line_strong": "#828282",
        "text": "#1A1A1A", "text_muted": "#5D5D5D", "text_faint": "#787878",
        "accent": "#0067C0", "accent_hover": "#005A9E", "accent_press": "#004578",
        "on_accent": "#FFFFFF",
        "accent_text": "#0067C0",
        "danger": "#C42B1C", "warn": "#9D5D00", "ok": "#0F7B0F", "on_danger": "#FFFFFF",
        "focus": "#0067C0",
        "sel_bar": "#0067C0", "sel_bg": "#E8E8E8",
        "shadow1": "#E5E5E5", "shadow2": "#D6D6D6", "shadow3": "#C7C7C7",
        "scrim": "#000000",
        "doc_text": "#000000",
        "hair": "#ECECEC", "tooltip_bg": "#2B2B2B", "tooltip_fg": "#F5F5F5",
        "seg_on": "#FFFFFF", "field": "#E8E8E8", "accent_soft": "#E0EEFB",
    },
    # 北欧极光（Nord）：冷蓝深底 + 雾青强调，开源社区长期高星配色。
    "nord": {
        "name": "北欧极光",
        "group": "深色",
        "bg": "#2E3440", "surface": "#3B4252", "surface2": "#434C5E",
        "paper": "#FFFFFF",
        "line": "#4C566A", "line_strong": "#93A0B8",
        "text": "#ECEFF4", "text_muted": "#D8DEE9", "text_faint": "#9AA5B8",
        "accent": "#88C0D0", "accent_hover": "#8FCCD9", "accent_press": "#6FAFC2",
        "on_accent": "#2E3440",
        "accent_text": "#88C0D0",
        "danger": "#F0A0AA", "warn": "#EBCB8B", "ok": "#A3BE8C", "on_danger": "#1A1D23",
        "focus": "#88C0D0",
        "sel_bar": "#88C0D0", "sel_bg": "#434C5E",
        "shadow1": "#3B4252", "shadow2": "#434C5E", "shadow3": "#4C566A",
        "scrim": "#2E3440",
        "doc_text": "#000000",
        "hair": "#3B4252", "tooltip_bg": "#3B4252", "tooltip_fg": "#ECEFF4",
        "seg_on": "#434C5E", "field": "#434C5E", "accent_soft": "#2C3E50",
    },
    # 德古拉（Dracula）：紫粉强调 + 深靛底，辨识度最高的开源暗色之一。
    "dracula": {
        "name": "德古拉紫",
        "group": "深色",
        "bg": "#282A36", "surface": "#21222C", "surface2": "#343746",
        "paper": "#FFFFFF",
        "line": "#44475A", "line_strong": "#6272A4",
        "text": "#F8F8F2", "text_muted": "#C9CCD8", "text_faint": "#8A8FA3",
        "accent": "#BD93F9", "accent_hover": "#C9A6FA", "accent_press": "#A374E0",
        "on_accent": "#282A36",
        "accent_text": "#BD93F9",
        "danger": "#FF5555", "warn": "#F1FA8C", "ok": "#50FA7B", "on_danger": "#282A36",
        "focus": "#8BE9FD",
        "sel_bar": "#BD93F9", "sel_bg": "#343746",
        "shadow1": "#21222C", "shadow2": "#343746", "shadow3": "#44475A",
        "scrim": "#282A36",
        "doc_text": "#000000",
        "hair": "#343746", "tooltip_bg": "#21222C", "tooltip_fg": "#F8F8F2",
        "seg_on": "#343746", "field": "#343746", "accent_soft": "#3D2F55",
    },
    # 卡布奇诺（Catppuccin Mocha）：近年增长最快的开源主题体系，柔紫+雾蓝。
    "catppuccin": {
        "name": "卡布奇诺",
        "group": "深色",
        "bg": "#1E1E2E", "surface": "#313244", "surface2": "#45475A",
        "paper": "#FFFFFF",
        "line": "#45475A", "line_strong": "#7F849C",
        "text": "#CDD6F4", "text_muted": "#A6ADC8", "text_faint": "#7F849C",
        "accent": "#CBA6F7", "accent_hover": "#D4B5F8", "accent_press": "#B18AE0",
        "on_accent": "#1E1E2E",
        "accent_text": "#CBA6F7",
        "danger": "#F38BA8", "warn": "#F9E2AF", "ok": "#A6E3A1", "on_danger": "#1E1E2E",
        "focus": "#89B4FA",
        "sel_bar": "#CBA6F7", "sel_bg": "#45475A",
        "shadow1": "#313244", "shadow2": "#45475A", "shadow3": "#585B70",
        "scrim": "#1E1E2E",
        "doc_text": "#000000",
        "hair": "#313244", "tooltip_bg": "#313244", "tooltip_fg": "#CDD6F4",
        "seg_on": "#45475A", "field": "#45475A", "accent_soft": "#3E2F55",
    },
    # One Dark（Atom）：写码的人最熟的一套，蓝强调 + 中性深灰。
    "one": {
        "name": "原子暗夜",
        "group": "深色",
        "bg": "#282C34", "surface": "#2C313A", "surface2": "#3A3F4B",
        "paper": "#FFFFFF",
        "line": "#3E4451", "line_strong": "#8F98AA",
        "text": "#ABB2BF", "text_muted": "#9DA5B4", "text_faint": "#7F8796",
        "accent": "#61AFEF", "accent_hover": "#74B9F1", "accent_press": "#4A96D4",
        "on_accent": "#282C34",
        "accent_text": "#61AFEF",
        "danger": "#F07178", "warn": "#E5C07B", "ok": "#98C379", "on_danger": "#14161A",
        "focus": "#61AFEF",
        "sel_bar": "#61AFEF", "sel_bg": "#3A3F4B",
        "shadow1": "#2C313A", "shadow2": "#3A3F4B", "shadow3": "#4A5160",
        "scrim": "#282C34",
        "doc_text": "#000000",
        "hair": "#2C313A", "tooltip_bg": "#21252B", "tooltip_fg": "#ABB2BF",
        "seg_on": "#3A3F4B", "field": "#3A3F4B", "accent_soft": "#2B3D54",
    },
}

# ---------------------------------------------------------------- 状态/柔和令牌（S11）
# 为什么不用手写十六进制：柔和色必须是「本主题语义色的浅/深一档」，
# 11 套主题 × 4 个语义色 = 44 个值手写必然会有几处跑偏，而且以后调主题要改 44 处。
# 这里按 surface 与语义色做插值，保证每个 soft 色都在本主题色系内，且换主题自动跟随。
#
# 混合比例：浅色主题往白里压得少一点（0.14），深色主题往深底里压得多一点（0.22）——
# 深底上同样的绝对差值看起来更弱，需要多给一点才「看得出是一块提示区」。
#
# 注意：**这段填充必须放在文件末尾**（`lerp_color` / `_hex_rgb` 定义之后），
# 因为它在模块导入时立即执行，早期位置会 NameError。
_SOFT_LIGHT = 0.14
_SOFT_DARK = 0.22


def _lum(hexcolor):
    """WCAG 相对亮度（0~1）。用于判深浅、算对比度，S07 也复用它判标题栏。"""
    def _ch(v):
        v = v / 255.0
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = _hex_rgb(hexcolor)
    return 0.2126 * _ch(r) + 0.7152 * _ch(g) + 0.0722 * _ch(b)


def relative_luminance(hexcolor):
    """对外暴露的相对亮度（S07 标题栏深浅判定按它，不再硬编码主题键）。"""
    return _lum(hexcolor)


def contrast_ratio(a, b):
    """两色的 WCAG 对比度（1~21）。测试与自检用。"""
    la, lb = _lum(a), _lum(b)
    if la < lb:
        la, lb = lb, la
    return (la + 0.05) / (lb + 0.05)


def _soft_of(surface, color, dark, text):
    """把语义色混进 surface 得到柔和底，并保证底上的正文仍 ≥4.5:1。

    为什么要收敛而不是固定比例：深色主题里语义色本身往往很亮（如 one 的 ok=#98C379），
    固定混 0.22 会把底抬成中灰绿，正文压到 3.75:1 就不合格了。
    这里从目标比例开始，不达标就按 0.7 递减，最多降到 0.05——
    宁可提示条淡一点，也不能让上面的字看不清（可访问性优先于装饰）。
    """
    t = _SOFT_DARK if dark else _SOFT_LIGHT
    best = lerp_color(surface, color, t)
    while t > 0.05 and contrast_ratio(text, best) < 4.5:
        t *= 0.7
        best = lerp_color(surface, color, t)
    return best


def _fill_state_tokens(t):
    """给一套主题补齐柔和/禁用/焦点令牌（就地写入，幂等）。"""
    dark = _lum(t["surface"]) < 0.5
    # 柔和底：提示条 / 表格斑马 / 选中软底 / 失败提示的底色
    t["ok_soft"] = _soft_of(t["surface"], t["ok"], dark, t["text"])
    t["warn_soft"] = _soft_of(t["surface"], t["warn"], dark, t["text"])
    t["danger_soft"] = _soft_of(t["surface"], t["danger"], dark, t["text"])
    t["info_soft"] = _soft_of(t["surface"], t["focus"], dark, t["text"])
    # 禁用态：底比正常略退一档，字降到 faint（WCAG 对禁用态豁免，但仍要可辨）
    t["disabled_bg"] = lerp_color(t["surface"], t["surface2"], 0.55)
    t["disabled_fg"] = t["text_faint"]
    # 焦点环：默认用 focus；高对比在下面统一覆盖成实色
    t["focus_ring"] = t["focus"]
    t["focus_width"] = 2
    return t


# 旧键名 → 新键名（同一值，不是第二套真相）
# S11：success_soft / warning_soft / danger_soft 以前被别名到**强色** ok/warn/danger，
# 名不副实——那三个是文字/描边用的强色，铺成底会把上面的字压得看不清。
# 现在指向真正的柔和令牌（下面填充完再建别名，顺序不能反）。
_ALIAS = {"border": "line", "border_strong": "line_strong",
          "success": "ok", "warning": "warn", "selection": "sel_bg",
          "success_soft": "ok_soft", "warning_soft": "warn_soft",
          "danger_soft": "danger_soft_hold"}   # danger_soft 本身是真令牌，不再别名到强色

THEMES["auto"] = dict(THEMES["gbold"])
THEMES["auto"]["name"] = "跟随系统"
THEMES["auto"]["group"] = "系统"
THEMES["auto_dark"] = dict(THEMES["dark"])   # 跟随系统落到深色时用这套

# 选单顺序：浅色 → 深色 → 无障碍 → 系统。键名是老设置文件里的持久值，不许改。
ORDER = (("gbold", "公文红调"), ("xuan", "宣纸文书"), ("glass", "玻璃拟态"),
         ("fluent", "流光蓝调"),
         ("dark", "深色空间"), ("nord", "北欧极光"), ("dracula", "德古拉紫"),
         ("catppuccin", "卡布奇诺"), ("one", "原子暗夜"),
         ("hc", "高对比度"), ("auto", "跟随系统"))
# 分组标签（设置页主题卡分节）
GROUP_ORDER = ("浅色", "深色", "无障碍", "系统")


def group_of(key):
    try:
        return (THEMES.get(key) or {}).get("group") or "浅色"
    except Exception:
        return "浅色"


def theme(key, system_dark=False):
    """取一套主题的实际色表；auto 按系统偏好落到浅色或深色"""
    if key == "auto":
        return dict(THEMES["auto_dark"] if system_dark else THEMES["auto"])
    return dict(THEMES.get(key) or THEMES["gbold"])


def contrast(pal):
    """高对比：描边转实色、次文提深一档、软阴影换成硬边。

    只改颜色的「强弱层次」，不动任何尺寸与字号——降级不得改变布局。
    """
    p = dict(pal)
    p["border"] = pal["text"]
    p["border_strong"] = pal["text"]
    p["hair"] = pal["border_strong"]
    p["text_muted"] = pal["text"]
    p["text_faint"] = pal["text_muted"]
    p["shadow1"] = pal["text"]
    p["shadow2"] = pal["text"]
    return p


def px(v, k=1.0):
    """设计像素 → 物理像素（125% 缩放下 k=1.25）"""
    return max(1, int(round(v * k)))


def space(role, k=1.0):
    return px(SPACE[SPACE_ROLE.get(role, "s3")], k)


def font(role):
    return TYPE.get(role, 12)


# 区域带：v5 新增的七个控件族用这一组高度/间距，不进 SPACE（那不是间距语义）。
ZONE = {
    "steps": 56,        # 步骤条
    "dot": 20,          # 步骤圆点
    "actions": 64,      # 动作条
    "tree_row": 24,     # 结构树行
    "tree_indent": 16,  # 结构树每级缩进
    "form_row": 34,     # 表单行
    "badge": 24,        # 徽标
    "hint": 36,         # 全局提示条
    "btn_w": 128,       # 主按钮最小宽
    "content_max": 1120 # 内容最大宽
}


def zone(name):
    return ZONE.get(name, 0)


# ---------------------------------------------------------------- 色值与圆角工具
def _hex_rgb(c):
    """#RRGGBB → (r,g,b)；坏值回落中灰"""
    try:
        c = (c or "").lstrip("#")
        if len(c) == 3:
            c = "".join(ch * 2 for ch in c)
        return (int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16))
    except Exception:
        return (128, 128, 128)


def _rgb_hex(rgb):
    return "#%02X%02X%02X" % tuple(max(0, min(255, int(round(v)))) for v in rgb)


def lerp_color(a, b, t):
    """两色线性插值，t∈[0,1]。悬停动效用——Tk 没有 CSS transition，只能逐帧刷。"""
    t = 0.0 if t < 0 else (1.0 if t > 1 else float(t))
    ra, rb = _hex_rgb(a), _hex_rgb(b)
    return _rgb_hex([ra[i] + (rb[i] - ra[i]) * t for i in range(3)])


def rounded_rect(canvas, x0, y0, x1, y1, r=6, fill="", outline="", width=1):
    """在 Canvas 上画圆角矩形（自绘控件用）。r 会被夹到半边长内。

    用 create_polygon + smooth 近似圆角；Tk 没有原生圆角矩形。
    """
    r = max(0, min(float(r), (x1 - x0) / 2.0, (y1 - y0) / 2.0))
    if r < 0.6:
        return canvas.create_rectangle(x0, y0, x1, y1, fill=fill,
                                       outline=outline, width=width)
    pts = [
        x0 + r, y0,
        x1 - r, y0,
        x1, y0, x1, y0 + r,
        x1, y1 - r,
        x1, y1, x1 - r, y1,
        x0 + r, y1,
        x0, y1, x0, y1 - r,
        x0, y0 + r,
        x0, y0, x0 + r, y0,
    ]
    return canvas.create_polygon(pts, smooth=True, splinesteps=12,
                                 fill=fill, outline=outline, width=width)


# ---------------------------------------------------------------- S03：主题风格令牌
# 颜色令牌解决「什么色」，THEME_STYLE 解决「怎么画形状与材质」。
# 硬约束：**所有个性画法只能画在既有控件边界内部**（Canvas 线/色块/高光），
# 不得改变 Frame/Label 的请求尺寸——否则 `ui_geometry` 的 11 主题 diff=0 就守不住。
_DEFAULT_STYLE = {
    "surface": "hairline",       # flat | hairline | glass | elevated | editor | high_contrast
    "radius": {"sm": 3, "md": 5, "lg": 8},   # 仅 Canvas 自绘物用
    "border": 1,                 # 1 | 2（仅 Canvas 内描边，不改 Frame 的 highlightthickness）
    "selection": "bar",          # bar | underline | pill | block
    "ornament": "rule",          # none | rule | paper_grain | glass_sheen | aurora | gutter | seal_stamp
    "icon": "line",              # line | fill | duotone
    "display_font": None,        # 仅品牌/页头装饰字；表单控件不得改字体
    "shadow": "none",            # none | hairline | layered
}

# 每套主题至少 2 个可辨认的签名元素（报告 8.4.3 表）。
THEME_STYLE = {
    # 公文红调：正式克制——小圆角、印泥红细线、左侧红条、无纹理无渐变
    # 签名元素：① 最小圆角（2/4/6，比默认再紧一档，方正）② seal_stamp 印章色块
    "gbold": {"surface": "hairline", "radius": {"sm": 2, "md": 4, "lg": 6},
              "border": 1, "selection": "bar", "ornament": "seal_stamp",
              "icon": "line", "display_font": None, "shadow": "none"},
    # 宣纸文书：暖纸底 + 宋体页头 + 极淡纸纹 + 下划线选中
    "xuan": {"surface": "flat", "radius": {"sm": 4, "md": 6, "lg": 10},
             "border": 1, "selection": "underline", "ornament": "paper_grain",
             "icon": "line", "display_font": "宋体", "shadow": "hairline"},
    # 玻璃拟态：大圆角 + 顶部高光 + pill 选中（不宣称真模糊）
    "glass": {"surface": "glass", "radius": {"sm": 8, "md": 12, "lg": 16},
              "border": 1, "selection": "pill", "ornament": "glass_sheen",
              "icon": "duotone", "display_font": None, "shadow": "layered"},
    # 流光蓝调：Windows 原生感——三级层次 + 底部蓝线选中 + 细分隔线
    "fluent": {"surface": "elevated", "radius": {"sm": 4, "md": 6, "lg": 8},
               "border": 1, "selection": "underline", "ornament": "none",
               "icon": "line", "display_font": None, "shadow": "hairline"},
    # 深色空间：低亮度分层 + 顶部红 hairline + 左侧红条
    # 签名元素：① surface=elevated（夜间靠明度分层，不靠阴影）② radius 5/7/9 比 gbold 柔一档
    "dark": {"surface": "elevated", "radius": {"sm": 5, "md": 7, "lg": 9},
             "border": 1, "selection": "bar", "ornament": "rule",
             "icon": "line", "display_font": None, "shadow": "none"},
    # 北欧极光：极光色带装饰 + pill 选中 + 细线图标
    "nord": {"surface": "hairline", "radius": {"sm": 4, "md": 6, "lg": 8},
             "border": 1, "selection": "pill", "ornament": "aurora",
             "icon": "line", "display_font": None, "shadow": "none"},
    # 德古拉紫：紫粉选中 + 大圆角 + 顶部紫 hairline
    "dracula": {"surface": "elevated", "radius": {"sm": 6, "md": 8, "lg": 10},
                "border": 1, "selection": "pill", "ornament": "rule",
                "icon": "line", "display_font": None, "shadow": "hairline"},
    # 卡布奇诺：最柔——最大圆角 + pill + 柔和状态底
    "catppuccin": {"surface": "elevated", "radius": {"sm": 8, "md": 10, "lg": 12},
                   "border": 1, "selection": "pill", "ornament": "none",
                   "icon": "duotone", "display_font": None, "shadow": "layered"},
    # 原子暗夜：编辑器感——紧致圆角 + 左侧蓝线 + 基本关阴影
    "one": {"surface": "editor", "radius": {"sm": 3, "md": 4, "lg": 6},
            "border": 1, "selection": "bar", "ornament": "gutter",
            "icon": "line", "display_font": None, "shadow": "none"},
    # 高对比度：0 圆角、2px 实色边、focus 3px、fill 图标、无纹理无阴影
    "hc": {"surface": "high_contrast", "radius": {"sm": 0, "md": 0, "lg": 0},
           "border": 2, "selection": "block", "ornament": "none",
           "icon": "fill", "display_font": None, "shadow": "none"},
}


def theme_style(key):
    """取某套主题的风格令牌；未配字段回落到 DEFAULT。auto 继承其基础主题。"""
    base = "gbold" if key == "auto" else key
    st = dict(_DEFAULT_STYLE)
    st.update(THEME_STYLE.get(base) or {})
    # radius 是嵌套 dict，整体替换（不做逐键合并，避免 sm 继承而 md 不继承的混乱）
    st["radius"] = dict((THEME_STYLE.get(base) or {}).get("radius")
                        or _DEFAULT_STYLE["radius"])
    # S12：图标风格对外统一叫 icon_style（报告用词）；内部沿用老字段 icon，
    # 两个名字永远同值，老调用点不用改。
    st["icon_style"] = st.get("icon", "line")
    return st


def icon_style(key):
    """图标风格：line（线稿）/ fill（实心，高对比强制）/ duotone（双色）"""
    return theme_style(key)["icon_style"]


def style_radius(key, size="md"):
    return theme_style(key)["radius"].get(size, 4)


# ---------------------------------------------------------------- 导入时填充（必须最后）
for _k, _t in THEMES.items():
    _fill_state_tokens(_t)
    _t.setdefault("group", "浅色" if _k in ("gbold", "xuan", "glass", "fluent") else
                  ("无障碍" if _k == "hc" else "深色"))

# 高对比：soft 底不能用淡色（黑底上一块淡红反而破坏高对比），改成极深且带色相
THEMES["hc"].update({"ok_soft": "#0A1F14", "warn_soft": "#241D00",
                     "danger_soft": "#2A0B08", "info_soft": "#001A22",
                     "disabled_bg": "#141414", "disabled_fg": "#BDBDBD",
                     "focus_width": 3})

# 别名要在填充之后建：danger_soft 现在本身就是真令牌，不能再指向强色 danger
for _k, _t in THEMES.items():
    for _old, _new in _ALIAS.items():
        if _new in _t:
            _t[_old] = _t[_new]

# auto / auto_dark 是从基础主题 dict() 复制出来的，建立时间早于上面的填充，
# 拿不到 soft 令牌——这里重新同步一次，保证「跟随系统」也有完整令牌。
THEMES["auto"] = dict(THEMES["gbold"])
THEMES["auto"]["name"] = "跟随系统"
THEMES["auto"]["group"] = "系统"
THEMES["auto_dark"] = dict(THEMES["dark"])
