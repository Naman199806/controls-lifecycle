"""Brief 358, a long outage on a really full buffer: every reading the plant published is either sent or inside a gap
the server is told of, checked the way the rehearsal checks a shift (truth.py)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import truth as T

from collector.mapping.buffer import SignalBuffer
from collector.sources.base import Value

T0 = datetime(2026, 12, 1, 6, 0, tzinfo=timezone.utc)


def test_a_full_buffer_loses_nothing_without_saying_so(tmp_path):
    log = [T.Reading("A", "M01", "good_count", f"tag{i % 4}", T0 + timedelta(seconds=i), i) for i in range(5000)]
    buffer = SignalBuffer(tmp_path / "full.sqlite", max_rows=1000)
    for r in log:
        buffer.add([Value(r.address, r.value, r.ts)], now=r.ts.timestamp())     # read as it was published
    buffer.close()

    buffer = SignalBuffer(tmp_path / "full.sqlite", max_rows=1000)          # the collector is restarted
    gaps = [(datetime.fromisoformat(g["start"]), datetime.fromisoformat(g["end"])) for g in buffer.gaps()]
    sent = set()
    ids, items = buffer.batch(500)
    while ids:
        sent |= {(i["address"], datetime.fromisoformat(i["ts"])) for i in items}
        buffer.delete(ids)
        ids, items = buffer.batch(500)

    assert gaps and len(sent) < len(log)
    assert not T.lost_outside_gaps(log, sent, {"A": gaps})
