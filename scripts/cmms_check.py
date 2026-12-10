"""Prove a live CMMS connection with a trial account's key, without the key leaving your machine.

    # MaintainX: the key in an environment variable you set yourself (never on the command line)
    $env:CMMS_CHECK_MAINTAINX_KEY = "<paste>"          # PowerShell;  bash: export CMMS_CHECK_MAINTAINX_KEY=...
    python scripts/cmms_check.py --vendor maintainx [--org-id 12345]

    # Fiix: appKey:accessKey:secretKey in one variable, plus your Fiix address
    $env:CMMS_CHECK_FIIX_KEY = "<appKey>:<accessKey>:<secretKey>"
    python scripts/cmms_check.py --vendor fiix --base-url https://acme.macmms.com

Read-only: MaintainX gets GET requests only, Fiix gets FindRequest only (the same clients and read-only
guard the sync uses; anything else is refused before it is sent). It prints, per resource, how many records
it read and the field NAMES of the first record (never a value, never the key), and whether our mapping
finds every field it needs. Exit code 0: connection works and the mapping covers the needed fields;
1: connection works but a needed field is missing; 2: the connection failed (the reason says why);
3: bad arguments or missing variable.

Paste the output (it holds no values) into the pilot notes or a PR to record that the connection is proven.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Mapping, Optional, TextIO

try:
    from parser.cmms import CHECK_PAGES, CmmsError, explain, format_report, make_client, run_check
    from parser.cmms.check import CheckReport
except ImportError:                                        # run from a checkout without the package installed
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "packages" / "parser" / "src"))
    from parser.cmms import CHECK_PAGES, CmmsError, explain, format_report, make_client, run_check
    from parser.cmms.check import CheckReport

DEFAULT_KEY_ENV = {"maintainx": "CMMS_CHECK_MAINTAINX_KEY", "fiix": "CMMS_CHECK_FIIX_KEY"}
URL_ENV = "CMMS_CHECK_FIIX_URL"
ORG_ENV = "CMMS_CHECK_MAINTAINX_ORG"


def _args(argv: Optional[list[str]]) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Read-only check of a MaintainX or Fiix connection (counts and field "
                                            "names only; never values, never the key).")
    p.add_argument("--vendor", required=True, choices=sorted(DEFAULT_KEY_ENV))
    p.add_argument("--key-env", help="environment variable holding the key (default CMMS_CHECK_<VENDOR>_KEY)")
    p.add_argument("--base-url", help=f"Fiix only: https://<company>.macmms.com (or set {URL_ENV})")
    p.add_argument("--org-id", help=f"MaintainX only, for a key made for several organizations (or set {ORG_ENV})")
    p.add_argument("--pages", type=int, default=CHECK_PAGES, help="pages read per resource (default %(default)s)")
    p.add_argument("--json", action="store_true", help="print the report as JSON")
    return p.parse_args(argv)


def _scrub(text: str, secret: str) -> str:
    """Belt and braces: the report never holds the key, but if a part of it ever did, it is masked."""
    for piece in {secret, *secret.split(":")}:
        if len(piece) >= 6:
            text = text.replace(piece, "***")
    return text


def main(argv: Optional[list[str]] = None, *, environ: Mapping[str, str] = os.environ, transport=None,
         out: TextIO = sys.stdout) -> int:
    a = _args(argv)
    key_env = a.key_env or DEFAULT_KEY_ENV[a.vendor]
    secret = (environ.get(key_env) or "").strip()
    if not secret:
        print(f"Set the key in the environment variable {key_env} first (never pass it on the command line).",
              file=out)
        return 3
    config = {"base_url": a.base_url or environ.get(URL_ENV) or None,
              "organization_id": a.org_id or environ.get(ORG_ENV) or None}
    if a.pages < 1:
        print("--pages must be at least 1", file=out)
        return 3
    try:
        client = make_client(a.vendor, secret, config, transport=transport)
        report = run_check(client, pages=a.pages)
    except CmmsError as exc:                               # bad address, malformed Fiix key: before any request
        reason, message, status = explain(exc, a.vendor)
        report = CheckReport(kind=a.vendor, ok=False, reason=reason, message=message, status=status)
    text = json.dumps(report.to_dict(), indent=2) if a.json else format_report(report)
    print(_scrub(text, secret), file=out)
    if not report.ok:
        return 2
    return 0 if report.mapping_ok else 1


if __name__ == "__main__":
    sys.exit(main())
