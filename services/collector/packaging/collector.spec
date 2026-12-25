# PyInstaller spec: ONE single-file exe, collector.exe, for everything:
#   collector configure | doctor | run | once | service install|remove|start|stop|status
#   collector service-host   (what the Windows Service Control Manager launches)
# Build on Windows from services/collector:
#   py -3.12 -m pip install -e ../../packages/parser -e .[windows]
#   pyinstaller --noconfirm packaging/collector.spec        -> dist/collector.exe
# The installer (packaging/installer.iss) then wraps dist/collector.exe.
# -*- mode: python -*-
import os

from PyInstaller.utils.hooks import collect_all, collect_submodules

HERE = os.path.abspath(os.path.join(SPECPATH, ".."))
SRC = os.path.join(HERE, "src")

# Live sources (brief 334): these are imported when a connection starts, so name them.
live_datas, live_binaries, live_imports = [], [], []
for package in ("asyncua", "psycopg", "psycopg_binary", "paho", "google.protobuf"):
    datas, binaries, imports = collect_all(package)
    live_datas += datas
    live_binaries += binaries
    live_imports += imports
live_imports += collect_submodules("collector") + ["pyodbc", "sqlite3"]

a = Analysis(
    [os.path.join(SRC, "collector", "service.py")],
    pathex=[SRC],
    datas=live_datas,
    binaries=live_binaries,
    hiddenimports=["parser", "defusedxml", "keyring.backends.Windows",
                   "win32timezone", "win32serviceutil", "win32service", "win32event", "servicemanager", "win32profile", "win32security", *live_imports],
    excludes=["tkinter", "test", "unittest"],
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, a.binaries, a.datas, name="collector", console=True, upx=False, onefile=True)
