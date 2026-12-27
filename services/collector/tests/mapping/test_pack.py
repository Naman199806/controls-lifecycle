"""Brief 362: a packed stretch gives every value back exactly (property-based, `.claude/skills/property-based-testing`)."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from hypothesis import given, settings
from hypothesis import strategies as st

from collector.mapping import pack

text = st.text(st.characters(blacklist_categories=("Cs",)), max_size=20)
zone = st.integers(-14 * 60, 14 * 60).map(lambda m: timezone(timedelta(minutes=m)))
moment = st.datetimes(min_value=datetime(1, 1, 2), max_value=datetime(9999, 12, 30), timezones=st.one_of(st.none(), zone))
ts_text = st.one_of(moment.map(lambda d: d.isoformat()), text)
value_text = st.one_of(
    st.one_of(st.none(), st.booleans(), st.integers(), st.integers(-(10**40), 10**40), st.floats(), text).map(json.dumps),
    text,                                   # whatever an older version may have written
)
read_at = st.one_of(st.none(), st.floats(allow_nan=False), st.floats(1.7e9, 1.9e9))
row = st.builds(pack.Row, id=st.integers(1, 2**62), address=st.one_of(st.sampled_from(["a", "b", "ns=2;s=C"]), text),
                ts=ts_text, value=value_text, ts_source=st.one_of(st.sampled_from(["source", "collector"]), text),
                read_at=read_at, gap_at=st.one_of(st.none(), st.just(""), ts_text))
rows = st.lists(row, max_size=60, unique_by=lambda r: r.id).map(lambda rs: sorted(rs, key=lambda r: r.id))


@settings(max_examples=400, deadline=None)
@given(rows)
def test_every_row_comes_back_exactly(given_rows):
    back = pack.decode(pack.encode(given_rows))
    assert [_bits(r) for r in back] == [_bits(r) for r in given_rows]


def _bits(r: pack.Row) -> tuple:
    return r[:5] + (None if r.read_at is None else r.read_at.hex(), r.gap_at)


def test_a_steady_counter_packs_to_a_few_bytes_a_value():
    t0 = datetime(2026, 12, 4, 18, 0, tzinfo=timezone.utc)
    data = [pack.Row(i + 1, f"ns=2;s=M{i % 60:02d}.GoodCount", (t0 + timedelta(seconds=i // 60, microseconds=i)).isoformat(),
                     str(1000 + i // 60), "source", t0.timestamp() + i / 60, None) for i in range(5000)]
    assert len(pack.encode(data)) / len(data) < 12
