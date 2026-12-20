"""Export the API's OpenAPI schema to contracts/openapi.json (stable, sorted keys).

Usage: python scripts/export_openapi.py [--check]
--check exits 1 with a diff summary when the committed file is stale.
"""

from __future__ import annotations

import argparse
import difflib
import json
import sys
from pathlib import Path

TARGET = Path(__file__).resolve().parent.parent / "contracts" / "openapi.json"


def render() -> str:
    from api.main import app

    return json.dumps(app.openapi(), indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def main(argv: list[str] | None = None, target: Path = TARGET) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="fail if the file is stale")
    args = ap.parse_args(argv)
    new = render()
    if args.check:
        old = target.read_text(encoding="utf-8") if target.exists() else ""
        if old == new:
            print("contracts/openapi.json is up to date")
            return 0
        diff = list(difflib.unified_diff(old.splitlines(), new.splitlines(), "committed", "generated", lineterm="", n=0))
        print(f"contracts/openapi.json is stale ({len(diff)} diff lines). Run: python scripts/export_openapi.py && (cd apps/web && npm run gen:api)")
        print("\n".join(diff[:40]))
        return 1
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(new, encoding="utf-8", newline="\n")
    print(f"wrote {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
