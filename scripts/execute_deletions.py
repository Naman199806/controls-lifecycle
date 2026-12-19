"""Operator tool: run the tenant deletions whose 7-day hold is over (brief 276).

    python scripts/execute_deletions.py                 list what is due (changes nothing)
    python scripts/execute_deletions.py --execute       delete them, one transaction per company

Reads DATABASE_URL (the service role) from the environment. For each due request it calls
``store.tenant_admin.execute_deletion``: the proof-of-deletion row is written and every company row is removed.
Object-storage files and backups are the operator's next steps in docs/security/runbook-export-delete.md.
Without ``--execute`` it is read-only. Output has company ids and names only, never content.
"""
from __future__ import annotations

import argparse
import os
import sys


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--execute", action="store_true", help="actually delete (default: list only)")
    a = ap.parse_args(argv)
    url = os.environ.get("DATABASE_URL", "").strip()
    if not url:
        print("DATABASE_URL is not set (use the service-role connection)", file=sys.stderr)
        return 2
    from store import make_engine, service_session, tenant_admin

    engine = make_engine(url)
    with service_session(engine) as s:
        due = tenant_admin.due_deletions(s)
    if not due:
        print("no deletion is due")
        return 0
    failed = 0
    for d in due:
        label = f"{d.tenant_id} requested {d.requested_at:%Y-%m-%d}, hold ended {d.hold_until:%Y-%m-%d}"
        if not a.execute:
            print(f"DUE      {label}")
            continue
        try:
            with service_session(engine) as s:
                res = tenant_admin.execute_deletion(s, d.id)
            print(f"DELETED  {res.tenant_id} ({res.tenant_name}): {sum(res.row_counts.values())} rows, "
                  f"proof {res.log_id}")
        except Exception as e:  # noqa: BLE001 - report and continue with the next company
            failed += 1
            print(f"FAILED   {label}: {type(e).__name__}: {e}", file=sys.stderr)
    if not a.execute:
        print(f"{len(due)} due; run with --execute to delete")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
