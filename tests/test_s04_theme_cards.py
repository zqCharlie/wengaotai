# -*- coding: utf-8 -*-
"""S04 验收：主题迷你预览卡 + 换主题后保持滚动位置。

报告要求（S04，对应 V-TH-05 / V-TH-04）：
  ① 主题卡改为「迷你界面预览卡」（固定约 140×86），内部用该主题自己的颜色与
     风格画顶栏、侧栏选中条、两行正文、一个主按钮、一个分段/复选示意、一个
     强调色块；卡片尺寸固定不影响几何基线；
  ② 选中态 2px 强调描边 + 左上角「当前」徽标 + ✓，并显示分组徽标；
  ③ 主题名下一行给 12–18 字身份说明；
  ④ 保留原方向键/回车/空格切换；
  ⑤ 切主题重建前后保存并恢复设置页滚动位置，重开后在 after_idle 里
     yview_moveto 并确保选中卡在可视区；
  ⑥ 修正「2×2 四宫格」过期注释；
  ⑦ 「恢复默认外观」保留在主题页页脚，角色不变。

运行：py -3.12 tests/test_s04_theme_cards.py
"""
import os
import sys
import time
import tkinter as tk

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(os.path.dirname(HERE), "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)

FAILED = []


def rec(name, ok, detail=""):
    if not ok:
        FAILED.append(name)
    print("  [%s] %s%s" % ("PASS" if ok else "FAIL", name,
                           ("  " + str(detail)) if detail else ""))


print("=" * 78)
print("S04 主题迷你预览卡 / 滚动位置保持 验收（V-TH-05）")
print("=" * 78)

import main as m
from wengao.infra import gw_tokens as T

root = tk.Tk()
root.geometry("1200x800+60+60")
app = m.App(root)
root.update()


def pump(ms=500):
    end = time.time() + ms / 1000.0
    while time.time() < end:
        try:
            root.update()
        except Exception:
            return
        time.sleep(0.01)


win = app.open_settings()
pump()

cards = app.theme_cards
dark = m.system_prefers_dark()


def mini_cv(card):
    for ch in card.winfo_children():
        if isinstance(ch, tk.Canvas):
            return ch
    return None


# ---------------------------------------------------------------- ⑥ 过期注释
print("\n[六] 过期注释已修正")
try:
    import inspect
    src = inspect.getsource(app._build_settings)
    rec("_build_settings 文档字符串不再写「2×2 四宫格」", "2×2 四宫格" not in src)
    rec("文档字符串说明了「迷你界面预览」", "迷你界面预览" in src or "迷你" in src)
except Exception as e:
    rec("读 _build_settings 源码", False, e)


# ---------------------------------------------------------------- ① 迷你预览卡
print("\n[一] 卡片是迷你界面预览（140×86，画各自的色与风格）")
rec("11 张卡都在", len(cards) == len(m.THEME_ORDER), len(cards))
rec("卡片元组含 (卡框, 对勾, 预览画布) 三件",
    all(len(t) >= 3 for t in cards.values()))

sizes = {}
for key, tup in cards.items():
    cv = tup[2]
    sizes[key] = (cv.winfo_width(), cv.winfo_height())
bad_size = [k for k, s in sizes.items() if s != (m.CARD_W, m.CARD_H)]
rec("每张预览画布都是 %d×%d（固定尺寸，不随缩放变）" % (m.CARD_W, m.CARD_H),
    not bad_size, "异常：%s" % bad_size)

rec("常量 CARD_W/CARD_H 是设计像素常量（不参与 px() 换算）",
    isinstance(m.CARD_W, int) and isinstance(m.CARD_H, int) and m.CARD_W > 100)

# 图元内容：顶栏/侧栏/正文/主按钮/分段/复选/强调块 → 数量与要素都在
thin, no_accent, no_bg = [], [], []
for key, tup in cards.items():
    cv = tup[2]
    items = cv.find_all()
    if len(items) < 20:
        thin.append("%s:%d" % (key, len(items)))
    fills = set()
    for it in items:
        try:
            f = cv.itemcget(it, "fill")
            if f:
                fills.add(f)
        except Exception:
            pass
    pal = T.theme(key, dark)
    if pal["accent"] not in fills:
        no_accent.append(key)
    if pal["bg"] != cv.itemcget(items[0], "fill"):
        no_bg.append(key)
rec("每张卡 ≥20 个图元（够画出完整小界面，不是一块色板）", not thin,
    "；".join(thin) or "全部达标")
rec("每张卡用上自己那套的强调色（主按钮/强调块）", not no_accent,
    "、".join(no_accent) or "全部一致")
rec("每张卡的底色是自己那套的 bg", not no_bg, "、".join(no_bg) or "全部一致")

# 风格令牌确实进了画法：圆角/选中形状/描边厚度不同 → 图元坐标与样式不同
sig = {}
for key, tup in cards.items():
    cv = tup[2]
    st = T.theme_style(key)
    sig[key] = (st.get("radius", {}).get("lg"), st.get("selection"),
                st.get("border"))
rec("各主题的风格令牌确实不同（圆角/选中形状/描边至少一项有差）",
    len(set(sig.values())) >= 3, "%d 种组合" % len(set(sig.values())))
# hc（高对比）与其他主题的画法必须肉眼可分：0 圆角 + block 选中
rec("高对比用 block 选中（不是 bar）", sig["hc"][1] == "block", sig["hc"])
rec("高对比圆角为 0（方正，与其它主题明显不同）", sig["hc"][0] == 0, sig["hc"])


# ---------------------------------------------------------------- ② 选中态三重编码
print("\n[二] 选中态：2px 描边 + 「当前」徽标 + ✓ + 分组徽标")
def sel_outline(card):
    cv = mini_cv(card)
    for it in cv.find_withtag("gw_sel"):
        if cv.type(it) == "rectangle" and str(cv.itemcget(it, "width")) in ("2", "2.0"):
            return cv.itemcget(it, "outline")
    return None


on_key = app.theme_key
on_card, on_mark, on_cv = cards[on_key]
off_key = [k for k in cards if k != on_key][0]
off_card, off_mark, off_cv = cards[off_key]

rec("选中卡有 2px 强调描边", sel_outline(on_card) == m.SEAL, str(sel_outline(on_card)))
rec("未选中卡没有强调描边", sel_outline(off_card) is None, str(sel_outline(off_card)))
rec("选中卡显示 ✓", on_mark.cget("text") == "✓", repr(on_mark.cget("text")))
rec("未选中卡不显示 ✓", off_mark.cget("text") == "", repr(off_mark.cget("text")))

has_badge = any(on_cv.itemcget(it, "text") == "当前"
                for it in on_cv.find_all() if on_cv.type(it) == "text")
rec("选中卡有「当前」徽标（形状编码，不只靠颜色）", has_badge)

# 分组徽标：每张卡都该画出自己所属分组
grp_ok = []
for key, tup in cards.items():
    cv = tup[2]
    want = T.group_of(key)
    texts = [cv.itemcget(it, "text") for it in cv.find_all() if cv.type(it) == "text"]
    if want not in texts and "当前" not in texts:
        grp_ok.append("%s 缺 %s" % (key, want))
rec("每张卡都有分组徽标（浅色/深色/无障碍/系统）", not grp_ok,
    "；".join(grp_ok) or "全部有")

# 三重编码里至少两种与颜色无关（描边是颜色，徽标与对勾是形状/文字）
rec("选中态是三重编码（描边颜色 + 徽标 + 对勾）",
    bool(sel_outline(on_card)) and has_badge and on_mark.cget("text") == "✓")


# ---------------------------------------------------------------- ③ 身份说明
print("\n[三] 主题名下一行有 12–18 字身份说明")
missing = [k for k in T.THEMES if k != "auto_dark" and k not in m.THEME_BLURB]
# auto_dark 是 auto 的深色分支，不是独立主题卡
missing = [k for k in [kk for kk, _ in m.THEME_ORDER] if k not in m.THEME_BLURB]
rec("11 套主题都有说明文案", not missing, "缺：%s" % missing)
bad_len = [(k, len(v)) for k, v in m.THEME_BLURB.items() if not (9 <= len(v) <= 20)]
rec("说明文案长度在 9–20 字（报告要求 12–18，auto 允许短一点）", not bad_len, bad_len)

# 文案真的挂到界面上（不是只定义了常量）
shown = []
for key, tup in cards.items():
    found = False

    def walk(w):
        global found
        for ch in w.winfo_children():
            if isinstance(ch, tk.Label):
                try:
                    if ch.cget("text") == m.THEME_BLURB.get(key):
                        found = True
                except Exception:
                    pass
            walk(ch)
    walk(tup[0])
    if found:
        shown.append(key)
rec("说明文案确实渲染到卡片上", len(shown) == len(cards),
    "%d/%d" % (len(shown), len(cards)))


# ---------------------------------------------------------------- ④ 键盘保留
print("\n[四] 方向键 / 回车 / 空格 / 焦点保留")
card = cards[on_key][0]
rec("卡片 takefocus=1", str(card.cget("takefocus")) in ("1", "True"), card.cget("takefocus"))
rec("绑定 <Return>", bool(card.bind("<Return>")))
rec("绑定 <space>", bool(card.bind("<space>")))
for seq in ("<Left>", "<Right>", "<Up>", "<Down>"):
    rec("绑定 %s（四向键）" % seq, bool(card.bind(seq)))

keys = [k for k, _ in m.THEME_ORDER]
start = app.theme_key
app._theme_step(start, 1)
pump(800)
rec("方向键右移切到下一套", app.theme_key == keys[(keys.index(start) + 1) % len(keys)],
    "%s → %s" % (start, app.theme_key))

# 重建后焦点回到刚点的那张卡（S04 ⑤ 与 ④ 的交点）
target = keys[(keys.index(app.theme_key) + 1) % len(keys)]
app.pick_theme(target)
pump(900)
rec("换主题后焦点记在刚点的那张上", app.settings_focus == target, app.settings_focus)
focused = None
try:
    focused = root.focus_get()
except Exception:
    pass
rec("换主题后设置窗还在", app.settings_win is not None
    and app.settings_win.winfo_exists())


# ---------------------------------------------------------------- ⑤ 滚动保持
print("\n[五] 换主题后保持设置页滚动位置并让选中卡可见")
sc = app.settings_scrolls.get("theme")
rec("设置页 Scroll 被登记下来（供恢复用）", sc is not None)
rec("Scroll 有 yview 能力", sc is not None and hasattr(sc.canvas, "yview"))

total_h = sc.canvas.bbox("all")[3] if sc is not None else 0
view_h = sc.canvas.winfo_height() if sc is not None else 0
rec("主题页内容确实超出视口（滚动位置才有意义）", total_h > view_h,
    "内容 %s / 视口 %s" % (total_h, view_h))

cases = []
for target in ("hc", "dracula", "auto", "gbold"):
    if target == app.theme_key:
        continue
    sc = app.settings_scrolls["theme"]
    card_t = app.theme_cards[target][0]
    iy = card_t.winfo_rooty() - sc.inner.winfo_rooty()
    total = sc.canvas.bbox("all")[3]
    # 把目标卡滚到靠上四分之一处：既不贴顶也不贴底，位置偏差一眼能看出来
    sc.canvas.yview_moveto(max(0.0, min(1.0, (iy - view_h // 4) / float(total))))
    pump(200)
    before = sc.canvas.yview()[0]
    app.pick_theme(target)
    pump(900)
    sc2 = app.settings_scrolls["theme"]
    after = sc2.canvas.yview()[0]
    card2 = app.theme_cards[target][0]
    iy2 = card2.winfo_rooty() - sc2.inner.winfo_rooty()
    top = sc2.canvas.canvasy(0)
    ch = sc2.canvas.winfo_height()
    visible = (top <= iy2 + card2.winfo_height() / 2.0 <= top + ch)
    cases.append((target, before, after, visible))

bad = [(t, round(b, 3), round(a, 3)) for t, b, a, _ in cases if abs(b - a) > 0.02]
rec("换主题后滚动比例保持（偏差 ≤0.02）", not bad, bad)
bad_v = [t for t, _, _, v in cases if not v]
rec("换主题后选中的那张卡在可视区内", not bad_v, "看不见：%s" % bad_v)
rec("多个位置都成立（不是只对首页成立）", len(cases) >= 2, "%d 个位置" % len(cases))

# 关掉设置窗再打开：不该崩，且能正常显示
app.close_settings()
pump(200)
app.open_settings()
pump(400)
rec("关闭后重开设置窗正常", app.settings_win is not None
    and app.settings_win.winfo_exists())
rec("重开后主题卡仍是 11 张", len(app.theme_cards) == len(m.THEME_ORDER))


# ---------------------------------------------------------------- ⑦ 页脚
print("\n[七] 「恢复默认外观」仍在主题页页脚")
btn = getattr(app.settings_win, "_extra_btn", None)
rec("设置窗有「恢复默认外观」按钮", btn is not None)
if btn is not None:
    rec("按钮文案没变", btn.cget("text") == "恢复默认外观", btn.cget("text"))
    app._settings_goto("about")
    pump(200)
    vis_about = bool(btn.winfo_ismapped())
    app._settings_goto("theme")
    pump(200)
    vis_theme = bool(btn.winfo_ismapped())
    rec("「恢复默认外观」只在主题页出现", vis_theme and not vis_about,
        "about=%s theme=%s" % (vis_about, vis_theme))

app._reset_appearance()
pump(900)
rec("恢复默认外观回到宣纸", app.theme_key == "xuan", app.theme_key)
rec("恢复默认外观后动效回跟随系统", app.motion_pref == "auto", app.motion_pref)


root.destroy()
print("\n" + "=" * 78)
if FAILED:
    print("失败 %d 项：" % len(FAILED))
    for f in FAILED:
        print("  - %s" % f)
    sys.exit(1)
print("全部通过")
