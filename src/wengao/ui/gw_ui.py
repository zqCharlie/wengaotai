# -*- coding: utf-8 -*-
"""自绘控件：下拉、滚动条、提示条。

为什么要有这个文件：ttk 的 Combobox / Scrollbar 在深色主题下仍是系统配色，
一块白底或一条灰条会直接破掉整屏的色。系统对话框（messagebox）同理。
这里用 tk 的原语自己画，颜色全部由调用方传入（来自 gw_tokens 的色表），
所以全部主题（含深色、高对比）都不用再写第二套分支。

硬规则：本文件不出现任何色值。要什么颜色就向 pal 取，缺键就报错——
那说明调用方漏传了，而不是「先给个近似色凑着」。

约定：这些类只画自己，不读写任何业务状态，也不知道「规则」「标准」是什么。
"""

import tkinter as tk
import tkinter.font as tkfont

from wengao.ui import gw_icons as icons
from wengao.infra import gw_tokens as T

# 图标的风格按当前主题取（高对比主题统一 fill 加粗）。这里只在建控件时读一次，
# 换主题会整窗重建，所以不需要监听主题变化。
T_ICON_STYLE = "line"


_SPACE = {'s1': 4, 's2': 8, 's3': 12, 's4': 16, 's5': 24, 's6': 32, 's7': 48, 's8': 64}


def _sp(px, role):
    """间距令牌：这些控件只拿到 px 缩放函数，没有 App.sp，就地补一个同样口径的"""
    return px(_SPACE[role])


class GwCombo(tk.Frame):
    """自绘下拉：一行「值 + 箭头」，点开是一个自绘列表（最多 8 行，多了给滚动条）。

    对外接口与 ttk.Combobox 用到的部分保持一致：get() / set() / configure(values=…)
    / bind("<<ComboboxSelected>>", …)，所以调用点不用改写法。

    S09（V-WIN-05）：
      ① 选项多于 `MAX_ROWS` 时，弹窗右侧内嵌 `ThinBar`，拖动/滚轮与列表同步；
      ② 维护 `_active` 高亮行，用「选中底色 + 左侧 2px 强调条」双编码（不只变色）；
         Up/Down/PageUp/PageDown/Home/End/Enter/Tab/Esc 全套可选；
      ③ 根控件上 Down/Up 直接换值（不必先展开），并补 Button-4/5 兼容 Linux 源码态；
      ④ 选项超宽时截断加省略号，悬停给全文 Tooltip；弹窗宽度不超过屏幕可用宽度；
      ⑤ 关闭后焦点回到根控件；`<<ComboboxSelected>>` 只在值**真的变了**时触发；
      ⑥ 控件高度仍是 28 设计像素，既有调用接口不变。
    """

    MAX_ROWS = 8

    def __init__(self, parent, values, width_chars=10, pal=None, px=1.0,
                 font=None, on_change=None, stable_width=False):
        if not pal:
            raise ValueError("GwCombo 必须传色表 pal（来自 App._pal()）")
        self.pal = pal
        self.px = px
        if font is None or not hasattr(font, "measure"):
            font = tkfont.Font(root=parent, font=font or ("Microsoft YaHei", 12))
        self.font = font
        self._values = list(values or [])
        self._value = self._values[0] if self._values else ""
        self._on_change = on_change
        self._popup = None
        self._width_chars = width_chars
        # 2026-12-26：宽度「按最长项钉死」默认关闭——打开会让**所有**既有
        # 下拉（主窗版式页 3 颗）从「按当前值收缩」变成「按最长项撑开」，
        # 主窗布局位移、几何基线 16 处/主题全红。只有明确要稳定宽度的
        # 调用点（任务中心状态筛选）才传 True。
        self._stable_w = bool(stable_width)
        # S09：弹窗内的临时状态（每次 open() 重建，不留跨次残留）
        self._rows = None           # 列表 Canvas
        self._bar = None            # 右侧 ThinBar（仅超行数时才建）
        self._row_items = []        # [(rect, bar_item, txt), ...]
        self._active = -1           # 键盘高亮行；-1 表示没有
        self._tip = None            # 长文本 Tooltip
        self._tip_after = None
        # 2026-12-26：打开弹窗后焦点从根控件移到弹窗 Canvas 的那一瞬间，根控件与
        # Toplevel 都会收到 <FocusOut>；这个闸让刚开的弹窗不被自己关掉
        self._opening = False

        tk.Frame.__init__(self, parent, bg=pal["field"],
                          highlightthickness=1, highlightbackground=pal["border"],
                          highlightcolor=pal["accent"], takefocus=1, cursor="hand2")
        self.lbl = tk.Label(self, text=self._value, font=self.font, anchor="w",
                            bg=pal["field"], fg=pal["text"], cursor="hand2")
        # 内边距按设计高度 28 反算，保证与旧 ttk 下拉同高（不让右栏整体位移）
        try:
            pad_y = max(0, int(round((px(28) - self.font.metrics("linespace") - 2) / 2.0)))
        except Exception:
            pad_y = px(2)
        self.lbl.pack(side="left", fill="both", expand=True,
                      padx=(px(6), 0), pady=pad_y)
        # S12：箭头改由图标层画（原来是「▾」符号字，字形随字体变化、基线也不齐）。
        # 热区按原 Label 的实测请求尺寸（17×35）钉死，几何与换实现前完全一致。
        # 注意：Canvas 的 width/height 是**物理像素**，这里不能走 px()（那是逻辑像素，
        # 会在 125% 缩放下被再放大一次，整行高度从 41 变 45）。
        self.arrow = tk.Canvas(self, width=17, height=35, bg=pal["field"],
                               highlightthickness=0, bd=0, cursor="hand2")
        self.arrow.geom_class = "Label"
        _arrow_items = []
        try:
            _side = 17
            _arrow_items = icons.draw(self.arrow, "chevron_down", pal["text_muted"],
                                      size=_side, inset=3,
                                      style=T_ICON_STYLE,
                                      offset=(0, (35 - _side) // 2))
        except Exception:
            pass
        self._arrow_items = _arrow_items
        self.arrow.pack(side="right", padx=(0, px(5)))
        # 高度显式钉回「自然高度」：`pack_propagate(False)` 后高度不再自动取内层
        # 最大值，不显式给就会塌成 1px。这里按「内层最高子控件 + 上下内边距 +
        # 外框线」算——与传播开启时的实测值（41px）一致，主窗布局不位移
        # （几何基线 0 差异）。2026-12-26 初版写成 `px(28)`（35px）导致主窗
        # 整页上移 6px、几何回归 42 处/主题，已改回。
        try:
            _hl = int(self.cget("highlightthickness"))
            _h = max(self.lbl.winfo_reqheight(), self.arrow.winfo_reqheight()) \
                + 2 * int(pad_y) + 2 * _hl
        except Exception:
            _h = px(28)
        try:
            self.configure(height=_h)
        except Exception:
            pass
        for w in (self, self.lbl, self.arrow):
            w.bind("<Button-1>", self._toggle)
        # S09 ③：根控件上 Down/Up 直接换值，不必先展开。原先 Down 只是「展开」，
        # 展开后还要再按一次才动——键盘用户于是按三下才挪一格。
        for w in (self, self.lbl, self.arrow):
            w.bind("<Down>", lambda e: self._step_key(1))
            w.bind("<Up>", lambda e: self._step_key(-1))
            w.bind("<Return>", lambda e: (self._toggle(None), "break")[1])
            w.bind("<Escape>", lambda e: (self._close(), "break")[1])
        # S09 ③：Linux / X11 下滚轮是 Button-4（上）/ Button-5（下），Windows 是
        # <MouseWheel>。源码态测试跑在 Linux 上，两条都得绑，否则滚轮测试必假失败。
        for w in (self, self.lbl, self.arrow):
            w.bind("<Button-4>", lambda e: self._wheel(-1))
            w.bind("<Button-5>", lambda e: self._wheel(1))
        self.bind("<FocusOut>", self._on_focus_out)
        self._fit()

    # ------------------------------------------------------------ 对外接口
    def get(self):
        return self._value

    def set(self, value):
        self._value = str(value)
        self.lbl.configure(text=self._value)
        return self

    def bind(self, sequence=None, func=None, add=None):
        """只截 <<ComboboxSelected>>，其余照常交给 Tk"""
        if sequence == "<<ComboboxSelected>>":
            self._on_change = func
            return "break"
        return tk.Frame.bind(self, sequence, func, add)

    def configure(self, cnf=None, **kw):
        if "values" in kw:
            self._values = list(kw.pop("values") or [])
            if self._value not in self._values and self._values:
                self.set(self._values[0])
        if cnf:
            kw.update(cnf)
        if kw:
            return tk.Frame.configure(self, **kw)
        return None

    config = configure

    # ------------------------------------------------------------ 内部
    def _fit(self):
        """宽度按「最长的一项」算，不跟着当前值跳（仅 `stable_width=True` 时生效）。

        2026-12-26：初版把 `pack_propagate(False)` + `grid_propagate(False)`
        无条件加进来，结果**主窗版式页那三颗下拉**（角色/字体/字号）也从
        「按当前值收缩」(79px) 变成「按最长项撑开」(118/193px)——用户只要求
        改任务中心，主窗布局却被顺带撑宽，几何基线 16 处/主题全红。
        现在改为只有显式传 `stable_width=True` 的调用点（任务中心状态筛选）
        才钉宽；其余照旧由 pack 传播决定请求宽，几何与基线完全一致。
        """
        try:
            widest = max([self.font.measure(v) for v in self._values] or
                         [self.font.measure(self._value)])
        except Exception:
            widest = self._width_chars * 8
        widest = max(widest, self.font.measure("0") * self._width_chars)
        w = widest + _sp(self.px, "s5")
        self.configure(width=w)
        if not self._stable_w:
            return
        try:
            self.pack_propagate(False)
            self.grid_propagate(False)
        except Exception:
            pass

    def _toggle(self, _e=None):
        if self._popup is not None:
            self._close()
        else:
            self.open()
        return "break"

    def _clip(self, text, limit_px):
        """S09 ④：超宽文字截断加省略号。

        不能用 Canvas 的 `width=` 做折行——折行后这一项占两行高，会把下面所有行
        挤歪、行与行的点击热区全错位。这里按像素宽度手动截，行高永远是一行。
        """
        try:
            if self.font.measure(text) <= limit_px:
                return text
        except Exception:
            return text
        ell = "…"
        try:
            ell_w = self.font.measure(ell)
            lo, hi = 0, len(text)
            while lo < hi:
                mid = (lo + hi + 1) // 2
                if self.font.measure(text[:mid]) + ell_w <= limit_px:
                    lo = mid
                else:
                    hi = mid - 1
            return text[:lo] + ell if lo > 0 else ell
        except Exception:
            return text

    def open(self):
        if self._popup is not None or not self._values:
            return
        p = self.pal
        self._popup = tk.Toplevel(self)
        pop = self._popup
        pop.overrideredirect(True)
        try:
            pop.attributes("-topmost", True)
        except Exception:
            pass
        row_h = _sp(self.px, "s5")
        n = min(self.MAX_ROWS, len(self._values))
        need_bar = len(self._values) > self.MAX_ROWS
        # S09 ④：弹窗宽度不超过屏幕可用宽度（超长选项不能把弹窗撑出屏幕）。
        # 另设一个软上限：只按屏幕宽度算的话，一个 60 字的选项会拉出 1000+ px 宽的
        # 弹窗，横在屏幕上像块板子；超过软上限就截断，全文交给 Tooltip。
        # 预留条子与内边距，剩下的才是文字可用宽度。
        bar_w = self.px(8) if need_bar else 0
        pad_l = self.px(8)
        margin = self.px(24)
        hard_max = max(self.px(120), self.winfo_screenwidth() - margin)
        soft_max = self.px(520)
        avail = min(hard_max, max(soft_max, self.winfo_width()))
        want = max(self.winfo_width(),
                   self.font.measure(max(self._values, key=len)) + _sp(self.px, "s5") + bar_w)
        w = min(want, avail)
        # 文字可用宽度：扣掉左侧内边距与右侧留白，有叠放条子时再让出 8px
        text_w = max(self.px(40), w - pad_l - bar_w - self.px(6))
        h = row_h * n + self.px(6)

        shell = tk.Frame(pop, bg=p["surface"], highlightthickness=1,
                         highlightbackground=p["border_strong"])
        shell.pack(fill="both", expand=True)
        self._rows = tk.Canvas(shell, bg=p["surface"], highlightthickness=0, bd=0,
                               width=w - bar_w, height=h - self.px(6))
        self._rows.pack(side="left", fill="both", expand=True,
                        padx=(1, 0), pady=1)        # S09 ①：只有真的超出行数才建条子。没超高时建一条 0 长度的轨会看着像
        # 「有条子却拖不动」，反而更差。
        # 条子用 place 叠在弹窗右缘（overlay），不参与 pack 的宽度分配——
        # 否则它一出现就把列表挤窄 8px，六个下拉的请求宽度全变，几何基线跟着动。
        # 叠放再把每行文字右边多留 8px，读起来不压条子。
        self._bar = None
        if need_bar:
            self._bar = ThinBar(shell, command=self._rows.yview, orient="vertical",
                                pal=p, px=self.px, grow=False, bg=p["surface"],
                                height=h - self.px(6))
            self._bar.place(relx=1.0, rely=0.0, anchor="ne", x=-1, y=1,
                            width=self.px(8), height=h - self.px(6))
            self._rows.configure(yscrollcommand=self._bar.set)
        else:
            self._rows.configure(yscrollcommand=lambda *a: None)

        # 当前值所在行：打开时高亮落在它上面（S09 ② "打开时高亮当前值"）
        try:
            self._active = self._values.index(self._value)
        except ValueError:
            self._active = 0 if self._values else -1

        self._row_items = []
        for i, v in enumerate(self._values):
            y = i * row_h
            bg = p["surface"]
            rect = self._rows.create_rectangle(0, y, w - bar_w, y + row_h, fill=bg,
                                               outline="", tags=("row", "row%d" % i))
            # S09 ②：左侧 2px 强调条——高亮不只靠底色（色弱/高对比主题下底色差
            # 很小，光看底分不出哪行是当前项）。
            bar_it = self._rows.create_rectangle(0, y, self.px(2), y + row_h,
                                                 fill=bg, outline="",
                                                 tags=("row", "row%d" % i))
            txt = self._rows.create_text(pad_l, y + row_h / 2, text=self._clip(v, text_w),
                                         anchor="w", fill=p["text"], font=self.font,
                                         tags=("row", "row%d" % i))
            # 叠放次序：行底 → 强调条 → 文字。条子必须压在行底之上，否则被盖住看不见。
            self._rows.tag_lower(rect)
            self._rows.tag_raise(bar_it, rect)
            self._rows.tag_raise(txt, bar_it)
            self._rows.tag_bind("row%d" % i, "<Enter>",
                                lambda e, k=i: self._hover(k, True))
            self._rows.tag_bind("row%d" % i, "<Leave>",
                                lambda e, k=i: self._hover(k, False))
            self._rows.tag_bind("row%d" % i, "<Button-1>",
                                lambda e, k=i: self._pick(k))
            self._row_items.append((rect, bar_it, txt))
            # S09 ④：文字被截断时，悬停给全文
            if self.font.measure(v) > text_w:
                self._rows.tag_bind("row%d" % i, "<Motion>",
                                    lambda e, k=i: self._tip_show(k))
        self._rows.configure(scrollregion=(0, 0, w - bar_w, len(self._values) * row_h))
        # 滚轮：Windows 用 <MouseWheel>（delta 正负），X11 用 Button-4/5。
        # 绑在弹窗与画布两处，鼠标落在条子上也能滚（ThinBar 自己也会转发）。
        for wdg in (self._rows, pop):
            wdg.bind("<MouseWheel>", self._wheel_event)
            wdg.bind("<Button-4>", lambda e: self._wheel(-1))
            wdg.bind("<Button-5>", lambda e: self._wheel(1))

        # 键盘：全部绑在弹窗上，焦点在画布上时由 Tk 冒泡到弹窗
        pop.bind("<Escape>", lambda e: self._close())
        pop.bind("<FocusOut>", self._on_focus_out)
        for seq, fn in (("<Down>", lambda: self._nav(1)),
                        ("<Up>", lambda: self._nav(-1)),
                        ("<Next>", lambda: self._nav(self.MAX_ROWS)),
                        ("<Prior>", lambda: self._nav(-self.MAX_ROWS)),
                        ("<Home>", lambda: self._nav_to(0)),
                        ("<End>", lambda: self._nav_to(len(self._values) - 1)),
                        ("<Return>", lambda: self._commit()),
                        ("<KP_Enter>", lambda: self._commit()),
                        ("<Tab>", lambda: self._commit()),
                        ("<ISO_Left_Tab>", lambda: self._commit())):
            try:
                pop.bind(seq, lambda e, f=fn: (f(), "break")[1])
            except Exception:
                pass
            try:
                self._rows.bind(seq, lambda e, f=fn: (f(), "break")[1])
            except Exception:
                pass

        x = self.winfo_rootx()
        y = self.winfo_rooty() + self.winfo_height() + self.px(2)
        if y + h > self.winfo_screenheight():
            y = self.winfo_rooty() - h - self.px(2)
        pop.geometry("%dx%d+%d+%d" % (w + 2, h, x, y))
        self._rows.focus_set()
        self._opening = True
        try:
            self.after_idle(self._clear_opening)
        except Exception:
            self._clear_opening()
        # 高亮当前值并滚进可视区（第 12 项等高序号时打开就能看见自己在哪）
        self._paint_active()
        self._see_active()

    def _clear_opening(self):
        self._opening = False

    # -------------------------------------------------- S09 键盘与滚动
    def _wheel(self, step):
        """滚轮滚一格；展开时同时把高亮跟着挪（否则滚了半天仍不知道选了谁）"""
        if self._popup is None:
            # 收起态：滚轮直接换值，和 ttk.Combobox 一致
            self._step_key(step)
            return "break"
        try:
            self._rows.yview_scroll(step, "units")
        except Exception:
            pass
        return "break"

    def _wheel_event(self, e):
        return self._wheel(-1 if getattr(e, "delta", 0) > 0 else 1)

    def _step_key(self, step):
        """收起态的 Up/Down：直接换到上/下一项并触发回调"""
        if not self._values:
            return "break"
        try:
            i = self._values.index(self._value)
        except ValueError:
            i = 0
        j = max(0, min(len(self._values) - 1, i + step))
        if j != i:
            self._pick(j, close=False)
        return "break"

    def _nav(self, step):
        if not self._values:
            return
        if self._active < 0:
            self._active = 0
        else:
            self._active = max(0, min(len(self._values) - 1, self._active + step))
        self._paint_active()
        self._see_active()

    def _nav_to(self, idx):
        if not self._values:
            return
        self._active = max(0, min(len(self._values) - 1, idx))
        self._paint_active()
        self._see_active()

    def _commit(self):
        """Enter / Tab：确认当前高亮行"""
        if self._popup is None:
            return
        if 0 <= self._active < len(self._values):
            self._pick(self._active)
        else:
            self._close()

    def _row_bg(self, idx, hover=False):
        p = self.pal
        if idx == self._active:
            return p["selection"]
        return p["surface2"] if hover else p["surface"]

    def _paint_active(self):
        """按 `_active` 重刷全部行底色与左侧强调条（双编码）"""
        if self._popup is None or not self._row_items:
            return
        p = self.pal
        for i, (rect, bar_it, _) in enumerate(self._row_items):
            bg = self._row_bg(i)
            self._rows.itemconfigure(rect, fill=bg)
            self._rows.itemconfigure(bar_it, fill=(p["accent"] if i == self._active else bg))

    def _see_active(self):
        """把高亮行滚进可视区（PageDown/End 之后必须能看见）"""
        if self._popup is None or self._active < 0 or not self._rows:
            return
        row_h = _sp(self.px, "s5")
        total = len(self._values) * row_h
        if total <= 0:
            return
        try:
            first = self._rows.canvasy(0)
            view = self._rows.winfo_height()
        except Exception:
            return
        if view <= 0:
            return
        top = self._active * row_h
        bottom = top + row_h
        if top < first:
            self._rows.yview_moveto(max(0.0, top / float(total)))
        elif bottom > first + view:
            self._rows.yview_moveto(max(0.0, min(1.0, (bottom - view) / float(total))))

    def _tip_show(self, idx):
        """长选项的全文提示（延迟 500ms，鼠标划过不刷屏）"""
        self._tip_hide()
        if not (0 <= idx < len(self._values)):
            return
        try:
            self._tip_after = self.after(500, lambda k=idx: self._tip_do(k))
        except Exception:
            self._tip_after = None

    def _tip_do(self, idx):
        self._tip_after = None
        if self._popup is None or not (0 <= idx < len(self._values)):
            return
        p = self.pal
        try:
            self._tip = tk.Toplevel(self._popup)
            self._tip.overrideredirect(True)
            self._tip.attributes("-topmost", True)
        except Exception:
            self._tip = None
            return
        row_h = _sp(self.px, "s5")
        tx = self._popup.winfo_rootx() + self.px(12)
        ty = self._popup.winfo_rooty() + idx * row_h + row_h + self.px(2)
        if ty + row_h > self.winfo_screenheight():
            ty = self._popup.winfo_rooty() + idx * row_h - row_h - self.px(2)
        self._tip.geometry("+%d+%d" % (tx, ty))
        tk.Label(self._tip, text=self._values[idx], font=self.font,
                 bg=p["tooltip_bg"] if "tooltip_bg" in p else p["border_strong"],
                 fg=p["tooltip_fg"] if "tooltip_fg" in p else p["surface"],
                 padx=self.px(8), pady=self.px(4), justify="left",
                 wraplength=self.px(320)).pack()

    def _tip_hide(self):
        if self._tip_after:
            try:
                self.after_cancel(self._tip_after)
            except Exception:
                pass
            self._tip_after = None
        if self._tip is not None:
            try:
                self._tip.destroy()
            except Exception:
                pass
            self._tip = None

    def _on_focus_out(self, _e=None):
        # 焦点离开根控件时若还开着弹窗，一并收掉（弹窗自己的 FocusOut 已管，
        # 这里兜住「点窗口别处」的情形）
        if self._popup is None:
            return
        # 2026-12-26：「按钮只能点一次，第二次点不开」——第一次选完 _close() 把
        # 焦点留在根控件，再点 star 按钮时 open() 把焦点移进弹窗，根控件收到
        # <FocusOut> 立刻把刚开的弹窗关掉。刚开那一瞬（_opening）不算离开；
        # 焦点落点在弹窗子树内也不算离开。
        if getattr(self, "_opening", False):
            return
        try:
            f = self.focus_get()
        except Exception:
            f = None
        if f is not None:
            try:
                if str(f) == str(self._popup) or str(f).startswith(str(self._popup) + "."):
                    return
            except Exception:
                pass
        self._close()

    def _hover(self, idx, on):
        if self._popup is None or not self._row_items:
            return "break"
        rect, _, _ = self._row_items[idx]
        # 高亮行不因悬停改色（否则鼠标一过就分不清「键盘停在这」和「鼠标在这」）
        if idx != self._active:
            self._rows.itemconfigure(rect, fill=self._row_bg(idx, on))
        if not on:
            self._tip_hide()
        return "break"

    def _pick(self, idx, close=True):
        """选中第 idx 项。

        S09 ⑤：`<<ComboboxSelected>>` 只在值**真的变了**时触发——原实现无条件
        回调，于是「点开又点回同一项」也会重排一次版式，白屏一下。
        close=False 供收起态用 Up/Down 换值时复用。
        """
        if not (0 <= idx < len(self._values)):
            return "break"
        new = self._values[idx]
        changed = (new != self._value)
        self.set(new)
        self._tip_hide()
        if close:
            self._close()
        if changed and self._on_change:
            try:
                self._on_change(tk.Event())
            except Exception:
                pass
        return "break"

    def _close(self, refocus=True):
        """收起弹窗。

        S09 ⑤：关闭后焦点要回到根控件，否则键盘用户按 Esc 之后焦点落到「没有
        焦点」的状态，Tab 一下会从窗口头重新数起，感觉像"跳走了"。
        """
        self._tip_hide()
        self._opening = False
        if self._popup is not None:
            try:
                self._popup.destroy()
            except Exception:
                pass
            self._popup = None
        self._rows = None
        self._bar = None
        self._row_items = []
        self._active = -1
        if refocus:
            try:
                self.focus_set()
            except Exception:
                pass


class ThinBar(tk.Canvas):
    """自绘滚动条：8px 细轨 + 圆角色块，悬停加宽到 10px。

    用法与 ttk.Scrollbar 一致：`bar = ThinBar(parent, command=w.yview)`，
    再 `w.configure(yscrollcommand=bar.set)`。

    grow=False 时悬停只换色不加宽：嵌在「内容区右侧」的常驻条子一旦改宽，
    内容会跟着重排一像素（几何回归里就是一条假差异），所以那里只用 grow=False。

    `height`（竖向）/ `width`（横向）：Canvas 不显式给尺寸时**默认 7cm**，
    换算后约 331 物理像素——把它塞进按内容定高的容器里，容器会被这条空 Canvas
    顶到 331 高。凡是「容器高度由别的控件决定、条子只是 fill="y" 跟着拉伸」的地方，
    都该传 `height=1`；不传则保持历史行为（老调用点的几何基线不动）。
    """

    def __init__(self, parent, command=None, orient="vertical", pal=None, px=1.0,
                 grow=True, bg=None, height=None, width=None):
        if not pal:
            raise ValueError("ThinBar 必须传色表 pal（来自 App._pal()）")
        self.pal = pal
        self.px = px
        self.command = command
        self.orient = orient
        self.grow = bool(grow)
        self._hover = False
        self._first, self._last = 0.0, 1.0
        self._bw = px(8)
        # 条子自己的底色要跟旁边的内容区一致：内容不超高时条子一个字都不画，
        # 若底色留在主题的 bg 上，右侧就多出一条「滚动条槽」——看着像有条子却拖不动。
        bg = bg if bg is not None else pal["bg"]
        if orient == "vertical":
            kw = {} if height is None else {"height": height}
            tk.Canvas.__init__(self, parent, width=self._bw, bg=bg,
                               highlightthickness=0, bd=0, **kw)
        else:
            kw = {} if width is None else {"width": width}
            tk.Canvas.__init__(self, parent, height=self._bw, bg=bg,
                               highlightthickness=0, bd=0, **kw)
        self.bind("<Configure>", lambda e: self._draw())
        self.bind("<Button-1>", self._jump)
        self.bind("<B1-Motion>", self._drag)
        self.bind("<Enter>", lambda e: self._grow(True))
        self.bind("<Leave>", lambda e: self._grow(False))
        self.bind("<MouseWheel>", self._wheel)
        self._draw()

    def set(self, first, last):
        self._first, self._last = float(first), float(last)
        self._draw()

    def _grow(self, on):
        want = self.px(10 if on else 8)
        if self.grow and want != self._bw:
            self._bw = want
            if self.orient == "vertical":
                self.configure(width=self._bw)
            else:
                self.configure(height=self._bw)
        self._hover = bool(on)
        self._draw()

    def _draw(self):
        self.delete("all")
        total = self.winfo_height() if self.orient == "vertical" else self.winfo_width()
        if total <= 0 or self._last - self._first >= 1.0:
            return
        start = max(0.0, self._first) * total
        end = min(1.0, self._last) * total
        if end - start < _sp(self.px, "s4"):
            end = start + _sp(self.px, "s4")
        r = self._bw / 2.0 - 1
        color = self.pal["accent"] if self._hover else self.pal["border_strong"]
        width = max(2, self._bw - 4)
        # 先画一条满长的浅轨，再压上色块：只画色块的话像一根灰线，看不出「这是滚动条」
        track = max(2, int(self._bw / 4))
        if self.orient == "vertical":
            self.create_line(self._bw / 2, 2, self._bw / 2, total - 2,
                             fill=self.pal["hair"], width=track, capstyle="round")
            self.create_line(self._bw / 2, start + r, self._bw / 2, end - r,
                             fill=color, width=width, capstyle="round")
        else:
            self.create_line(2, self._bw / 2, total - 2, self._bw / 2,
                             fill=self.pal["hair"], width=track, capstyle="round")
            self.create_line(start + r, self._bw / 2, end - r, self._bw / 2,
                             fill=color, width=width, capstyle="round")

    # 拖动：按比例换算成 moveto
    def _span(self):
        return max(0.0001, self._last - self._first)

    def _jump(self, e):
        if not self.command:
            return
        if self.orient == "vertical":
            pos = e.y / max(1, self.winfo_height())
        else:
            pos = e.x / max(1, self.winfo_width())
        self._drag_start = (pos, e.y if self.orient == "vertical" else e.x)
        self.command("moveto", max(0.0, min(1.0 - self._span(), pos - self._span() / 2)))

    def _drag(self, e):
        if not self.command or not hasattr(self, "_drag_start"):
            return
        pos0, pix0 = self._drag_start
        if self.orient == "vertical":
            delta = (e.y - pix0) / max(1, self.winfo_height())
        else:
            delta = (e.x - pix0) / max(1, self.winfo_width())
        self.command("moveto", max(0.0, min(1.0 - self._span(), pos0 + delta - self._span() / 2)))

    def _wheel(self, e):
        if self.command:
            self.command("scroll", -1 if e.delta > 0 else 1, "units")


class Toast:
    """提示条：贴在窗口右下角，1.6 秒消失，同屏只留一条，连点只换文字。

    替代 messagebox.showinfo/showwarning——系统对话框在深色主题下是白窗口，
    而且会打断操作；确认类（askyesno）仍用系统对话框，那类必须挡住人。
    """

    def __init__(self, root, pal_getter, px=1.0, font=None):
        self.root = root
        self.pal_getter = pal_getter
        self.px = px
        self.font = font or ("Microsoft YaHei", 12)
        self.frame = None
        self._after = None

    def show(self, text, kind="info", ms=None):
        p = self.pal_getter()
        fg, bg = {"info": (p["text"], p["surface"]),
                  "ok": (p["on_accent"], p["success"]),
                  "warn": (p["on_accent"], p["warning"]),
                  "err": (p["on_accent"], p["danger"])}.get(kind, (p["text"], p["surface"]))
        if self.frame is None or not self.frame.winfo_exists():
            self.frame = tk.Frame(self.root, bg=bg, highlightthickness=1,
                                  highlightbackground=p["border_strong"])
            self.lbl = tk.Label(self.frame, text=text, font=self.font, fg=fg, bg=bg,
                                justify="left", anchor="w")
            self.lbl.pack(padx=_sp(self.px, "s4"), pady=self.px(9))
            self.frame.bind("<Button-1>", lambda e: self.hide())
            self.lbl.bind("<Button-1>", lambda e: self.hide())
        else:
            self.frame.configure(bg=bg, highlightbackground=p["border_strong"])
            self.lbl.configure(text=text, fg=fg, bg=bg)
        # 贴底居中，落在动作条上方：原来贴右下角，正好压在「日志 / 下一步」上，
        # 主按钮被提示条盖住，长一点的字还会被窗口右边切掉。
        self.frame.place(relx=0.5, rely=1.0, anchor="s",
                         x=0, y=-self.px(64))
        self.frame.lift()
        if self._after:
            try:
                self.root.after_cancel(self._after)
            except Exception:
                pass
        self._after = self.root.after(int(ms or (3200 if kind in ("warn", "err") else 1600)),
                                      self.hide)

    def hide(self):
        if self.frame is not None:
            try:
                self.frame.place_forget()
                self.frame.destroy()
            except Exception:
                pass
        self.frame = None
        self._after = None
