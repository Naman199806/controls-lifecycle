"""Local JSON-lines audit log: one line per event. Never contains file contents or the API key."""
from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from pathlib import Path


class AuditLog:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def write(self, event: str, **fields) -> dict:
        line = {"ts": datetime.now(timezone.utc).isoformat(), "service": "collector", "event": event}
        line.update({k: (str(v) if isinstance(v, Path) else v) for k, v in fields.items()})
        with self._lock, self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(line, sort_keys=True) + "\n")
        return line
