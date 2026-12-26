# -*- mode: python ; coding: utf-8 -*-

import os

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

# spec 里的 datas/version/icon 相对本文件所在目录（build/）解析，
# 打包产物路径由命令行 --distpath / --workpath 决定（相对当前工作目录）。
HERE = os.path.dirname(os.path.abspath(SPEC))
ROOT = os.path.dirname(HERE)


def _rel(*parts):
    """相对仓库根的路径，转成 spec 能用的绝对路径。"""
    return os.path.join(ROOT, *parts)


# tkinterdnd2 自带 tkdnd 的 Tcl 二进制（win-x64 的 .dll 与 .tcl）。
# 只 import 不 datas 的话，源码里能拖、exe 里一拖就 ModuleNotFound/TclError。
#
# 质检 R4：原过滤条件
#     if 'win' in path or path.endswith(('.tcl', '.tm'))
# 有两个漏洞，实测 113 条几乎全进来了（包内 tkdnd 106/113）：
#   ① `'win' in path` 会命中 win-x86 / win-arm64 / win-x64-tcl9，不只 win-x64；
#   ② 后半句 `.tcl` 几乎放行所有平台——每个 linux/osx 目录里都有 tkdnd.tcl。
# 现在按「目录段」精确判：路径里必须有 `/tkdnd/win-x64/` 这一段。
# 只用 win-x64：本程序是 64 位打包产物，x86/arm64/tcl9 的二进制都是死重量。
# `.lib` 是给 C 链接器用的导入库，运行时只要 .dll 与 .tcl，一并排掉。
# 改动后要用 CArchive TOC 复核条数（应为 9 条）。
def _is_target_tkdnd(src):
    seg = '/' + src.replace('\\', '/').lower().lstrip('/')
    if '/tkdnd/win-x64/' not in seg:
        return False
    return not seg.endswith('.lib')


dnd_datas = [p for p in collect_data_files('tkinterdnd2') if _is_target_tkdnd(p[0])]
dnd_hidden = collect_submodules('tkinterdnd2')

# 质检 Q8：规则目录改成按文件白名单打包——过去整个目录塞进去，
# 于是 rules/*.bak.日期 这类旧格式备份也被打进了 exe（体积白涨、还容易误导排障）。
# 新增规则文件时，请显式加到这份清单里。
RULE_FILES = ['rules/出厂规则.json', 'rules/判据表.json', 'rules/字体源.json', 'rules/文种.json']
rule_datas = [(_rel(p), 'rules') for p in RULE_FILES]

# v4.1.9 分包后 src/ 下多了一层 wengao/：pathex 仍指 src/（入口是 src/main.py，
# 它 import wengao.*）。子包里的模块是「动态可见」的，PyInstaller 靠静态分析
# 追不全，尤其 gw_pdf3 / gw_geom 这类只在函数内部按需 import 的，所以显式列出。
# 这份清单必须与 src/wengao/*/ 下的 .py 一一对应：
# 少一个 → 该模块只在漏打包的 exe 里「ModuleNotFound」（源码跑得通、exe 跑不通）；
# 多一个 → 构建时报 `ERROR: Hidden import 'xxx' not found`，但 PyInstaller 仍然
# 继续产出 exe，很容易把这条 ERROR 当噪声忽略掉（2026-12-26 就撞上过：gw_job 早
# 已搬到 app/ 层，ui/ 那份早没了）。tests/test_repo_shape.py 第七节有磁盘核对闸门。
WENGAO_MODULES = [
    # infra（15）
    'wengao.infra.app_updater', 'wengao.infra.gw_atomic', 'wengao.infra.gw_config',
    'wengao.infra.gw_geomui', 'wengao.infra.gw_journal', 'wengao.infra.gw_log',
    'wengao.infra.gw_migrate', 'wengao.infra.gw_motion', 'wengao.infra.gw_naming',
    'wengao.infra.gw_paths', 'wengao.infra.gw_perf', 'wengao.infra.gw_settings',
    'wengao.infra.gw_tokens', 'wengao.infra.gw_update', 'wengao.infra.gw_update_config',
    # doc（13）
    'wengao.doc.gw_conv', 'wengao.doc.gw_docx', 'wengao.doc.gw_engine',
    'wengao.doc.gw_kinds', 'wengao.doc.gw_layout', 'wengao.doc.gw_measure',
    'wengao.doc.gw_paginate', 'wengao.doc.gw_paint', 'wengao.doc.gw_parse',
    'wengao.doc.gw_pdf', 'wengao.doc.gw_pdf3', 'wengao.doc.gw_rules',
    'wengao.doc.gw_title',
    # check（4）
    'wengao.check.gw_check', 'wengao.check.gw_diag', 'wengao.check.gw_fix',
    'wengao.check.gw_geom',
    # app（3，O21 起的业务编排层）
    'wengao.app.gw_job', 'wengao.app.gw_task', 'wengao.app.gw_taskrun',
    # ui（7）
    'wengao.ui.gw_icons', 'wengao.ui.gw_manual', 'wengao.ui.gw_preview',
    'wengao.ui.gw_stepper', 'wengao.ui.gw_taskui', 'wengao.ui.gw_ui',
    'wengao.ui.gw_wizard',
]

a = Analysis(
    [_rel('src', 'main.py')],
    pathex=[_rel('src')],
    binaries=[],
    datas=[(_rel('src', 'app.ico'), '.'),
           (_rel('src', 'app-32.png'), '.'),
           (_rel('manual'), 'manual'),
           (_rel('tests', 'baseline', 'ui_geometry.json'), '.')] + rule_datas + dnd_datas,
    # pypdfium2 是「预览」的 PDF 渲染内核：PyInstaller 抓不到它的二进制，必须显式收进来。
    # 漏了它的后果是发布版一打开第三步就报「预览组件缺失」——源码跑得通，exe 跑不通。
    hiddenimports=['win32com', 'win32com.client', 'pythoncom', 'pywintypes',
                   'pypdfium2', 'pypdfium2._helpers', 'pypdfium2_raw',
                   'tkinterdnd2', 'tkinterdnd2.TkinterDnD'] + WENGAO_MODULES + dnd_hidden,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='文稿台',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    version=_rel('build', 'version_info.txt'),
    icon=[_rel('src', 'app.ico')],
    manifest=_rel('build', 'app.manifest'),
)
