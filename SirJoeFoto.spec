# -*- mode: python ; coding: utf-8 -*-
# Compilazione: pyinstaller SirJoeFoto.spec
from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs

datas = [("sirjoefoto/assets", "assets")]
datas += collect_data_files("reverse_geocoder")
datas += collect_data_files("pillow_heif")
binaries = collect_dynamic_libs("onnxruntime")

a = Analysis(
    ["sirjoefoto/app.py"],
    pathex=["."],
    binaries=binaries,
    datas=datas,
    hiddenimports=["sirjoefoto", "sirjoefoto.ui.main_window", "send2trash", "tokenizers",
                   "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineCore", "PySide6.QtMultimedia",
                   "PySide6.QtPrintSupport", "scipy.spatial", "scipy.spatial._ckdtree"],
    excludes=["tkinter", "matplotlib", "IPython", "pandas", "PyQt5", "PyQt6", "torch"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="SirJoeFoto",
    icon="sirjoefoto/assets/sirjoefoto.ico",
    console=False,
    upx=False,
    version="installer/version.txt",
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="SirJoeFoto")
