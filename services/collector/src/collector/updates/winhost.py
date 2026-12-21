"""The Windows side of the installer: reuses the download / signature / service calls of ``collector.updater``."""
from __future__ import annotations

import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from collector.updater import SERVICE_NAME, UpdateError, WindowsHost


class WindowsFleetHost(WindowsHost):  # pragma: no cover - Windows only
    def service_exe(self) -> Path:
        r = subprocess.run(["sc.exe", "qc", SERVICE_NAME], capture_output=True, text=True, timeout=30, check=True)
        m = re.search(r'BINARY_PATH_NAME\s*:\s*"?(.+?\.exe)', r.stdout, re.I)
        if not m:
            raise UpdateError("could not read the service's program path")
        return Path(m.group(1))

    def set_service_exe(self, exe: Path) -> None:
        subprocess.run(["sc.exe", "config", SERVICE_NAME, "binPath=", f'"{exe}" service-host'],
                       capture_output=True, timeout=60, check=True)

    def now(self) -> datetime:
        return datetime.now(timezone.utc)

    def local_now(self) -> datetime:
        return datetime.now()
