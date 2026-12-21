"""Operator tool: run the company deletions that are approved and past their 7-day hold (briefs 276, 303).

    python scripts/execute_deletions.py                 list what is due (changes nothing)
    python scripts/execute_deletions.py --execute       delete them, one transaction per company

The worker does this hourly (worker.tenant_delete_due); use the script where no scheduler runs. Needs what the worker
needs: DATABASE_URL (service role), the document store settings and DELETION_SIGNING_KEY. Only deletions that a second
owner or admin approved are listed. Output has company ids and counts only, never content.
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
    from store import make_engine, service_session, tenant_delete

    engine = make_engine(url)
    if not a.execute:
        with service_session(engine) as s:
            due = tenant_delete.due(s)
        for d in due:
            print(f"DUE      {d.tenant_id} (request {d.id})")
        print(f"{len(due)} due; run with --execute to delete" if due else "no deletion is due")
        return 0
    from jobqueue import get_documents
    from worker.jobs_tenant_delete import run_due

    res = run_due(engine, get_documents())
    for d in res["deleted"]:
        print(f"DELETED  {d['tenant_id']}: {d['rows']} rows, {d['files']} files, certificate {d['certificate_id']}")
    if res["failed"]:
        print(f"FAILED   {res['failed']} (see the log; nothing of those companies was removed from the database)",
              file=sys.stderr)
    if not res["due"]:
        print("no deletion is due")
    return 1 if res["failed"] else 0


if __name__ == "__main__":
    sys.exit(main())
