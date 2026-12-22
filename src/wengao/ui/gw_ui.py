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


_SPACE = {'s1': 4, 's2': 8, 's3': 12, 's4': 16, 's5': 24, 's6': 32, 's7': 48, 's8': 64}


def _sp(px, role):
    """间距令牌：这些控件只拿到 px 缩放函数，没有 App.sp，就地补一个同样口径的"""
    return px(_SPACE[role])


class GwCombo(tk.Frame):
    """自绘下拉：一行「值 + 箭头」，点开是一个自绘列表（最多 8 行，多了滚轮）。

    对外接口与 ttk.Combobox 用到的部分保持一致：get() / set() / configure(values=…)
    / bind("<<ComboboxSelected>>", …)，所以调用点不用改写法。
    """

    MAX_ROWS = 8

    def __init__(self, parent, values, width_chars=10, pal=None, px=1.0,
                 font=None, on_change=None):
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
        self.arrow = tk.Label(self, text="▾", font=self.font,
                              bg=pal["field"], fg=pal["text_muted"], cursor="hand2")
        self.arrow.pack(side="right", padx=(0, px(5)))
        for w in (self, self.lbl, self.arrow):
            w.bind("<Button-1>", self._toggle)
        for w in (self, self.lbl):
            w.bind("<Down>", lambda e: (self.open(), "break")[1])
            w.bind("<Return>", lambda e: (self._toggle(None), "break")[1])
        self.bind("<Escape>", lambda e: self._close())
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
        """宽度按「最长的一项」算，不跟着当前值跳"""
        try:
            widest = max([self.font.measure(v) for v in self._values] or
                         [self.font.measure(self._value)])
        except Exception:
            widest = self._width_chars * 8
        widest = max(widest, self.font.measure("0") * self._width_chars)
        self.configure(width=widest + _sp(self.px, "s5"))

    def _toggle(self, _e=None):
        if self._popup is not None:
            self._close()
        else:
            self.open()
        return "break"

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
        w = max(self.winfo_width(), self.font.measure(max(self._values, key=len)) + _sp(self.px, "s5"))
        h = row_h * n + self.px(6)

        shell = tk.Frame(pop, bg=p["surface"], highlightthickness=1,
                         highlightbackground=p["border_strong"])
        shell.pack(fill="both", expand=True)
        self._rows = tk.Canvas(shell, bg=p["surface"], highlightthickness=0, bd=0,
                               width=w, height=h - self.px(6))
        self._rows.pack(side="left", fill="both", expand=True, padx=1, pady=1)

        self._row_items = []
        for i, v in enumerate(self._values):
            y = i * row_h
            bg = p["selection"] if v == self._value else p["surface"]
            rect = self._rows.create_rectangle(0, y, w, y + row_h, fill=bg, outline="",
                                               tags=("row", "row%d" % i))
            txt = self._rows.create_text(self.px(8), y + row_h / 2, text=v, anchor="w",
                                         fill=p["text"], font=self.font,
                                         tags=("row", "row%d" % i))
            self._rows.tag_lower(rect, txt)
            self._rows.tag_bind("row%d" % i, "<Enter>",
                                lambda e, k=i: self._hover(k, True))
            self._rows.tag_bind("row%d" % i, "<Leave>",
                                lambda e, k=i: self._hover(k, False))
            self._rows.tag_bind("row%d" % i, "<Button-1>",
                                lambda e, k=i: self._pick(k))
            self._row_items.append((rect, txt))
        self._rows.configure(scrollregion=(0, 0, w, len(self._values) * row_h))
        self._rows.bind("<MouseWheel>",
                        lambda e: self._rows.yview_scroll(-1 if e.delta > 0 else 1, "units"))

        x = self.winfo_rootx()
        y = self.winfo_rooty() + self.winfo_height() + self.px(2)
        if y + h > self.winfo_screenheight():
            y = self.winfo_rooty() - h - self.px(2)
        pop.geometry("%dx%d+%d+%d" % (w + 2, h, x, y))
        pop.bind("<Escape>", lambda e: self._close())
        pop.bind("<FocusOut>", lambda e: self._close())
        self._rows.focus_set()

    def _hover(self, idx, on):
        if self._popup is None:
            return
        p = self.pal
        rect, _ = self._row_items[idx]
        cur = self._values[idx] == self._value
        self._rows.itemconfigure(
            rect, fill=p["surface2"] if on else (p["selection"] if cur else p["surface"]))

    def _pick(self, idx):
        self.set(self._values[idx])
        self._close()
        if self._on_change:
            try:
                self._on_change(tk.Event())
            except Exception:
                pass

    def _close(self):
        if self._popup is not None:
            try:
                self._popup.destroy()
            except Exception:
                pass
            self._popup = None


class ThinBar(tk.Canvas):
    """自绘滚动条：8px 细轨 + 圆角色块，悬停加宽到 10px。

    用法与 ttk.Scrollbar 一致：`bar = ThinBar(parent, command=w.yview)`，
    再 `w.configure(yscrollcommand=bar.set)`。

    grow=False 时悬停只换色不加宽：嵌在「内容区右侧」的常驻条子一旦改宽，
    内容会跟着重排一像素（几何回归里就是一条假差异），所以那里只用 grow=False。
    """

    def __init__(self, parent, command=None, orient="vertical", pal=None, px=1.0,
                 grow=True, bg=None):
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
            tk.Canvas.__init__(self, parent, width=self._bw, bg=bg,
                               highlightthickness=0, bd=0)
        else:
            tk.Canvas.__init__(self, parent, height=self._bw, bg=bg,
                               highlightthickness=0, bd=0)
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
