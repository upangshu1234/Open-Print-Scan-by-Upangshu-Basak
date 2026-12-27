# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for OpenPrintScan Windows x64 (.exe) — Made by Upangshu Basak."""

import os
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))

datas = [
    (os.path.join(ROOT, "data", "openprintscan.ico"), "data"),
    (os.path.join(ROOT, "data", "openprintscan.svg"), "data"),
    (os.path.join(ROOT, "data", "fonts"), os.path.join("data", "fonts")),
]
datas += collect_data_files("customtkinter")

hiddenimports = [
    "PIL._tkinter_finder",
    "win32api",
    "win32con",
    "win32print",
    "win32ui",
]
hiddenimports += collect_submodules("openprintscan.backends")
hiddenimports += collect_submodules("windows")

a = Analysis(
    [os.path.join(ROOT, "windows", "launcher.py")],
    pathex=[ROOT],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["gi", "cairo", "pytest"],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="OpenPrintScan-2.3.0-win64",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    icon=os.path.join(ROOT, "data", "openprintscan.ico"),
)
