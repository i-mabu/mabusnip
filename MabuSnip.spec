# -*- mode: python ; coding: utf-8 -*-
# ------------------
# PyInstaller設定（単体exe）
# ------------------

a = Analysis(
    ['src/mabusnip.py'],
    pathex=[],
    binaries=[],
    datas=[('assets/mabusnip.ico', 'assets'), ('assets/mabusnip.png', 'assets')],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['tkinter', 'PIL.ImageTk'],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='MabuSnip',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon='assets/mabusnip.ico',
    version='version_info.txt',
)
