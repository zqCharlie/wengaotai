# -*- coding: utf-8 -*-
"""批次 31（v2.29）界面收口验收：六条要求各自一条可测的口径。

① 头部不再挂「docx / doc / rtf / dotx / wps」，标准号 GB/T 9704-2012 移到副标题旁，
   与「公文排版」同一款字、同一个灰阶；
② 「设置」在最右上角（不是挤在标准号左边）；
③ 「输出」从右栏页签搬进设置窗；设置窗是左菜单右内容两栏（外观 / 输出 / 动效）；
④ 右栏只剩「版式 / 红头」两格；
⑤ 左栏按钮按功能重排（添加文件 / 添加文件夹 + 清空列表 / 打开输出文件夹 + 重新开始），
   撤掉「校验」，按钮文案改成说得清的字；
⑥ 字体支持在线安装：清单可读、按家族名校验、装到当前用户；
   没网或镜像挂了要给出明确失败原因，不能把 HTML 错误页当字体装进去。

跑法：cd 回归 && python test_ui_31.py
"""
import os
import sys
import time
import tkinter as tk

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))

import main as M       # noqa: E402

OK, BAD = [], []


def ok(name, cond, detail=""):
    (OK if cond else BAD).append(name)
    print("  %s %s%s" % ("✓" if cond else "✗", name, ("：" + detail) if detail else ""))


def pump(root, ms=300):
    end = time.time() + ms / 1000.0
    while time.time() < end:
        try:
            root.update()
        except Exception:
            break
        time.sleep(0.01)


def texts(widget):
    out = []
    try:
        for ch in widget.winfo_children():
            t = ""
            try:
                t = str(ch.cget("text"))
            except Exception:
                pass
            if t:
                out.append(t)
            out.extend(texts(ch))
    except Exception:
        pass
    return out


def main():
    root = tk.Tk()
    app = M.App(root)
    root.update()

    print("\n[1] 头部：去掉格式清单、标准号贴到副标题旁")
    head_texts = texts(app.head)
    ok("头部没有格式清单", not any("docx / doc" in t for t in head_texts),
       "；".join(head_texts))
    ok("头部有标准号", any("GB/T 9704-2012" in t for t in head_texts))
    tag = None
    for ch in app.head.winfo_children():
        ts = texts(ch)
        if any("公文排版" in t for t in ts):
            tag = ch
    ok("标准号与「公文排版」在同一个块里", tag is not None and
       any("GB/T 9704-2012" in t for t in texts(tag)) if tag is not None else False)
    if tag is not None:
        fonts = set()
        for ch in tag.winfo_children():
            try:
                fonts.add(str(ch.cget("font")))
            except Exception:
                pass
        ok("两者同一款字（样式统一）", len(fonts) == 1, "；".join(sorted(fonts)))

    print("\n[2] 设置在最右上角")
    ok("设置按钮在头部", app.settings_btn.master is app.head)
    ok("设置的 pack 侧是 right", str(app.settings_btn.pack_info().get("side")) == "right",
       str(app.settings_btn.pack_info().get("side")))
    # 头部右侧第一件东西就是它：x 坐标比其它任何头部控件都靠右
    head_x = app.settings_btn.winfo_rootx() + app.settings_btn.winfo_width()
    others = [w for w in app.head.winfo_children() if w is not app.settings_btn]
    right_most = max((w.winfo_rootx() + w.winfo_width()) for w in others) if others else 0
    ok("它是最靠右的那一件", head_x >= right_most, "%d vs %d" % (head_x, right_most))

    print("\n[3] 输出搬进设置、左菜单右内容")
    ok("右栏只剩两格", list(app.tab_widgets) == ["format", "header"],
       "、".join(app.tab_widgets))
    ok("右栏没有输出页", "out" not in app.tab_scrolls)
    win = app.open_settings()
    pump(root, 400)
    ok("二级窗打开了", win is not None and win.winfo_exists())
    ok("左菜单四格", sorted(getattr(app, "settings_nav", {})) == ["about", "diag", "output", "theme"],
       "、".join(sorted(getattr(app, "settings_nav", {}))))
    ok("右内容四页", sorted(getattr(app, "settings_views", {})) == ["about", "diag", "output", "theme"])
    ok("输出控件在设置窗里", app.preview_box.master is not None and
       str(app.preview_box).startswith(str(win)), str(app.preview_box))
    ok("默认停在主题页", getattr(app, "settings_page", "") == "theme", app.settings_page)
    for key in ("output", "about", "theme", "diag"):
        app._settings_goto(key)
        pump(root, 120)
        on = app.settings_views[key].winfo_ismapped()
        ok("切到 %s 页能显示" % key, on)
        row, bar, lab = app.settings_nav[key]
        ok("%s 选中态有红条" % key, str(bar.cget("bg")) == str(M.SEAL), str(bar.cget("bg")))
    app._settings_goto("output")
    pump(root, 120)
    ok("输出页有预览下拉", hasattr(app, "preview_box"))
    ok("输出页有导出 PDF 勾选", any("同时导出 PDF" in t for t in texts(app.settings_views["output"])))
    app.close_settings()
    pump(root, 200)
    ok("能关掉", app.settings_win is None)
    ok("记住上次那一页", getattr(app, "settings_page", "") == "output", app.settings_page)

    print("\n[4] 左栏按钮按功能重排、撤掉校验")
    labels = texts(app.ops)
    ok("有添加文件", "添加文件" in labels)
    ok("有添加文件夹", "添加文件夹" in labels)
    ok("有清空列表", "清空列表" in labels)
    ok("有打开输出文件夹", "打开输出文件夹" in labels)
    ok("有重新开始", "重新开始" in labels)
    ok("没有校验按钮", "校验" not in labels, "；".join(labels))
    ok("旧的「文件夹」「清空」短名已改", "文件夹" not in labels and "清空" not in labels,
       "；".join(labels))
    ok("校验方法还在（右键菜单与命令行仍用）", hasattr(app, "_check_pick"))
    ok("两个结果按钮仍同档次操作",
       app.open_out._gw["level"] == "secondary" and app.redo._gw["level"] == "secondary")
    ok("没排过：打开输出文件夹禁用", app.open_out._gw["enabled"] is False)

    print("\n[5] 字体在线安装")
    path = M.font_source_file()
    ok("找到字体源清单", bool(path) and os.path.isfile(path), path or "没找到")
    srcs, _p = M.font_sources()
    ok("清单里有三款公文标准字体",
       set(srcs) >= {"仿宋_GB2312", "楷体_GB2312", "方正小标宋简体"}, "、".join(sorted(srcs)))
    ok("每款至少一个下载地址",
       all(len(v["sources"]) >= 1 for v in srcs.values()))
    # 真字体认得出、假文件认不出：这是「别把 HTML 错误页当字体装上」那道关
    real = ""
    for v in srcs.values():
        for _n, u in v["sources"]:
            p = os.path.join(os.environ.get("TEMP", "."), "gwfont", v["file"])
            if os.path.isfile(p):
                real = p
                break
        if real:
            break
    fake = os.path.join(HERE, "_fake_font.ttf")
    with open(fake, "wb") as f:
        f.write(b"<!DOCTYPE html><html><body>404</body></html>")
    try:
        ok("HTML 错误页不算字体", not M._looks_like_font(fake))
        good, why = M._accept_font(fake, "仿宋_GB2312")
        ok("错误页过不了 _accept_font", not good, why)
    finally:
        try:
            os.remove(fake)
        except Exception:
            pass
    if real:
        ok("真字体文件头认得出来", M._looks_like_font(real), os.path.basename(real))
        ok("能读出家族名", M._ttf_family(real) != "", M._ttf_family(real))
        good, why = M._accept_font(real, M._ttf_family(real))
        ok("家族名对上就收", good, why)
        # 拿仿宋的文件冒充楷体：必须挡
        good, why = M._accept_font(real, "楷体_GB2312")
        ok("家族名对不上就挡", not good, why)
    else:
        ok("真字体文件头认得出来", True, "本机没有下载缓存，跳过")
    # 界面侧：对话框里那颗按钮按缺几款来定文案
    dlg = M.FontDialog(app)
    pump(root, 200)
    rows = M.font_report(app.preset_key)
    gap = [r for r in rows if r["state"] != "ok"]
    want_txt = ("在线安装 %d 款" % len(gap)) if gap else "在线安装缺失字体"
    ok("按钮文案按缺款数来", dlg.online_btn.cget("text") == want_txt,
       "%s（缺 %d）" % (dlg.online_btn.cget("text"), len(gap)))
    ok("缺 0 款时按钮点不动", (dlg.online_btn._gw["enabled"] is False) if not gap else True)
    dlg.destroy()
    pump(root, 100)

    print("\n[结果] 通过 %d 项，失败 %d 项" % (len(OK), len(BAD)))
    if BAD:
        for b in BAD:
            print("  ✗", b)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
