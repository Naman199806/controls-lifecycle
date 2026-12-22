# PyInstaller spec: collector-updater.exe, the separate short-lived process the daily scheduled task runs (brief 277).
# Build on Windows from services/collector, after `pip install -e ../../packages/parser -e .[windows]`:
#   pyinstaller --noconfirm --distpath dist --workpath build packaging/updater.spec    -> dist/collector-updater.exe
# -*- mode: python -*-
import os

HERE = os.path.abspath(os.path.join(SPECPATH, ".."))
SRC = os.path.join(HERE, "src")

a = Analysis(
    [os.path.join(SRC, "collector", "updater.py")],
    pathex=[SRC],
    hiddenimports=["parser", "collector.signing"],
    excludes=["tkinter", "test", "unittest", "paho", "asyncua", "google.protobuf"],
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, a.binaries, a.datas, name="collector-updater", console=True, upx=False, onefile=True)
