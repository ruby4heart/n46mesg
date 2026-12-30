# PyInstaller build definition: python -m PyInstaller sakamichimsg.spec

import re
import sys
from pathlib import Path

version = re.search(r'APP_VERSION = "([\d.]+)"', Path("server.py").read_text(encoding="utf-8"))[1]
version_info = None
binaries = []
if sys.platform == "win32":
    import webview
    from PyInstaller.utils.win32.versioninfo import (
        FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct, VSVersionInfo,
    )

    numbers = tuple(int(part) for part in version.split(".")) + (0,)
    texts = {
        "FileDescription": "sakamichimsg",  # shown by the task manager and in notifications
        "ProductName": "sakamichimsg",
        "FileVersion": version,
        "ProductVersion": version,
    }
    version_info = VSVersionInfo(
        ffi=FixedFileInfo(filevers=numbers, prodvers=numbers),
        kids=[
            StringFileInfo([StringTable("080404b0", [StringStruct(*item) for item in texts.items()])]),
            VarFileInfo([VarStruct("Translation", [0x0804, 1200])]),
        ],
    )

    # pywebview puts the loaders of all processors on PATH, the ARM one first.
    # A copy beside the other libraries is found before those.
    loader = Path(webview.__file__).parent / "lib/runtimes/win-x64/native/WebView2Loader.dll"
    binaries.append((str(loader), "."))

a = Analysis(
    ["desktop.py"],
    binaries=binaries,
    datas=[
        ("index.html", "."),
        ("ui", "ui"),
        ("blog-studio", "blog-studio"),
        ("assets", "assets"),
        ("astrbot-plugin", "astrbot-plugin"),
        ("answering/*.py", "answering"),  # part of the plugin file as well
        ("answering/*.json", "answering"),
    ],
    # Only the tray icon needs Pillow; this codec alone would take 8 MB.
    excludes=["PIL._avif", "PIL._imagingtk", "tkinter"],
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
    version=version_info,
    console=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name="sakamichimsg")
