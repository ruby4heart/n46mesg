# PyInstaller build definition: python -m PyInstaller sakamichimsg.spec

import sys

a = Analysis(
    ["desktop.py"],
    datas=[
        ("index.html", "."),
        ("blog-studio", "blog-studio"),
        ("assets", "assets"),
    ],
    # pystray picks its backend at run time, which PyInstaller cannot see.
    hiddenimports=["pystray._win32"] if sys.platform == "win32" else [],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    exclude_binaries=True,
    name="sakamichimsg",
    icon="assets/icon/sakamichimsg.ico",
    console=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name="sakamichimsg")
