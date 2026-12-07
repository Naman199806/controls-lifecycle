# PyInstaller spec: two one-file exes.
#   collector.exe          CLI: run | once | doctor   (use this one with NSSM)
#   collector-service.exe  native Windows service via pywin32 (install | start | stop | remove)
# Build on Windows from services/collector:
#   py -3.12 -m pip install -e ../../packages/parser -e .[windows]
#   pyinstaller packaging/collector.spec
# -*- mode: python -*-
import os

HERE = os.path.abspath(os.path.join(SPECPATH, ".."))
SRC = os.path.join(HERE, "src")
COMMON_HIDDEN = ["parser", "defusedxml", "keyring.backends.Windows"]


def one_exe(script, name, hidden):
    a = Analysis([script], pathex=[SRC], hiddenimports=COMMON_HIDDEN + hidden,
                 excludes=["tkinter", "test", "unittest"])
    pyz = PYZ(a.pure)
    return EXE(pyz, a.scripts, a.binaries, a.datas, name=name, console=True,
               upx=False, onefile=True)


cli = one_exe(os.path.join(SRC, "collector", "cli.py"), "collector", [])
svc = one_exe(os.path.join(SRC, "collector", "service.py"), "collector-service",
              ["win32timezone", "win32serviceutil", "servicemanager"])
