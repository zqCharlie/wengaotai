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
# 质检 Q8：tkdnd 各平台二进制都进包会白白多几 MB，只收 win 平台。
dnd_datas = [p for p in collect_data_files('tkinterdnd2')
             if 'win' in p[0].replace('\\', '/').lower()
             or p[0].replace('\\', '/').lower().endswith(('.tcl', '.tm'))]
dnd_hidden = collect_submodules('tkinterdnd2')

# 质检 Q8：规则目录改成按文件白名单打包——过去整个目录塞进去，
# 于是 rules/*.bak.日期 这类旧格式备份也被打进了 exe（体积白涨、还容易误导排障）。
# 新增规则文件时，请显式加到这份清单里。
RULE_FILES = ['rules/出厂规则.json', 'rules/判据表.json', 'rules/字体源.json', 'rules/文种.json']
rule_datas = [(_rel(p), 'rules') for p in RULE_FILES]

# v4.1.9 分包后 src/ 下多了一层 wengao/：pathex 仍指 src/（入口是 src/main.py，
# 它 import wengao.*）。子包里的模块是「动态可见」的，PyInstaller 靠静态分析
# 追不全，尤其 gw_pdf3 / gw_geom 这类只在函数内部按需 import 的，所以显式列出。
WENGAO_MODULES = [
    'wengao.infra.gw_config', 'wengao.infra.gw_paths', 'wengao.infra.gw_tokens',
    'wengao.infra.gw_log', 'wengao.infra.gw_journal', 'wengao.infra.gw_migrate',
    'wengao.infra.gw_motion', 'wengao.infra.gw_geomui', 'wengao.infra.gw_update',
    'wengao.infra.gw_update_config', 'wengao.infra.app_updater',
    'wengao.doc.gw_engine', 'wengao.doc.gw_docx', 'wengao.doc.gw_parse',
    'wengao.doc.gw_layout', 'wengao.doc.gw_title', 'wengao.doc.gw_measure',
    'wengao.doc.gw_kinds', 'wengao.doc.gw_paginate', 'wengao.doc.gw_paint',
    'wengao.doc.gw_pdf', 'wengao.doc.gw_pdf3', 'wengao.doc.gw_rules',
    'wengao.check.gw_check', 'wengao.check.gw_geom', 'wengao.check.gw_diag',
    'wengao.ui.gw_ui', 'wengao.ui.gw_manual', 'wengao.ui.gw_preview',
    'wengao.ui.gw_stepper', 'wengao.ui.gw_wizard', 'wengao.ui.gw_job',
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
