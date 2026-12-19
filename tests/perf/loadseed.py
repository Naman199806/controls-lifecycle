"""Load seed (brief 274): one synthetic plant company at the size the brief names, to measure how fast the app is
when a plant has 40 lines, 400 machines, a year of stops, 20k tickets and 200 people.

It reuses the set-based SQL steps of ``plantsim.bigplant`` (brief 220) with a different size. Nothing here talks to a
PLC, MES or CMMS; it writes into OUR throwaway database only. Deterministic: the same (scale) gives the same rows.

    python -m tests.perf.loadseed --database-url postgresql://.../perf --scale 0.1     # small, for a laptop
    python -m tests.perf.loadseed --database-url postgresql://.../perf                 # full size (CI)

``scale`` shortens the history and the number of stops, tickets, work orders and incidents with it (never under 42
days, the weekly review reads five weeks); plants, lines, machines and people stay, so pages have the same shape as
at full size. Full size: 40 lines, 400 machines, 200,000 stops, 20,000 tickets, 200 people. About 3.5 M hourly rows
at full size; a laptop with 8 GB should use ``--scale 0.12`` (42 days, ~23k stops, ~2.3k tickets).
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "services" / "plantsim" / "src"))

from plantsim import bigplant  # noqa: E402
from plantsim.bigplant import BigPlant, uid  # noqa: E402

TENANT_NAME = "Load plant (synthetic)"
SEED = 274
PLANTS, LINES, MACHINES, PEOPLE = 4, 40, 400, 200
FULL_STOPS, FULL_TICKETS, FULL_WORK_ORDERS, FULL_INCIDENTS, FULL_BOOK_CHANGES = 200_000, 20_000, 5_000, 5_000, 6_000
SIGNAL_MINUTES = 1440


@dataclass(frozen=True)
class LoadSpec:
    scale: float = 1.0
    seed: int = SEED

    @property
    def days(self) -> int:
        return max(42, round(365 * self.scale))

    def _part(self, full: int) -> int:
        return round(full * min(self.days, 365) / 365)

    @property
    def production_days(self) -> int:
        """Hourly production rows (400 machines x 24 a day) are the slow part on a laptop: a small seed writes the
        last 8 days of them, a full one the whole history."""
        return self.days if self.scale >= 0.5 else min(self.days, 8)

    @property
    def stops(self) -> int:
        return self._part(FULL_STOPS)

    @property
    def tickets(self) -> int:
        return self._part(FULL_TICKETS)


def _steps() -> list[tuple[str, str]]:
    """bigplant's steps, fixed for a plant of more than 300 machines (its raw-signal ids were ``m * 300 + k``)."""
    out = []
    for label, sql in bigplant.STEPS:
        sql = sql.replace("'m * 300 + k'", "'m * %(machines)s + k'").replace("m * 300 + k", "m * %(machines)s + k")
        sql = sql.replace("generate_series(0, 1439) m", "generate_series(0, %(signal_minutes)s - 1) m")
        sql = sql.replace("from generate_series(0, %(hours)s - 1) h cross join",
                          "from generate_series(%(hours)s - %(prod_hours)s, %(hours)s - 1) h cross join")
        sql = sql.replace(bigplant.TENANT_NAME, TENANT_NAME)
        out.append((label, sql))
    # a fifth of the work orders name the part that was swapped (the what-changed page reads these)
    out.append(("part refs", "update work_order set raw_part_ref = 'P-' || lpad((downtime_minutes %% 50)::text, 5, '0') "
                             "where tenant_id = %(t)s and downtime_minutes %% 5 = 0"))
    return out


def _describe(conn, spec: LoadSpec, tid: str) -> BigPlant:
    counts = {t: conn.execute(f"select count(*) from {t} where tenant_id = %s", (tid,)).fetchone()[0]
              for t in bigplant.COUNTED}
    counts["people"] = conn.execute("select count(*) from tenant_member where tenant_id = %s", (tid,)).fetchone()[0]
    return BigPlant(tid, uid(spec.seed, "user", 0), [uid(spec.seed, "plant", i) for i in range(PLANTS)],
                    [uid(spec.seed, "line", i) for i in range(LINES)],
                    [uid(spec.seed, "machine", i) for i in range(MACHINES)], counts)


def seed_load(url: str, spec: LoadSpec = LoadSpec(), *, anchor: Optional[datetime] = None, log=print) -> BigPlant:
    """Fill ``url`` (a libpq URL of a migrated, throwaway database) once; a second call finds the company."""
    import psycopg

    anchor = (anchor or datetime.now(timezone.utc)).replace(minute=0, second=0, microsecond=0)
    with psycopg.connect(url) as conn:
        found = conn.execute("select id from tenant where name = %s", (TENANT_NAME,)).fetchone()
        if found:
            return _describe(conn, spec, str(found[0]))
        tid = uid(spec.seed, "tenant", 0)
        days = spec.days
        p: dict[str, Any] = {
            "seed": spec.seed, "t": tid, "u": uid(spec.seed, "user", 0), "now": anchor,
            "start": anchor - timedelta(days=days), "days": days, "hours": days * 24, "span": days * 86400,
            "plants": PLANTS, "lines": LINES, "machines": MACHINES, "people": PEOPLE, "stops": spec.stops,
            "tickets": spec.tickets, "wos": spec._part(FULL_WORK_ORDERS), "incidents": spec._part(FULL_INCIDENTS),
            "changes": spec._part(FULL_BOOK_CHANGES), "signal_minutes": SIGNAL_MINUTES,
            "prod_hours": spec.production_days * 24,
        }
        for label, sql in _steps():
            t0 = time.perf_counter()
            conn.execute(sql, p)
            log(f"loadseed: {label} {time.perf_counter() - t0:.1f}s")
        conn.commit()
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute("vacuum analyze")
        return _describe(conn, spec, tid)


def main(argv: Optional[list[str]] = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--database-url", required=True, help="libpq URL of a migrated, throwaway database")
    ap.add_argument("--scale", type=float, default=1.0)
    a = ap.parse_args(argv)
    from tests.load.localdb import libpq_url, migrate

    t0 = time.perf_counter()
    migrate(a.database_url)
    got = seed_load(libpq_url(a.database_url), LoadSpec(a.scale))
    print(json.dumps({"tenant_id": got.tenant_id, "counts": got.counts, "seconds": round(time.perf_counter() - t0, 1)}))


if __name__ == "__main__":
    main()
