"""Operator tool: remove GPS and other hidden data from pictures already stored (brief 323). Safe to run again.

    python scripts/clean_stored_images.py                  count what would change (changes nothing)
    python scripts/clean_stored_images.py --execute        rewrite those pictures
    python scripts/clean_stored_images.py --list-refused   also name the files that cannot be cleaned

Needs what the worker needs: DATABASE_URL (service role) and the document store settings. New uploads are already
cleaned on the way in, so this is run once after upgrading.
"""
from __future__ import annotations

import argparse
import os
import sys


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--execute", action="store_true", help="actually rewrite (default: count only)")
    ap.add_argument("--list-refused", action="store_true", help="print the refs of pictures that cannot be cleaned")
    a = ap.parse_args(argv)
    url = os.environ.get("DATABASE_URL", "").strip()
    if not url:
        print("DATABASE_URL is not set (use the service-role connection)", file=sys.stderr)
        return 2
    from jobqueue import get_documents
    from store import make_engine
    from worker.jobs_clean_images import clean_stored_images

    r = clean_stored_images(make_engine(url), get_documents(), execute=a.execute)
    verb = "changed" if a.execute else "would change"
    print(f"{r.pictures} pictures checked, {r.changed} {verb}, {len(r.refused)} cannot be cleaned, "
          f"{len(r.failed)} failed")
    if not a.execute and r.changed:
        print("run with --execute to rewrite them")
    if a.list_refused:
        for tenant, ref in r.refused:
            print(f"CANNOT CLEAN  {tenant}: {ref}")
    for tenant, ref in r.failed:
        print(f"FAILED        {tenant} (see the log)", file=sys.stderr)
    return 1 if r.failed else 0


if __name__ == "__main__":
    sys.exit(main())
