# -*- mode: python ; coding: utf-8 -*-
"""光纤-裸板 780 老化监控 v2 的 Windows 单文件打包配置。"""

from pathlib import Path


project_dir = Path(SPECPATH)
icon_file = project_dir / "assets" / "laser780.ico"

a = Analysis(
    [str(project_dir / "main_v2.py")],
    pathex=[str(project_dir)],
    binaries=[],
    datas=[(str(icon_file), "assets")],
    hiddenimports=["serial.tools.list_ports", "xlsxwriter"],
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
    name="laser780_v2",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(icon_file),
)
