"""Run live connections as one Windows service ("ControlsLiveConnection"), or in the foreground in Docker.

Windows (plant IT, an elevated prompt, with the collector installed from the MSI / pip):

    python -m collector.mapping.service --config C:\\ProgramData\\ControlsCollector\\connections install
    python -m collector.mapping.service start

The service runs every `*.toml` in the config folder (one per connection / line) in one process, each with its
own store-and-forward buffer. Docker uses the same entry point in the foreground:

    python -m collector.mapping.service --config /etc/collector/connections foreground

Outbound HTTPS only: the service opens no listening port. See docs/connect/collector.md.
"""
from __future__ import annotations

import asyncio
import logging
import os
import sys
from pathlib import Path
from typing import Optional

log = logging.getLogger("collector.connection")

SERVICE_NAME = "ControlsLiveConnection"
DISPLAY_NAME = "Controls Lifecycle live connection collector (read-only)"
CONFIG_ENV = "COLLECTOR_CONNECTIONS_DIR"


def config_files(folder: Path) -> list[Path]:
    return sorted(p for p in folder.glob("*.toml") if p.is_file())


async def run_folder(folder: Path, stop: asyncio.Event) -> None:
    """Run every connection config in `folder` until `stop` is set. A config error stops only that connection."""
    import httpx

    from collector import tls
    from collector.mapping.config import load_connection_config, make_source
    from collector.mapping.runner import run_connection

    async def one(path: Path) -> None:
        try:
            cfg = load_connection_config(path)
            key = os.environ.get(cfg.api_key_env)
            if not key:
                raise RuntimeError(f"{cfg.api_key_env} is not set")
            http = httpx.Client(base_url=cfg.api_url, headers={"X-API-Key": key}, timeout=30.0, verify=tls.context())
            await run_connection(cfg, source=make_source(cfg), http=http, stop=stop)
        except Exception:  # noqa: BLE001 - log and keep the other connections running
            log.exception("live connection stopped", extra={"config": path.name})

    files = config_files(folder)
    if not files:
        log.warning("no connection configs found", extra={"folder": str(folder)})
    await asyncio.gather(*(one(p) for p in files))


def foreground(folder: Path) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    stop = asyncio.Event()
    try:
        asyncio.run(run_folder(folder, stop))
    except KeyboardInterrupt:
        pass
    return 0


def _windows_service(folder: Optional[Path]):  # pragma: no cover - needs pywin32 on Windows
    import servicemanager
    import win32event
    import win32service
    import win32serviceutil

    class Service(win32serviceutil.ServiceFramework):
        _svc_name_ = SERVICE_NAME
        _svc_display_name_ = DISPLAY_NAME

        def __init__(self, args):
            super().__init__(args)
            self._wait = win32event.CreateEvent(None, 0, 0, None)
            self._loop: Optional[asyncio.AbstractEventLoop] = None
            self._stop: Optional[asyncio.Event] = None

        def SvcStop(self):
            self.ReportServiceStatus(win32service.SERVICE_STOP_PENDING)
            if self._loop and self._stop:
                self._loop.call_soon_threadsafe(self._stop.set)
            win32event.SetEvent(self._wait)

        def SvcDoRun(self):
            servicemanager.LogInfoMsg(f"{SERVICE_NAME} starting")
            target = folder or Path(os.environ.get(CONFIG_ENV, r"C:\ProgramData\ControlsCollector\connections"))
            self._loop = asyncio.new_event_loop()
            self._stop = asyncio.Event()
            self._loop.run_until_complete(run_folder(target, self._stop))

    return Service


def main(argv: Optional[list[str]] = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    folder = None
    if "--config" in args:
        i = args.index("--config")
        folder = Path(args[i + 1])
        del args[i:i + 2]
        os.environ[CONFIG_ENV] = str(folder)
    if args[:1] == ["foreground"]:
        return foreground(folder or Path(os.environ.get(CONFIG_ENV, "/etc/collector/connections")))
    import win32serviceutil  # pragma: no cover

    win32serviceutil.HandleCommandLine(_windows_service(folder), argv=[sys.argv[0], *args])  # pragma: no cover
    return 0  # pragma: no cover


if __name__ == "__main__":
    raise SystemExit(main())
