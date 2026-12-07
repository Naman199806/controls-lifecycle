"""Windows service wrapper (pywin32). Install: `collector-service.exe --startup auto install`.

Config path comes from the COLLECTOR_CONFIG environment variable, or collector.toml next to the exe.
See docs/collector.md for the NSSM alternative.
"""
from __future__ import annotations

import os
import sys
import threading
from pathlib import Path

try:  # pywin32 is Windows-only; importing this module elsewhere must not crash
    import servicemanager
    import win32event
    import win32service
    import win32serviceutil
except ImportError:  # pragma: no cover - exercised on Windows only
    win32serviceutil = None


def config_path() -> Path:
    env = os.environ.get("COLLECTOR_CONFIG")
    if env:
        return Path(env)
    base = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path.cwd()
    return base / "collector.toml"


if win32serviceutil is not None:  # pragma: no cover
    from collector.cli import build

    class CollectorService(win32serviceutil.ServiceFramework):
        _svc_name_ = "ControlsLifecycleCollector"
        _svc_display_name_ = "Controls Lifecycle Collector"
        _svc_description_ = "Uploads controller exports to the Controls Lifecycle API (outbound HTTPS only)."

        def __init__(self, args):
            super().__init__(args)
            self.stop_event = threading.Event()
            self.h_stop = win32event.CreateEvent(None, 0, 0, None)

        def SvcStop(self):
            self.ReportServiceStatus(win32service.SERVICE_STOP_PENDING)
            self.stop_event.set()
            win32event.SetEvent(self.h_stop)

        def SvcDoRun(self):
            servicemanager.LogInfoMsg(f"{self._svc_name_} starting, config {config_path()}")
            collector = build(str(config_path()))
            try:
                collector.run_forever(self.stop_event)
            finally:
                collector.client.close()
                collector.outbox.close()

    def main() -> None:
        if len(sys.argv) == 1:
            servicemanager.Initialize()
            servicemanager.PrepareToHostSingle(CollectorService)
            servicemanager.StartServiceCtrlDispatcher()
        else:
            win32serviceutil.HandleCommandLine(CollectorService)

    if __name__ == "__main__":
        main()
