# -*- coding: utf-8 -*-
"""顶部流程节点条（Stepper）——v6 重做件。

取代 v5 的「圆点 20 + 三段标签 + 只许往回点」旧实现。对外只有四个动作：

    set_step(k)       0/1/2；k == 3 表示全部走完
    set_error(k|None) 第 k 步出错（空心 danger + danger 序号）
    set_busy(True/False)
    refresh_theme()   换主题后重画

四态由 `_state(i)` 唯一推导，别处不许再判一次：

    wait     空心 line_strong + 序号 text_faint
    process  实心 accent + on_accent 序号加粗 + 标签 text 加粗
    finish   实心 accent + 勾（三点折线，不是字符）+ 标签 text_muted
    error    空心 danger + danger 序号加粗 + danger 标签

几何（设计像素，px 换算；std / cmp 两档）：

    条高 56/48   圆径 28/24   连接线 2   圆与标签间距 8/6   左右 pad 40/24
    圆心 y = 2 + 圆径/2；标签在圆下 gap 处起；底部 1px line 只画在内容区内
    三点 x_i = pad + (i+0.5)(W-2·pad)/3，等距
    热区宽 44，上边 = 圆心−16，下边 = 标签下沿 + 4

不做：光晕、投影、脉冲、放大当前圆、旋转、渐变、动画。只 itemconfig 单个圆，
不 delete("all")——那样 hover 会闪（本实现的 hover 走整条重画，但不动几何，
因此不闪；像素断言在 stepper_test.py）。
"""
import tkinter as tk
import tkinter.font as tkfont

# 两档尺寸（设计像素）
# v3.7.2 重做：原来「圆 + 标签 + 底下一整条横线 + 当前项下划线」四层叠在一起，
# 标签下沿能压到画布底边那条线上，视觉上就是"节点和横条重叠"。现在：
#   · 不再画整条底线，只留节点之间的一根连接线（就是进度本身）
#   · 标签下移、下划线取消，改用「当前项标签变粗 + 变深」表达
#   · 条高按「圆 y + 标签 两行高」算足，任何一档都不会压边
TIERS = {
    "std": {"h": 92, "d": 34, "pad": 46, "gap": 9, "num": 15, "lbl": 14, "hot": 56, "line": 19},
    "cmp": {"h": 84, "d": 30, "pad": 28, "gap": 8, "num": 14, "lbl": 13, "hot": 52, "line": 18},
}
# 内容区最宽：窗口拉到 1920，四个点不能散到屏幕两头；超出的宽度均分成左右留白，
# 于是「最大化之后节点不居中」这条自然消失（不是因为没铺满，而是因为限宽后居中）。
MAX_CONTENT = 980
CHECK = ((-5, -1), (-1.5, 3), (5, -4))   # 勾：相对圆心的三点折线（按 28 圆设计，按圆径等比）


def tier_of(design_w):
    """响应式三档：≥1040 标准 / 880–1039 紧凑 / <880 只显当前标签

    原先还有一档「<700 无标签」，但主窗 minsize=900，这一档在真机上永远到不了——
    测不到的分支就是没验证过的分支，v8 按评审意见删掉，三档全部落在可测区间内。
    标准档门槛从 1200 降到 1040：默认窗宽 1108 扣掉两侧留白后节点条只有约 1052 设计像素，
    原来一律落进紧凑档，等于标准档在生产里永远看不到（基准几何 257/692/1126 正是标准档）。"""
    if design_w >= 1040:
        return "std"
    if design_w >= 880:
        return "cmp"
    return "cur"


class Stepper(tk.Canvas):
    """三节点、四态、44 热区。整条一个 Canvas，节点各自一个热区。"""

    def __init__(self, master, app, names, on_jump=None, **kw):
        self.app = app
        self.px = app.px
        self.sw = self._stroke  # 描边用它：向上取整，见 _stroke
        self.names = tuple(names)
        self.on_jump = on_jump
        self.step = 0
        self.error = None
        self.busy = False
        self.tier = "std"
        self.pal = app._pal()
        self._hover = -1
        self._focus = -1
        self._geo = {}
        self._nodes = []
        self.geo_ok = False

        super().__init__(master, bg=self.pal["bg"], highlightthickness=0, bd=0,
                         height=self.px(TIERS["std"]["h"]), takefocus=0, **kw)
        self._mk_fonts()
        self.bind("<Configure>", lambda e: self._on_configure())
        self.bind("<FocusIn>", self._on_focus_change)
        self.bind("<FocusOut>", self._on_focus_change)
        self.bind("<Key-Return>", self._key_act)
        self.bind("<Key-space>", self._key_act)

    # ---------------------------------------------------------------- 字体（预建，不每次 new）
    def _stroke(self, v):
        """描边宽度（物理像素）：向上取整。
        125% 缩放下 px(2) 四舍五入回 2，实际只有 1.6 设计像素，连接线肉眼比设计细一档；
        向上取整后是 3 物理 = 2.4 设计，宁可多半像素也不掉一档。"""
        try:
            s = float(getattr(self.app, "S", 1.0))
        except Exception:
            s = 1.0
        return max(1, int(-(-v * s // 1)))

    def _mk_fonts(self):
        base = getattr(self.app, "f_ui_s", None)
        if isinstance(base, tuple) and base:
            fam = base[0]
        else:
            fam = "TkDefaultFont"
        self._fonts = {}
        for g in TIERS.values():
            for size in (g["num"], g["lbl"]):
                for weight in ("normal", "bold"):
                    self._fonts[(size, weight)] = tkfont.Font(family=fam, size=-size,
                                                              weight=weight)

    def _font(self, size, weight):
        return self._fonts.get((size, weight)) or self._fonts[(12, "normal")]

    def _spec(self):
        """当前档位的尺寸表（cur/none 用 cmp 的尺寸，只是标签显隐不同）"""
        return TIERS["std"] if self.tier == "std" else TIERS["cmp"]

    # ---------------------------------------------------------------- 对外
    def bar_height(self):
        return self._spec()["h"]

    def set_step(self, k):
        k = max(0, min(int(k), len(self.names)))
        if k == self.step and self.geo_ok:
            return
        self.step = k
        if self.error is not None and k > self.error:
            self.error = None
        self.refresh(full=not self.geo_ok)

    def set_error(self, k):
        self.error = None if k is None else int(k)
        self.refresh(full=False)

    def set_busy(self, on):
        on = bool(on)
        if on == self.busy:
            return
        self.busy = on
        self.refresh(full=False)

    def refresh_theme(self):
        self.pal = self.app._pal()
        self.configure(bg=self.pal["bg"])
        self._mk_fonts()
        self.refresh(full=True)

    # ---------------------------------------------------------------- 重画入口
    def _on_configure(self):
        old = self.tier
        w = self.winfo_width()
        self.tier = tier_of(w / max(getattr(self.app, "S", 1.0), 0.1))
        # 宽度变了就必须重量：只按档位判「要不要重排」会让最大化/还原后
        # 仍按旧宽度落点，节点缩在左半边（v3.5 实测截图正是这样）。
        moved = abs(getattr(self, "_geo", {}).get("W", -1) - w) > 0.5
        full = (not self.geo_ok) or (old != self.tier) or moved
        self.refresh(full=full)

    def refresh(self, full=True):
        w, h = self.winfo_width(), self.winfo_height()
        if w < 40 or h < 16:
            return
        g = self._spec()
        k = self.px(1)
        if full or not self.geo_ok:
            self._layout(w, g)
            self.geo_ok = True
        self._paint(g, k)

    # ---------------------------------------------------------------- 几何
    def _layout(self, W, g):
        n = len(self.names)
        pad = self.px(g["pad"])
        d = self.px(g["d"])
        cap = self.px(MAX_CONTENT)
        ww = min(W, cap) if cap > 0 else W
        x0 = (W - ww) / 2.0
        # 竖直方向：圆离顶一点留白 → 圆下方 gap → 标签 → 标签下方留白。
        # 三段相加必须等于条高，否则标签会被画布底边裁掉（旧版就是这样压出重叠感的）。
        top = self.px(9)
        r = d / 2.0
        cy = top + r
        label_y = cy + r + self.px(g["gap"])
        self._geo = {"W": W, "CW": ww, "X0": x0, "H": self.px(g["h"]), "pad": pad, "d": d,
                     "cy": cy, "label_y": label_y,
                     "label_line": self.px(g["line"]),
                     "w": (ww - 2 * pad) / float(n), "n": n}
        self._nodes = [{"x": x0 + pad + (i + 0.5) * (ww - 2 * pad) / float(n)}
                       for i in range(n)]

    @property
    def geo(self):
        return dict(self._geo)

    def node_x(self):
        return [n["x"] for n in self._nodes]

    def state_of(self, i):
        return self._state(i)

    # ---------------------------------------------------------------- 状态
    def _state(self, i):
        if self.error is not None and i == self.error:
            return "error"
        if i < self.step:
            return "finish"
        if i == self.step:
            return "process"
        return "wait"

    def clickable(self, i):
        return (not self.busy) and i < self.step

    # ---------------------------------------------------------------- 绘制
    def _paint(self, g, k):
        pal = self.pal
        geo = self._geo
        if not geo:
            return
        self.delete("all")
        W, H = geo["W"], geo["H"]
        cy, d, pad = geo["cy"], geo["d"], geo["pad"]
        r = d / 2.0
        bg = pal["bg"]
        num_font = self._font(g["num"], "normal")
        num_bold = self._font(g["num"], "bold")
        lbl_font = self._font(g["lbl"], "normal")
        lbl_bold = self._font(g["lbl"], "bold")
        lw = max(1, self.px(1))
        lw2 = self.sw(2)

        # 连接线：只画在相邻两节点之间，先铺一条浅底轨，再把"已走过"的那几段染成主色。
        # 旧版在画布最底下还画了一条整宽的 1px 横线，与标签下沿贴在一起，看着像重叠。
        x0 = geo.get("X0", 0)
        cw = geo.get("CW", W)
        if self._nodes:
            self.create_line(self._nodes[0]["x"], cy, self._nodes[-1]["x"], cy,
                             fill=pal["line"], width=lw, capstyle="round", tags="track")

        show_lbl = self.tier in ("std", "cmp", "cur")
        for i, node in enumerate(self._nodes):
            x = node["x"]
            st = self._state(i)

            # 热区先画、且用底色填实：Tk 里 fill="" 的矩形不接鼠标事件，
            # 之前用透明矩形做热区，等于三个节点全都点不动（v6 自测抓到）。
            if not self.busy:
                half = self.px(g["hot"]) / 2.0
                self.create_rectangle(x - half, cy - r - self.px(6),
                                      x + half, geo["label_y"] + geo["label_line"] + self.px(5),
                                      fill=bg, outline="",
                                      tags=("hit%d" % i, "hot%d" % i))
                self.tag_bind("hit%d" % i, "<Button-1>", lambda e, j=i: self._jump(j))
                self.tag_bind("hit%d" % i, "<Enter>", lambda e, j=i: self._enter(j))
                self.tag_bind("hit%d" % i, "<Leave>", lambda e, j=i: self._leave(j))

            if i:
                lx = self._nodes[i - 1]["x"] + r + self.px(g["gap"])
                rx = x - r - self.px(g["gap"])
                left = self._state(i - 1)
                col = pal["accent"] if left == "finish" else (
                    pal["danger"] if left == "error" else pal["line"])
                if self.busy:
                    col = pal["line"]
                self.create_line(lx, cy, rx, cy, fill=col, width=lw2,
                                 capstyle="round", tags=("conn%d" % i,))

            fill, outline, width, num_fg, num_f, lbl_fg, lbl_f = \
                self._colors(i, g, num_font, num_bold, lbl_font, lbl_bold)

            if i == self._focus:
                self.create_oval(x - r - self.px(3), cy - r - self.px(3),
                                 x + r + self.px(3), cy + r + self.px(3),
                                 outline=pal["focus"], width=self.sw(2), tags="focusring")
            self.create_oval(x - r, cy - r, x + r, cy + r, fill=fill or bg,
                             outline=outline, width=width, tags=("node%d" % i, "hit%d" % i))
            if st == "finish":
                s = d / 28.0
                pts = []
                for dx, dy in CHECK:
                    pts += [x + dx * s * self.px(1), cy + dy * s * self.px(1)]
                self.create_line(*pts, fill=bg if self.busy else pal["on_accent"],
                                 width=self.sw(2), capstyle="round", joinstyle="round",
                                 tags=("check%d" % i, "hit%d" % i))
            else:
                self.create_text(x, cy, text=str(i + 1), font=num_f, fill=num_fg,
                                 tags=("num%d" % i, "hit%d" % i))

            if show_lbl and (self.tier != "cur" or i == self.step):
                ly = geo["label_y"]
                # 只有"当前这一步"的标签用主色加粗，其余用中性灰：
                # 旧版给当前项额外画一条下划线，正好压在字底，读起来像删除线。
                self.create_text(x, ly, text=self.names[i], font=lbl_f, fill=lbl_fg,
                                 anchor="n", tags=("lbl%d" % i, "hit%d" % i))

        if self.step > 0 and not self.busy:
            self.configure(takefocus=1)
        else:
            self.configure(takefocus=0)

    def _colors(self, i, g, num_font, num_bold, lbl_font, lbl_bold):
        """节点四态 + busy + hover 的取色，_paint 与 hover 复用。"""
        pal, lw = self.pal, max(1, self.px(1))
        st = self._state(i)
        # 未走到的步骤：圈用 line_strong 的实描边、字与标签用 text_muted。
        # 原先是 text_faint，在纸上几乎看不见（评审第一条就是「节点看不清」）。
        fill, outline = "", pal["line_strong"]
        width = self.sw(1) if self.tier == "std" else lw
        num_fg, num_f = pal["text_muted"], num_font
        lbl_fg, lbl_f = pal["text_muted"], lbl_font
        if st == "process":
            fill, outline = pal["accent"], pal["accent"]
            num_fg, num_f = pal["on_accent"], num_bold
            lbl_fg, lbl_f = pal["text"], lbl_bold
        elif st == "finish":
            fill, outline = pal["accent"], pal["accent"]
            lbl_fg, lbl_f = pal["text"], lbl_font
        elif st == "error":
            outline = pal["danger"]
            width = self.sw(2)
            num_fg, num_f = pal["danger"], num_bold
            lbl_fg, lbl_f = pal["danger"], lbl_bold
        if self.busy:
            fill = pal["text_faint"] if st in ("process", "finish") else ""
            outline = pal["text_faint"]
            num_fg = pal["bg"]
            lbl_fg = pal["text_faint"]
        if i == self._hover and self.clickable(i):
            fill, outline = pal["accent_hover"], pal["accent_hover"]
            lbl_fg = pal["text"]
        return fill, outline, width, num_fg, num_f, lbl_fg, lbl_f

    def _hover_apply(self, i):
        """只改颜色，不重建图元：热区绑定在 <Enter> 里，重画会把 current 项删掉，
        Tk 随即重新挑项再次派发 <Enter>，形成死循环（v6 自测里表现为卡死）。"""
        if not self._geo:
            return
        g = self._spec()
        num_font = self._font(g["num"], "normal")
        num_bold = self._font(g["num"], "bold")
        lbl_font = self._font(g["lbl"], "normal")
        lbl_bold = self._font(g["lbl"], "bold")
        st = self._state(i)
        fill, outline, width, num_fg, num_f, lbl_fg, lbl_f = \
            self._colors(i, g, num_font, num_bold, lbl_font, lbl_bold)
        try:
            self.itemconfigure("node%d" % i, fill=fill or self.pal["bg"],
                               outline=outline, width=width)
            tag = "check%d" % i if st == "finish" else "num%d" % i
            if tag.startswith("check"):
                self.itemconfigure(tag, fill=self.pal["bg"] if self.busy else self.pal["on_accent"])
            else:
                self.itemconfigure(tag, fill=num_fg, font=num_f)
            self.itemconfigure("lbl%d" % i, fill=lbl_fg, font=lbl_f)
        except tk.TclError:
            pass

    # ---------------------------------------------------------------- 交互
    def _enter(self, i):
        if self._hover == i:
            return "break"
        old = self._hover
        self._hover = i
        self.configure(cursor="hand2" if self.clickable(i) else "arrow")
        if old >= 0 and old != i:            # 先复原上一个，再染当前
            keep, self._hover = self._hover, old
            self._hover_apply(old)
            self._hover = keep
        self._hover_apply(i)
        return "break"

    def _leave(self, i):
        if self._hover != i:
            return "break"
        self._hover = -1
        self.configure(cursor="arrow")
        self._hover_apply(i)
        return "break"

    def _jump(self, i):
        if self.busy or i >= self.step:
            return "break"
        self._hover = -1
        if self.on_jump:
            self.on_jump(i)
        return "break"

    def _key_act(self, e=None):
        i = self._focus
        if i is not None and i >= 0 and self.clickable(i):
            self._jump(i)
        return "break"

    def _on_focus_change(self, e=None):
        w = self.focus_get()
        self._focus = (self.step - 1) if (w is self and self.step > 0) else -1
        self.refresh(full=False)


