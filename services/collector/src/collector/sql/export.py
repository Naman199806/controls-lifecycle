"""Write an allow-listed query's rows as CSV into a folder the collector already watches and uploads."""
from __future__ import annotations

import csv
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Optional

from .source import SqlSource


def _cell(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, datetime):
        return v.isoformat(sep=" ")
    return str(v)


def export_csv(source: SqlSource, name: str, out_dir: str | Path,
               params: Optional[Mapping[str, Any]] = None) -> Path:
    """Run `name` and write `<name>-<UTC stamp>.csv` atomically (a .part file, then a rename)."""
    headers, rows = source.run(name, params)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    final = out / f"{name}-{stamp}.csv"
    part = final.with_suffix(".csv.part")
    with part.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(headers)
        w.writerows([_cell(c) for c in r] for r in rows)
    os.replace(part, final)
    return final


__all__ = ["export_csv"]
