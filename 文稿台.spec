# -*- mode: python ; coding: utf-8 -*-

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

# tkinterdnd2 自带 tkdnd 的 Tcl 二进制（win-x64 的 .dll 与 .tcl）。
# 只 import 不 datas 的话，源码里能拖、exe 里一拖就 ModuleNotFound/TclError。
# 质检 Q8：tkdnd 各平台二进制都进包会白白多几 MB，只收 win 平台。
dnd_datas = [p for p in collect_data_files('tkinterdnd2')
             if 'win' in p[0].replace('\\', '/').lower()
             or p[0].replace('\\', '/').lower().endswith(('.tcl', '.tm'))]
dnd_hidden = collect_submodules('tkinterdnd2')

a = Analysis(
    ['src/main.py'],
    pathex=['src'],
    binaries=[],
    datas=[('src/app.ico', '.'), ('src/app-32.png', '.'), ('规则', '规则'), ('手册', '手册'), ('回归/baseline/ui_geometry.json', '.')] + dnd_datas,
    # pypdfium2 是「预览」的 PDF 渲染内核：PyInstaller 抓不到它的二进制，必须显式收进来。
    # 漏了它的后果是发布版一打开第三步就报「预览组件缺失」——源码跑得通，exe 跑不通。
    hiddenimports=['win32com', 'win32com.client', 'pythoncom', 'pywintypes',
                   'pypdfium2', 'pypdfium2._helpers', 'pypdfium2_raw',
                   'tkinterdnd2', 'tkinterdnd2.TkinterDnD',
                   'app_updater', 'gw_update', 'gw_update_config'] + dnd_hidden,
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
    version='打包/version_info.txt',
    icon=['src/app.ico'],
    manifest='打包/app.manifest',
)
