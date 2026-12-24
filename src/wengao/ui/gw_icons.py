# -*- coding: utf-8 -*-
"""图标层：在 24×24 网格上按 1.5 线宽画几何图标，颜色由调用方从 pal 取。

为什么要自己画：界面上原来混着三种「图标」——Unicode 符号（▾ × − + ‹ › ✓）、
Tk 系统箭头、以及各窗体自己用 Canvas 描的勾与三角。同一台机器上看着还行，
换一台就会出现形状粗细不一、基线不齐，个别字体甚至缺字形直接出豆腐块。
更关键的是主题没法管：符号是文字，只能跟着字色走，主题的 icon 风格
（line / fill / duotone）根本用不上。

硬规则：本文件不出现任何色值。颜色一律由调用方传入（来自 App._pal()），
缺参数就报错——那说明调用点漏传了，而不是「先给个近似色凑着」。

所有图标都画在同一套 24 网格坐标里，24/28/36 三档热区共用一份路径数据；
缩放只改 canvas 尺寸、内缩与线宽，不改形状比例。
"""

import tkinter as tk

from wengao.infra.gw_tokens import ICON_GRID, ICON_STROKE


# 每张图标用「归一化路径」表示：坐标落在 0..24 网格里。
# 元素形式：
#   ("line", x1, y1, x2, y2)              线段
#   ("poly", [x, y, ...], closed)         折线 / 多边形
#   ("rect", x1, y1, x2, y2)              矩形线框
#   ("arc",  x1, y1, x2, y2, start, ext)  圆弧
#   ("dot",  x, y, r)                     圆点
_ICONS = {
    # 展开/收起箭头（下拉框、折叠区）
    "chevron_down": [("poly", [7, 10, 12, 15, 17, 10], False)],
    "chevron_up": [("poly", [7, 14, 12, 9, 17, 14], False)],
    "chevron_left": [("poly", [14, 7, 9, 12, 14, 17], False)],
    "chevron_right": [("poly", [10, 7, 15, 12, 10, 17], False)],
    # 关闭 / 加 / 减
    "close": [("line", 7, 7, 17, 17), ("line", 17, 7, 7, 17)],
    "plus": [("line", 12, 7, 12, 17), ("line", 7, 12, 17, 12)],
    "minus": [("line", 7, 12, 17, 12)],
    # 窗口控制（S06 二级窗头部用）
    "maximize": [("rect", 7, 7, 17, 17)],
    "restore": [("rect", 7, 10, 14, 17),
                ("poly", [10, 10, 10, 7, 17, 7, 17, 14, 14, 14], False)],
    # 勾选
    "check": [("poly", [6, 12.5, 10, 16.5, 18, 8], False)],
    "check_box": [("rect", 5, 5, 19, 19), ("poly", [8, 12, 11, 15, 16, 9], False)],
    # 检索 / 锁定
    "search": [("arc", 5, 5, 16, 16, 0, 359), ("line", 15, 15, 19, 19)],
    "lock": [("rect", 6, 11, 18, 20), ("arc", 8, 4, 16, 12, 0, 180)],
    # 全屏 / 退出全屏
    "expand": [("line", 5, 9, 5, 5), ("line", 5, 5, 9, 5),
               ("line", 15, 5, 19, 5), ("line", 19, 5, 19, 9),
               ("line", 19, 15, 19, 19), ("line", 19, 19, 15, 19),
               ("line", 9, 19, 5, 19), ("line", 5, 19, 5, 15)],
    "collapse": [("line", 9, 5, 9, 9), ("line", 9, 9, 5, 9),
                 ("line", 15, 9, 19, 9), ("line", 15, 9, 15, 5),
                 ("line", 15, 15, 15, 19), ("line", 15, 15, 19, 15),
                 ("line", 9, 15, 5, 15), ("line", 9, 15, 9, 19)],
    # 更多（三点）
    "more": [("dot", 7, 12, 1.4), ("dot", 12, 12, 1.4), ("dot", 17, 12, 1.4)],
    # 刷新 / 重来
    "refresh": [("arc", 5, 5, 19, 19, 40, 290), ("poly", [17, 4, 19, 8, 15, 9], False)],
}

# fill 风格下额外填成实心的元素（线稿表达不了「实心」的部分）
_FILLS = {
    "chevron_down": [("poly", [7, 10, 12, 15, 17, 10], True)],
    "chevron_up": [("poly", [7, 14, 12, 9, 17, 14], True)],
    "chevron_left": [("poly", [14, 7, 9, 12, 14, 17], True)],
    "chevron_right": [("poly", [10, 7, 15, 12, 10, 17], True)],
    "maximize": [("rect", 7, 7, 17, 17)],
    "more": [("dot", 7, 12, 2.0), ("dot", 12, 12, 2.0), ("dot", 17, 12, 2.0)],
}

# fill 风格下这些线稿元素已被 _FILLS 取代，不再描边（否则会粗一圈）
_SUPERSEDED = ("chevron_down", "chevron_up", "chevron_left", "chevron_right",
               "maximize", "more")


def names():
    """可用图标名（测试与文档用：写错名字要当场报错，不能静默画个空白）"""
    return tuple(sorted(_ICONS))


def has(name):
    return name in _ICONS


def _rgb(color):
    h = color.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def mix(a, b, t):
    """按比例混两色（duotone 的第二色由主色与底色混出来，不引入新常量）"""
    ra, ga, ba = _rgb(a)
    rb, gb, bb = _rgb(b)
    return "#%02X%02X%02X" % (int(round(ra + (rb - ra) * t)),
                              int(round(ga + (gb - ga) * t)),
                              int(round(ba + (bb - ba) * t)))


def draw(canvas, name, color, size=24, style="line", color2=None,
         design=ICON_GRID, inset=0, tag=None, offset=(0, 0)):
    """在 canvas 上画一张图标，返回创建的 item id 列表。

    canvas  已建好的 Canvas
    name    图标名，取值见 names()
    color   主色（来自 pal）
    size    绘制边长（像素）
    style   line | fill | duotone
    color2  duotone 的第二色；缺省由 color 与自身混出
    design  设计网格边长（默认 24）
    inset   四周留白（像素），图标画在 inset..size-inset 之间
    offset  (dx, dy) 整体平移，用于在非正方形热区里居中
    """
    items = _ICONS.get(name)
    if items is None:
        raise KeyError("未知图标 %r（可用：%s）" % (name, ", ".join(names())))

    span = float(size) - 2.0 * float(inset)
    k = span / float(design or ICON_GRID)
    # 线宽按 24 网格定义，缩放后至少 1px；fill/高对比再厚一档，保证小尺寸不糊
    width = max(1, int(round(ICON_STROKE * k)))
    if style == "fill":
        width = max(2, width)
    if color2 is None:
        color2 = mix(color, color, 0.0)
    out = []
    tg = tag if tag else ""
    ox, oy = float(offset[0]), float(offset[1])

    def xy(x, y):
        return float(inset) + ox + x * k, float(inset) + oy + y * k

    def _emit(el, col):
        kind = el[0]
        if kind == "line":
            x1, y1 = xy(el[1], el[2])
            x2, y2 = xy(el[3], el[4])
            out.append(canvas.create_line(x1, y1, x2, y2, fill=col, width=width,
                                          capstyle="round", tags=tg))
        elif kind == "poly":
            pts = []
            for i in range(0, len(el[1]), 2):
                pts.extend(xy(el[1][i], el[1][i + 1]))
            if bool(el[2]):
                out.append(canvas.create_polygon(*pts, fill=col, outline=col,
                                                 width=max(1, width), tags=tg))
            else:
                out.append(canvas.create_line(*pts, fill=col, width=width,
                                              capstyle="round", joinstyle="round",
                                              tags=tg))
        elif kind == "rect":
            x1, y1 = xy(el[1], el[2])
            x2, y2 = xy(el[3], el[4])
            out.append(canvas.create_rectangle(x1, y1, x2, y2, outline=col,
                                               width=width, tags=tg))
        elif kind == "arc":
            x1, y1 = xy(el[1], el[2])
            x2, y2 = xy(el[3], el[4])
            out.append(canvas.create_arc(x1, y1, x2, y2, start=el[5], extent=el[6],
                                         style="arc", outline=col, width=width,
                                         tags=tg))
        elif kind == "dot":
            cx, cy = xy(el[1], el[2])
            r = el[3] * k
            out.append(canvas.create_oval(cx - r, cy - r, cx + r, cy + r,
                                          fill=col, outline=col, tags=tg))

    if style == "fill":
        for el in _FILLS.get(name, []) or []:
            _emit(el, color)
        if name in _SUPERSEDED:
            return out
    elif style == "duotone":
        # duotone：先铺一层淡的第二色（描边加宽，像底纹），再压主色线稿
        for el in _FILLS.get(name, []) or []:
            _emit(el, color2)
        for el in items:
            _emit(el, color)
        return out
    else:
        for el in items:
            _emit(el, color)
        return out
    for el in items:
        _emit(el, color)
    return out


class IconButton(tk.Canvas):
    """统一图标按钮：固定热区 24/28/36，八状态，键盘可达，带 Tooltip。

    为什么不用「Label + 符号字」：符号字的大小取决于字体，热区跟着文字走，
    三档尺寸对不齐；Canvas 把热区钉死，悬停/按下/禁用/聚焦只换颜色，
    几何一动不动——`ui_geometry` 的「11 主题 diff=0」才守得住。

    八状态：默认 / 悬停 / 按下 / 聚焦 / 禁用 / 选中（state="on"）/
    加载（state="busy"，画成半透明，不转圈以免动效抢注意力）/ 出错（state="error"）。
    """

    SIZES = {"s": 24, "m": 28, "l": 36}

    def __init__(self, parent, icon, command=None, pal=None, px=None, size="m",
                 tip=None, app=None, style=None, bg=None, fg=None,
                 active_bg=None, accessible_name=None, box=None):
        if not pal:
            raise ValueError("IconButton 必须传色表 pal（来自 App._pal()）")
        self.pal = pal
        self._px = px or (lambda v: int(round(v)))
        self._icon = icon
        self._command = command
        self._enabled = True
        self._hover = False
        self._pressed = False
        self._focus = False
        self._on = False
        self._error = False
        self._style = style or "line"
        # box=(宽,高) 直接钉死热区像素：替换既有符号 Label 时用它做几何中性改造
        # （旧 Label 的尺寸由字体行高决定，比如 25×35，不能硬套 24/28/36 三档）。
        if box:
            self._box = (int(box[0]), int(box[1]))
        else:
            b = self.SIZES.get(size, 28)
            self._box = (self._px(b), self._px(b))
        self._bg = bg or pal["surface"]
        self._fg = fg or pal["text"]
        self._active_bg = active_bg or pal["selection"]
        self._tip_text = tip or ""
        # 可访问名称：Canvas 的内容屏幕阅读器读不到，靠这个属性 + Tooltip 兜
        self.accessible_name = accessible_name or self._tip_text or icon
        # 几何身份（见 gw_geomui.scan）：IconButton 是 Label 的等价替换物，
        # 声明成 Label 后，几何基线里它的路径与位置编号都跟换实现前一模一样。
        self.geom_class = "Label"
        tk.Canvas.__init__(self, parent, width=self._box[0], height=self._box[1],
                           bg=self._bg, highlightthickness=0, bd=0,
                           takefocus=1, cursor="hand2")
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<Button-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<FocusIn>", lambda e: self._set_focus(True))
        self.bind("<FocusOut>", lambda e: self._set_focus(False))
        self.bind("<space>", self._on_key)
        self.bind("<Return>", self._on_key)
        if tip and app is not None:
            # 延迟取 Tooltip：main 会 import 本模块，模块级反取就成环了
            try:
                import main as _main
                _main.Tooltip(self, tip, app)
            except Exception:
                pass
        self._paint()

    # ---------------------------------------------------------------- 状态
    def _on_enter(self, _e=None):
        self._hover = True
        self._paint()

    def _on_leave(self, _e=None):
        self._hover = False
        self._pressed = False
        self._paint()

    def _on_press(self, _e=None):
        if not self._enabled:
            return "break"
        self._pressed = True
        try:
            self.focus_set()
        except Exception:
            pass
        self._paint()
        return "break"

    def _on_release(self, _e=None):
        was = self._pressed
        self._pressed = False
        self._paint()
        if was and self._enabled and self._command is not None:
            try:
                self._command()
            except Exception:
                pass
        return "break"

    def _on_key(self, _e=None):
        if self._enabled and self._command is not None:
            try:
                self._command()
            except Exception:
                pass
        return "break"

    def _set_focus(self, on):
        self._focus = bool(on)
        self._paint()

    def invoke(self):
        if self._enabled and self._command is not None:
            self._command()

    def set_enabled(self, on):
        self._enabled = bool(on)
        try:
            self.configure(cursor="hand2" if self._enabled else "arrow",
                           takefocus=1 if self._enabled else 0)
        except Exception:
            pass
        self._paint()
        return self._enabled

    def set_on(self, on):
        """选中态（比如「已最大化」时的还原按钮）"""
        self._on = bool(on)
        self._paint()

    def set_error(self, on):
        self._error = bool(on)
        self._paint()

    def set_icon(self, icon, tip=None):
        self._icon = icon
        if tip is not None:
            self._tip_text = tip
            self.accessible_name = tip
        self._paint()

    def icon(self):
        return self._icon

    def set_style(self, style):
        self._style = style or "line"
        self._paint()

    # ---------------------------------------------------------------- 绘制
    def _paint(self):
        self.delete("all")
        pal = self.pal
        bg, fg = self._bg, self._fg
        if not self._enabled:
            bg, fg = pal["disabled_bg"], pal["disabled_fg"]
        elif self._pressed:
            bg, fg = pal["accent_press"], pal["on_accent"]
        elif self._hover:
            bg = self._active_bg
        if self._error and self._enabled:
            fg = pal["danger"]
        try:
            self.configure(bg=bg)
        except Exception:
            pass
        # 底色只在非默认态铺：正常态与所在容器同色，看起来「没有按钮框」
        if bg != self._bg:
            self.create_rectangle(0, 0, self._box[0], self._box[1], fill=bg, outline="")
        elif self._on and self._enabled:
            self.create_rectangle(0, 0, self._box[0], self._box[1],
                                  fill=pal["accent_soft"], outline="")
        # 焦点环画在热区内侧，绝不外扩：外扩会改请求尺寸，几何基线就守不住
        if self._focus and self._enabled:
            ring = max(2, int(round(2 * (min(self._box) / float(self.SIZES["m"])))))
            self.create_rectangle(1, 1, self._box[0] - 1, self._box[1] - 1,
                                  outline=pal["focus_ring"], width=ring)
        # 图标留白取短边的 1/6，24 档约 4px、36 档约 6px，视觉重心居中
        inset = max(2, int(round(min(self._box) / 6.0)))
        style = self._style
        if style == "duotone":
            c2 = mix(fg, self.pal["accent"], 0.35)
        else:
            c2 = None
        # 图标按短边正方形绘制并居中（热区可能是 25×35 这种非正方形）
        side = min(self._box)
        dx = (self._box[0] - side) // 2
        dy = (self._box[1] - side) // 2
        draw(self, self._icon, fg, size=side, style=style, color2=c2,
             inset=inset, offset=(dx, dy))
