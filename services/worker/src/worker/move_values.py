"""``python -m worker.move_values``: move live values to the narrow table (brief 381), by hand, when there is no going
back to the previous release. Stop it at any time and run it again. See docs/runbooks/capacity.md."""
from __future__ import annotations

import argparse
import json
from typing import Optional

from store import live_values_move


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Move old live values to the narrow table, in small steps.")
    ap.add_argument("--batch", type=int, default=5000, help="values in one transaction")
    ap.add_argument("--minutes", type=float, default=None, help="stop after this long (run again to go on)")
    ap.add_argument("--pause", type=float, default=0.0, help="seconds to wait between transactions")
    a = ap.parse_args(argv)
    from worker.jobs import _store_engine

    done = live_values_move.move_values(_store_engine(), batch=a.batch, pause=a.pause,
                       max_seconds=None if a.minutes is None else a.minutes * 60)
    print(json.dumps(done))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
