# -*- coding: utf-8 -*-
"""内置《用户手册》阅读器（迭代9，迭代10 重做版式）。

手册本体仍是 `手册/index.html`：单文件、截图以 WebP data URI 内嵌，既能随 EXE
打包，也能当静态网页交付。这里用 `html.parser` 把它读成一份轻量的
「标题 / 段落 / 列表 / 表格 / 图片 / 章节」结构，再交给 Tk 的 Text 渲染——
不启浏览器、不连网、不需要任何在线链接，断网在软件内部就能看全 14 章和全部界面截图。

迭代10 改动：
- 表格不再拼成「｜」纯文本，改成真正带表头底色、斑马行和列宽对齐的网格；
- 截图随窗口宽度自适应缩放（最大化后自动放大），并带卡片边框；
- 段落行距、标题间距、提示块、图注重排；目录始终可见、可点、可滚轮；
- 窗口改为独立顶层窗，支持系统标题栏最大化 / 最小化与 F11 全屏切换。
"""
import base64
import io
import re
from html.parser import HTMLParser

import tkinter as tk

BLOCK_TAGS = {"h1", "h2", "h3", "p", "li", "figcaption",
              "section", "tr", "figure", "footer", "table"}

INK = "#1f2329"
MUTED = "#5f6874"
FAINT = "#8b93a0"
HAIR = "#e6e8ec"
SEAL = "#8f2026"
SEAL_SOFT = "#fbf1f1"
PAPER = "#ffffff"
SIDE = "#f6f7f9"

# 手册「在线阅读」打开的项目地址（与 Gitee 主仓库一致；迭代12）
ONLINE_URL = "https://gitee.com/zqcharlie9/wengaotai"


class _ManualParser(HTMLParser):
    """把单文件手册读成 [(kind, value)]；kind 决定 Text 里的段落样式。"""

    def __init__(self):
        HTMLParser.__init__(self, convert_charrefs=True)
        self.items = []
        self.chapters = []          # [(anchor, title)]
        self._in_main = False
        self._skip = 0              # nav / script / style 里的文字一律不进正文
        self._buf = []
        self._kind = None
        self._anchor = None
        self._cells = []
        self._cell = []
        self._cell_on = False
        self._table_rows = None     # 正在收集的表格：[(is_header, [cells])]
        self._row_header = False
        self._step_no = 0
        self._steps = False
        self._tip = ""

    # -- 内部工具 ----------------------------------------------------------
    @staticmethod
    def _clean(txt):
        return re.sub(r"\s+", " ", txt or "").strip()

    def _start_block(self, kind):
        self._flush()
        self._kind, self._buf = kind, []

    def _flush(self):
        txt = self._clean("".join(self._buf))
        self._buf = []
        kind = self._kind
        tip = self._tip
        self._kind, self._tip = None, ""
        if not txt or not kind:
            return
        if kind == "h2":
            self.items.append(("anchor", self._anchor or ""))
            self.chapters.append((self._anchor or "", txt))
            self.items.append(("h2", txt))
        elif kind == "li":
            if self._steps:
                self._step_no += 1
                self.items.append(("li", "%d. %s" % (self._step_no, txt)))
            else:
                self.items.append(("li", "• " + txt))
        elif kind in ("tip", "warn", "ok"):
            self.items.append((tip or kind, txt))
        elif kind == "figcaption":
            self.items.append(("cap", txt))
        elif kind in ("p", "h1", "h3", "footer", "p_mini"):
            tag = "p" if kind == "p_mini" else ("cap" if kind == "footer" else kind)
            self.items.append((tag, txt))
        else:
            self.items.append(("p", txt))

    # -- HTMLParser 回调 ---------------------------------------------------
    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        cls = a.get("class", "") or ""
        if tag in ("nav", "script", "style"):
            self._skip += 1
            return
        if self._skip:
            return
        if tag == "main":
            self._in_main = True
            return
        if not self._in_main:
            return
        if tag == "section":
            self._flush()
            self._anchor = a.get("id", "")
            return
        if tag == "table":
            self._flush()
            self._table_rows = []
            return
        if tag == "tr":
            self._flush()
            self._cells = []
            self._row_header = False
            return
        if tag in ("td", "th"):
            self._cell = []
            self._cell_on = True
            if tag == "th":
                self._row_header = True
            return
        if tag == "ol" and "steps" in cls:
            self._steps, self._step_no = True, 0
            return
        if tag == "ul":
            self._steps = False
            return
        if tag == "img":
            src = a.get("src", "")
            if src.startswith("data:image/"):
                self._flush()
                self.items.append(("img", src))
            return
        if tag == "div" and any(k in cls for k in ("tip", "warn", "ok")):
            self._start_block("tip")
            self._tip = "ok" if "ok" in cls else ("warn" if "warn" in cls else "tip")
            return
        if tag == "div" and "mini" in cls:
            self._start_block("p_mini")
            return
        if tag in BLOCK_TAGS:
            self._start_block(tag)
            return

    def handle_endtag(self, tag):
        if tag in ("nav", "script", "style"):
            self._skip = max(0, self._skip - 1)
            return
        if self._skip:
            return
        if tag == "main":
            self._flush()
            self._in_main = False
            return
        if not self._in_main:
            return
        if tag in ("td", "th"):
            self._cells.append(self._clean("".join(self._cell)))
            self._cell, self._cell_on = [], False
            return
        if tag == "tr":
            self._flush()
            if self._table_rows is not None:
                self._table_rows.append((self._row_header, list(self._cells)))
            self._cells = []
            return
        if tag == "table":
            rows = self._table_rows or []
            rows = [r for r in rows if any(c for c in r[1])]
            if rows:
                self.items.append(("table", rows))
            self._table_rows = None
            return
        if tag in ("ol", "ul"):
            self._steps = False
            self._flush()
            return
        if tag in BLOCK_TAGS:
            self._flush()
            return
        if tag in ("code", "kbd", "b", "strong", "span", "a", "br"):
            return

    def handle_data(self, data):
        if self._skip or not self._in_main:
            return
        if self._cell_on:
            self._cell.append(data)
            return
        if self._kind is None:
            return
        self._buf.append(data)


def parse(path):
    with open(path, "r", encoding="utf-8") as f:
        html = f.read()
    p = _ManualParser()
    p.feed(html)
    p.close()
    p._flush()
    return p.items, p.chapters


def _photo(src, max_w):
    """WebP data URI → 缩放后的 tk.PhotoImage（PNG 字节交给 Tk，免 ImageTk）。"""
    try:
        from PIL import Image
        raw = base64.b64decode(src.split(",", 1)[1])
        im = Image.open(io.BytesIO(raw)).convert("RGB")
        max_w = max(240, int(max_w))
        if im.width > max_w:
            im = im.resize((max_w, max(1, round(im.height * max_w / im.width))),
                           Image.LANCZOS)
        elif im.width < max_w * 0.62 and max_w > 760:
            # 原图本身就小的时候别放大到糊，保持原尺寸居中
            pass
        buf = io.BytesIO()
        im.save(buf, "PNG")
        return tk.PhotoImage(data=base64.b64encode(buf.getvalue()))
    except Exception:
        return None


def build(app, win, html_path, show_var=None):
    """在 `win` 里搭好手册阅读界面，返回内容区最外层容器（供 _sheet_foot 用）。

    `show_var` 是「启动时显示用户手册」的布尔变量：勾选=每次启动自动弹手册，
    勾掉即写进配置、以后不再自动弹；手册页脚与设置「关于」共用同一个变量。
    """
    items, chapters = parse(html_path)
    p = app.px
    fam = app.ui_family
    body = tk.Frame(win, bg=PAPER)
    body.pack(fill="both", expand=True)

    # ---------------------------------------------------------------- 头部
    head = tk.Frame(body, bg=SEAL, height=p(54))
    head.pack(side="top", fill="x")
    head.pack_propagate(False)
    tk.Label(head, text="文稿台 · 用户手册", font=(fam, 15, "bold"),
             fg="#ffffff", bg=SEAL).pack(side="left", padx=(p(18), p(4)), pady=p(4))

    # 头部右侧「在线阅读」：打开项目地址（迭代12 去掉「内置阅读 · 离线可用 · 覆盖全部功能」副标签）
    def open_online(_e=None):
        try:
            import webbrowser
            webbrowser.open(ONLINE_URL)
        except Exception:
            pass
        return "break"

    online_lbl = tk.Label(head, text="在线阅读 ↗", font=app.f_ui_xs, fg="#f4d9d9",
                          bg=SEAL, cursor="hand2", padx=p(10), pady=p(4))
    online_lbl.pack(side="right", padx=(0, p(6)))
    online_lbl.bind("<Button-1>", open_online)

    def toggle_max(_e=None):
        try:
            if win.state() == "zoomed":
                win.state("normal")
            else:
                win.state("zoomed")
        except Exception:
            pass
        return "break"

    # 头部右侧的「最大化 / 还原」：系统标题栏也恢复了三颗按钮，这里再给一处明显入口
    max_lbl = tk.Label(head, text="最大化 ⤢", font=app.f_ui_xs, fg="#f4d9d9",
                       bg=SEAL, cursor="hand2", padx=p(12), pady=p(4))
    max_lbl.pack(side="right", padx=(0, p(10)))
    max_lbl.bind("<Button-1>", toggle_max)

    def _sync_max_btn(_e=None):
        try:
            if not max_lbl.winfo_exists():
                return
            zoomed = (win.state() == "zoomed")
            max_lbl.configure(text=("还原 ⤡" if zoomed else "最大化 ⤢"))
        except Exception:
            pass
    try:
        win.bind("<Configure>", lambda e: _sync_max_btn() if e.widget is win else None,
                 add="+")
    except Exception:
        pass

    mid = tk.Frame(body, bg=PAPER)
    mid.pack(fill="both", expand=True)

    # ---------------------------------------------------------------- 左侧目录
    nav_w = p(188)
    nav = tk.Frame(mid, bg=SIDE, width=nav_w)
    nav.pack(side="left", fill="y")
    nav.pack_propagate(False)
    tk.Label(nav, text="目录", font=app.f_ui_bs, fg=FAINT, bg=SIDE,
             anchor="w").pack(fill="x", padx=p(16), pady=(p(12), p(6)))
    tk.Frame(nav, bg=HAIR, height=1).pack(fill="x")
    nav_list = tk.Frame(nav, bg=SIDE)
    nav_list.pack(fill="both", expand=True, pady=(p(4), 0))

    # ---------------------------------------------------------------- 右侧正文
    right = tk.Frame(mid, bg=PAPER)
    right.pack(side="left", fill="both", expand=True)
    txt = tk.Text(right, wrap="word", bg=PAPER, fg=INK, bd=0,
                  highlightthickness=0, padx=p(26), pady=p(18), cursor="arrow",
                  font=(fam, 11), spacing1=3, spacing3=8, insertwidth=0,
                  selectbackground="#f1d7d7", selectforeground=INK)
    def _on_scrollbar(*args):
        txt.yview(*args)
        _schedule_sync()

    sb = tk.Scrollbar(right, orient="vertical", command=_on_scrollbar,
                      width=p(12), bg="#f1f2f4", troughcolor=PAPER,
                      relief="flat", bd=0, activebackground="#c9ced6")
    txt.configure(yscrollcommand=sb.set)
    sb.pack(side="right", fill="y")
    txt.pack(side="left", fill="both", expand=True)

    # ---------------------------------------------------------------- 文字样式
    txt.tag_configure("h1", font=(fam, 17, "bold"), foreground=INK,
                      spacing1=8, spacing3=12)
    txt.tag_configure("h2", font=(fam, 15, "bold"), foreground=SEAL,
                      spacing1=22, spacing3=10)
    txt.tag_configure("h3", font=(fam, 12, "bold"), foreground=INK,
                      spacing1=14, spacing3=4)
    txt.tag_configure("p", font=(fam, 11), foreground="#2b3038",
                      lmargin1=2, lmargin2=2, rmargin=2)
    txt.tag_configure("li", font=(fam, 11), foreground="#2b3038",
                      lmargin1=18, lmargin2=34, rmargin=2)
    txt.tag_configure("cap", font=(fam, 10), foreground=MUTED,
                      background="#fafbfc", spacing1=2, spacing3=12,
                      lmargin1=14, lmargin2=14, rmargin=14)
    txt.tag_configure("tip", font=(fam, 11), foreground="#25324a",
                      background="#eef3ff", lmargin1=14, lmargin2=14, rmargin=14,
                      spacing1=8, spacing3=8)
    txt.tag_configure("warn", font=(fam, 11), foreground="#5b4310",
                      background="#fff6e2", lmargin1=14, lmargin2=14, rmargin=14,
                      spacing1=8, spacing3=8)
    txt.tag_configure("ok", font=(fam, 11), foreground="#145c3a",
                      background="#ebf8f1", lmargin1=14, lmargin2=14, rmargin=14,
                      spacing1=8, spacing3=8)
    txt.tag_configure("fig", justify="center", spacing1=6, spacing3=2)

    # ---------------------------------------------------------------- 内容渲染
    images = []      # 保持当前 PhotoImage 引用（长度恒为截图张数）
    imgs = []        # [{photo, label, src, idx}]
    tables = []      # [{box, labels, ncol, weights}]
    marks = {}
    img_w_init = 700

    def add_table(rows):
        """真正的表格网格：表头淡红底、斑马行、1px 分隔线、按内容比例分配列宽。"""
        ncol = max(len(cells) for _h, cells in rows)
        norm = []
        for is_h, cells in rows:
            cells = list(cells) + [""] * (ncol - len(cells))
            norm.append((is_h, cells))
        weights = []
        for c in range(ncol):
            longest = max(len(re.sub(r"\s+", "", r[1][c])) for r in norm)
            weights.append(max(5, min(30, longest)))
        wrap = tk.Frame(txt, bg=PAPER)
        box = tk.Frame(wrap, bg="#dfe3e8")
        box.pack(fill="x", padx=p(14), pady=p(8))
        labels = []
        for r, (is_h, cells) in enumerate(norm):
            for c, val in enumerate(cells):
                if is_h:
                    bg, fg, fnt = "#f6efef", SEAL, (fam, 10, "bold")
                else:
                    bg = "#fbfcfd" if r % 2 == 1 else PAPER
                    fg, fnt = "#333a44", (fam, 10)
                lab = tk.Label(box, text=val, font=fnt, fg=fg, bg=bg,
                               anchor="nw", justify="left",
                               padx=p(10), pady=p(7))
                lab.grid(row=r, column=c, sticky="nsew",
                         padx=(1 if c else 0, 0), pady=(1 if r else 0, 0))
                labels.append((r, c, lab))
        for c, wgt in enumerate(weights):
            box.grid_columnconfigure(c, weight=wgt, minsize=p(48))
        tables.append({"box": box, "labels": labels, "ncol": ncol,
                       "weights": weights})
        txt.window_create("end", window=wrap, stretch=True)
        txt.insert("end", "\n", "fig")

    def add_image(src):
        im = _photo(src, img_w_init)
        if im is None:
            txt.insert("end", "［手册截图］\n", "cap")
            return
        idx = len(images)
        images.append(im)
        wrap = tk.Frame(txt, bg="#dfe3e8")
        inner = tk.Frame(wrap, bg=PAPER)
        inner.pack(fill="both", expand=True, padx=1, pady=1)
        lab = tk.Label(inner, image=im, bg=PAPER, bd=0)
        lab.pack(pady=0)
        imgs.append({"photo": im, "label": lab, "src": src, "idx": idx})
        txt.window_create("end", window=wrap, stretch=True)
        txt.insert("end", "\n", "fig")

    for kind, val in items:
        if kind == "anchor":
            if val:
                # Text 末尾自带一个隐式换行，end 比实际插入点（end-1c）多一行；
                # 用 end 记账会让目录锚点整体偏一行，点目录后标题被顶出可视区（迭代12 修复）
                marks[val] = txt.index("end-1c")
            continue
        if kind == "img":
            add_image(val)
            continue
        if kind == "table":
            add_table(val)
            continue
        if kind == "footer":
            txt.insert("end", val + "\n", "cap")
            continue
        tag = kind if kind in ("h1", "h2", "h3", "p", "li", "cap",
                               "tip", "warn", "ok") else "p"
        txt.insert("end", val + "\n", tag)
    txt.configure(state="disabled")

    # ---------------------------------------------------------------- 响应式重排
    state = {"img_w": 0, "job": None, "width": 0, "active": None, "sync_job": None}

    MAX_COL = p(720)     # 最大化后的阅读栏上限：正文一行别拉得太长，居中留白

    def content_w():
        try:
            w = txt.winfo_width()
        except Exception:
            return 0
        if w < 120:
            return 0
        hpad = p(26)
        if w > MAX_COL + 2 * p(26):
            hpad = max(p(26), int((w - MAX_COL) / 2))
        try:
            if abs(int(txt.cget("padx")) - hpad) > 2:
                txt.configure(padx=hpad)
        except Exception:
            pass
        return max(p(300), w - 2 * hpad - p(8))

    def layout_tables(cw):
        for meta in tables:
            ncol, weights = meta["ncol"], meta["weights"]
            avail = max(p(260), cw - 2 * p(14) - ncol - 1)
            total = float(sum(weights)) or 1.0
            colw = [max(p(52), int(avail * w / total)) for w in weights]
            for r, c, lab in meta["labels"]:
                try:
                    lab.configure(wraplength=max(p(36), colw[c] - 2 * p(10)))
                except Exception:
                    pass
            for c in range(ncol):
                try:
                    meta["box"].grid_columnconfigure(c, minsize=colw[c], weight=1)
                except Exception:
                    pass

    def layout_images(cw):
        if not imgs:
            return
        # 与正文同宽（上限 860）：普通窗口约 700，最大化后放大到 860 仍清晰
        target = min(860, max(p(300), cw - 2 * p(14)))
        if abs(target - state["img_w"]) < 24 and state["img_w"]:
            return
        state["img_w"] = target
        for it in imgs:
            if abs(it["label"].winfo_width() - target) <= 0 and target == 0:
                continue
            ph = _photo(it["src"], target)
            if ph is None:
                continue
            it["photo"] = ph
            images[it["idx"]] = ph          # 同步引用列表，保持长度=截图数
            try:
                it["label"].configure(image=ph)
            except Exception:
                pass

    def relayout(force=False):
        cw = content_w()
        if not cw:
            return
        if not force and cw == state["width"]:
            return
        state["width"] = cw
        layout_tables(cw)
        layout_images(cw)

    def on_conf(event):
        if event.widget is not txt:
            return
        try:
            state["job"] and win.after_cancel(state["job"])
        except Exception:
            pass
        state["job"] = win.after(140, relayout)

    txt.bind("<Configure>", on_conf)
    win.after_idle(lambda: relayout(True))

    # ---------------------------------------------------------------- 目录与滚动同步（迭代12）
    def _mark_line(anchor):
        m = marks.get(anchor)
        if not m:
            return None
        try:
            return int(str(txt.index(m)).split(".")[0])
        except Exception:
            return None

    def _paint_active(active):
        for aa, ll in nav_rows:
            on = (aa == active)
            try:
                ll.configure(bg=SEAL_SOFT if on else SIDE,
                             fg="#a3262b" if on else MUTED,
                             font=(fam, app.f_ui_xs[1], "bold") if on
                             else app.f_ui_xs)
            except Exception:
                pass
        state["active"] = active

    def _sync_active(_e=None):
        if not chapters or not nav_rows:
            return
        try:
            top_line = int(str(txt.index("@0,0")).split(".")[0])
        except Exception:
            return
        active = chapters[0][0]
        for a, _t in chapters:
            ln = _mark_line(a)
            if ln is not None and ln <= top_line + 1:
                active = a
            elif ln is not None and ln > top_line + 1:
                break
        if active != state.get("active"):
            _paint_active(active)

    def _schedule_sync(_e=None):
        if state.get("sync_job") is not None:
            return
        try:
            state["sync_job"] = win.after(50, _run_sync_job)
        except Exception:
            _sync_active()

    def _run_sync_job():
        state["sync_job"] = None
        _sync_active()

    nav_rows = []
    for anchor, title in chapters:
        short = re.split(r"[：:]", title, 1)[0].strip()
        lab = tk.Label(nav_list, text=short, font=app.f_ui_xs, fg=MUTED,
                       bg=SIDE, anchor="w", cursor="hand2",
                       wraplength=p(158), justify="left",
                       padx=p(16), pady=p(3))
        lab.pack(fill="x")
        nav_rows.append((anchor, lab))

        def go(_e=None, a=anchor):
            # 点目录：高亮当前章，并用 yview(index) 把该章标题精确滚到顶部；
            # 旧实现按「行号/总行数」算比例，图片表格占高时落点严重偏移，看着像没动。
            _paint_active(a)
            mark = marks.get(a)
            if mark:
                try:
                    txt.update_idletasks()
                    txt.yview(mark)
                except Exception:
                    pass
            _schedule_sync()
            return "break"

        lab.bind("<Button-1>", go)

    if nav_rows:
        _paint_active(nav_rows[0][0])

    def _wheel_scroll(e):
        """整页连续滚动：鼠标停在截图/表格/目录/正文上都交给同一个 TextView 滚动。"""
        try:
            step = int(-e.delta / 120) if getattr(e, "delta", 0) else 0
            if step:
                txt.yview_scroll(step * 3, "units")
            _schedule_sync()
        except Exception:
            pass
        return "break"

    def _bind_wheel(w):
        try:
            w.bind("<MouseWheel>", _wheel_scroll)
        except Exception:
            pass
        for ch in w.winfo_children():
            _bind_wheel(ch)

    _bind_wheel(mid)
    txt.bind("<MouseWheel>", _wheel_scroll)

    win._manual_images = images
    win._manual_marks = marks
    win._manual_text = txt
    win._manual_chapters = chapters
    win._manual_relayout = lambda: relayout(True)
    win._manual_tables = tables
    win._manual_zoom = toggle_max

    # ---------------------------------------------------------------- 页脚
    # 迭代12：去掉「关闭」按钮（窗口右上角 X / Esc 均可关闭），只保留「启动时显示用户手册」开关
    foot = app._sheet_foot(win, body, cancel_text=None)
    if show_var is not None:
        chk = app._check(foot, "启动时显示用户手册", show_var,
                         surface=foot.cget("bg"))
        chk.pack(side="left", pady=p(4))

        # 点一下写一次设置：不往共享的 manual_show 上挂 trace，免得每开一次
        # 手册就给变量多挂一个回调（开 10 次就保存 10 遍）。
        def _save_click(_e=None):
            try:
                app.save_settings()
            except Exception:
                pass

        def _bind_save(w):
            try:
                w.bind("<ButtonRelease-1>", _save_click, add="+")
            except Exception:
                pass
            for ch in w.winfo_children():
                _bind_save(ch)
        _bind_save(chk)
    return body
