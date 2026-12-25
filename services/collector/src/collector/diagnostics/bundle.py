"""Build the bundle: logs, versions, buffer state, clock offset, connection tests. Read-only: this PC's own files,
and the same DNS / TLS checks ``collector doctor`` runs against our API. Nothing is sent to a plant system."""
from __future__ import annotations

import logging
import platform
import sys
from collections import deque
from collections.abc import Callable, Iterable
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, Optional

import httpx

from collector import __version__
from collector.diagnostics.redact import redact
from collector import tls
from collector.doctor import Check, check_folders, check_network
from collector.heartbeat import read_buffers

MAX_LINES = 300
MAX_LINE = 1000
LOG_FILES = ("audit.jsonl", "update.jsonl", "update-result.json", "remote-config/settings.json")


class LogTail(logging.Handler):
    """The last lines the running collector logged, in memory: attach to the ``collector`` logger."""

    def __init__(self, lines: int = MAX_LINES) -> None:
        super().__init__()
        self.lines: deque[str] = deque(maxlen=lines)
        self.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(self.format(record)[:MAX_LINE])


def _tail(path: Path) -> list[str]:
    try:
        with path.open("rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - MAX_LINES * MAX_LINE))
            text = f.read().decode("utf-8", "replace")
    except OSError:
        return []
    return [line[:MAX_LINE] for line in text.splitlines()[-MAX_LINES:]]


def clock_offset_s(api_url: str, proxy: Optional[str] = None) -> Optional[float]:
    """Our API's clock minus this PC's, from the Date header of one GET /health."""
    try:
        with httpx.Client(timeout=10.0, proxy=proxy, verify=tls.context()) as http:
            t0 = datetime.now(timezone.utc).timestamp()
            r = http.get(api_url.rstrip("/") + "/health")
            t1 = datetime.now(timezone.utc).timestamp()
        return round(parsedate_to_datetime(r.headers["date"]).timestamp() + 0.5 - (t0 + t1) / 2, 1)
    except (httpx.HTTPError, KeyError, TypeError, ValueError):
        return None


def collect(cfg: Any, *, secrets: Iterable[str] = (), log_tail: Optional[LogTail] = None,
            network_check: Callable[[Any], list[Check]] = check_network,
            offset: Callable[[str, Optional[str]], Optional[float]] = clock_offset_s) -> dict[str, Any]:
    """One redacted bundle. A part that fails says so instead of losing the rest."""
    state = Path(cfg.state_dir)

    def part(fn: Callable[[], Any]) -> Any:
        try:
            return fn()
        except Exception as e:  # noqa: BLE001
            return {"error": f"{type(e).__name__}: {e}"}

    def buffers() -> dict[str, Any]:
        snap = read_buffers(state)
        return {"depth": snap.buffer_depth, "capacity": snap.buffer_capacity,
                "newest_value": snap.last_tag_time.isoformat() if snap.last_tag_time else None}

    bundle = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "versions": {"collector": __version__, "python": sys.version.split()[0], "platform": platform.platform()},
        "buffer": part(buffers),
        "clock_offset_s": part(lambda: offset(cfg.api_url, cfg.proxy)),
        "connection_tests": part(lambda: [{"name": c.name, "ok": c.ok, "detail": c.detail}
                                          for c in [*check_folders(cfg), *network_check(cfg)]]),
        "logs": {**{name: _tail(state / name) for name in LOG_FILES if (state / name).is_file()},
                 **({"collector": list(log_tail.lines)} if log_tail else {})},
    }
    return redact(bundle, secrets)
