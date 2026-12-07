# PyInstaller spec: ONE single-file exe, collector.exe, for everything:
#   collector configure | doctor | run | once | service install|remove|start|stop|status
#   collector service-host   (what the Windows Service Control Manager launches)
# Build on Windows from services/collector:
#   py -3.12 -m pip install -e ../../packages/parser -e .[windows]
#   pyinstaller --noconfirm packaging/collector.spec        -> dist/collector.exe
# The installer (packaging/installer.iss) then wraps dist/collector.exe.
# -*- mode: python -*-
import os

HERE = os.path.abspath(os.path.join(SPECPATH, ".."))
SRC = os.path.join(HERE, "src")

a = Analysis(
    [os.path.join(SRC, "collector", "service.py")],
    pathex=[SRC],
    hiddenimports=["parser", "defusedxml", "keyring.backends.Windows",
                   "win32timezone", "win32serviceutil", "win32service", "win32event", "servicemanager"],
    excludes=["tkinter", "test", "unittest"],
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, a.binaries, a.datas, name="collector", console=True, upx=False, onefile=True)
