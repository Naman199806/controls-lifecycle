"""Brief 358 item 2: a full buffer says what it dropped. The dropped stretch is kept on disk as a gap that reaches the
server, also after a restart, and the last value of each address in it is kept so the state after it is right."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import httpx

from collector.mapping.buffer import DROPPED_REASON, SignalBuffer
from collector.mapping.uplink import Uplink
from collector.sources.base import Value

CID = "0192e0aa-0000-7000-8000-000000000001"
T0 = datetime(2026, 12, 1, 6, 0, tzinfo=timezone.utc)


def at(s: float) -> datetime:
    return T0 + timedelta(seconds=s)


def feed(b: SignalBuffer, addresses, seconds, start: int = 0) -> None:
    """One value per address per second, read when it happened."""
    for i in range(start, start + seconds):
        b.add([Value(a, i, at(i)) for a in addresses], now=at(i).timestamp())


def dt(text: str) -> datetime:
    return datetime.fromisoformat(text)


def test_nothing_dropped_leaves_no_gap(tmp_path):
    b = SignalBuffer(tmp_path / "b.sqlite", max_rows=100)
    feed(b, ["A"], 100)
    assert b.gaps() == [] and b.dropped == 0 and b.count() == 100


def test_a_really_full_buffer_records_the_dropped_stretch_and_keeps_each_last_value(tmp_path):
    b = SignalBuffer(tmp_path / "b.sqlite", max_rows=1_000)
    feed(b, ["A", "B"], 2_000)                                  # 4,000 values into room for 1,000
    [g] = b.gaps()
    assert g["reason"] == DROPPED_REASON and g["addresses"] == ["A", "B"]
    assert g["start"] == at(0).isoformat()
    assert at(1499) <= dt(g["end"]) <= at(1500)                 # up to the first value kept whole
    ids, items = b.batch(5_000)
    assert len(items) == 1_002 and b.count() == 1_002           # the cap, plus one carried value per address
    assert [(i["address"], i["value"]) for i in items[:3]] == [("A", 1499), ("B", 1499), ("A", 1500)]
    assert b.dropped == 4_000 - 1_002


def test_the_gap_and_the_carried_values_survive_a_restart(tmp_path):
    p = tmp_path / "b.sqlite"
    b = SignalBuffer(p, max_rows=50)
    feed(b, ["A"], 120)
    before, rows = b.gaps(), b.batch(1_000)[1]
    b.close()
    b = SignalBuffer(p, max_rows=50)
    assert b.gaps() == before and b.batch(1_000)[1] == rows
    feed(b, ["A"], 30, start=120)                               # still full after the restart: the same stretch grows
    [g] = b.gaps()
    assert g["start"] == before[0]["start"] and dt(g["end"]) > dt(before[0]["end"])
    assert b.count() == 51


def test_a_buffer_written_by_an_older_version_still_opens_and_reports(tmp_path):
    import sqlite3

    p = tmp_path / "b.sqlite"
    db = sqlite3.connect(p)
    db.execute("CREATE TABLE signal (id INTEGER PRIMARY KEY AUTOINCREMENT, address TEXT NOT NULL, ts TEXT NOT NULL, "
               "value TEXT NOT NULL)")
    db.executemany("INSERT INTO signal (address, ts, value) VALUES ('A', ?, '1')", [(at(i).isoformat(),) for i in range(5)])
    db.commit()
    db.close()
    b = SignalBuffer(p, max_rows=5)
    feed(b, ["A"], 3, start=5)
    assert b.gaps()[0]["start"] == at(0).isoformat() and b.count() == 6


def test_a_value_the_source_only_repeats_does_not_stretch_the_gap_back(tmp_path):
    """A tag that has not changed for a week answers with last week's time on every resubscribe."""
    b = SignalBuffer(tmp_path / "b.sqlite", max_rows=4)
    old = Value("fault", 0, at(-7 * 86400))
    b.add([old], now=at(0).timestamp())
    b.ack(b.next_batch(10)["batch_id"])                          # the server has it
    b.add([old], now=at(10).timestamp())                         # asked again: the same value, the same old time
    feed(b, ["A"], 8, start=11)
    [g] = b.gaps()
    assert dt(g["start"]) >= at(11)


def test_every_value_taken_in_is_sent_or_counted_as_dropped(tmp_path):
    """Also a repeat (same address and time) pushed out of a full buffer: the plant rig adds sent + dropped up."""
    b = SignalBuffer(tmp_path / "b.sqlite", max_rows=3)
    b.add([Value("A", 1, at(1))] * 2, now=at(1).timestamp())
    feed(b, ["B"], 5, start=2)
    assert b.count() + b.dropped == 7


def test_the_first_snapshot_of_a_stale_tag_counts_from_when_it_was_read(tmp_path):
    b = SignalBuffer(tmp_path / "b.sqlite", max_rows=4)
    b.add([Value("fault", 0, at(-7 * 86400))], now=at(0).timestamp())
    b.add([Value("fault", 1, at(1))], now=at(1).timestamp())
    feed(b, ["A"], 8, start=2)
    [g] = b.gaps()
    assert dt(g["start"]) >= at(0)


class Api:
    def __init__(self) -> None:
        self.down = True
        self.calls: list[tuple[str, dict]] = []

    def __call__(self, req: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("down")
        self.calls.append((req.url.path.rsplit("/", 1)[1], json.loads(req.content)))
        return httpx.Response(200, json={})


def uplink(api: Api) -> Uplink:
    return Uplink(httpx.Client(base_url="https://api.example.test", transport=httpx.MockTransport(api)), CID,
                  backoff_base=0, clock=lambda: 0.0)


def test_the_gap_reaches_the_server_before_the_values_after_an_outage_and_a_restart(tmp_path):
    p = tmp_path / "b.sqlite"
    api = Api()
    b = SignalBuffer(p, max_rows=100)
    feed(b, ["A"], 40)
    assert uplink(api).flush(b).error                            # offline: a batch is frozen, then the buffer fills
    feed(b, ["A"], 400, start=40)
    b.close()

    api.down = False
    b = SignalBuffer(p, max_rows=100)
    r = uplink(api).flush(b)
    assert r.error is None
    assert [c[0] for c in api.calls][0] == "gaps"
    [gap] = api.calls[0][1]["items"]
    assert gap["start"] == at(0).isoformat() and dt(gap["end"]) >= at(338)
    sent = [i for kind, body in api.calls if kind == "signals" for i in body["items"]]
    assert [i["value"] for i in sent] == list(range(339, 440))
    assert b.gaps() == [] and b.count() == 0


def test_a_stretch_that_grew_while_it_was_being_sent_is_sent_again(tmp_path):
    b = SignalBuffer(tmp_path / "b.sqlite", max_rows=10)
    feed(b, ["A"], 20)
    sent = b.gaps()
    feed(b, ["A"], 5, start=20)
    b.gaps_sent(sent)
    [g] = b.gaps()
    assert g["start"] == sent[0]["start"] and dt(g["end"]) > dt(sent[0]["end"])


def test_after_an_accepted_upload_the_next_drop_is_its_own_stretch(tmp_path):
    b = SignalBuffer(tmp_path / "b.sqlite", max_rows=10)
    feed(b, ["A"], 20)
    while (batch := b.next_batch(100)):
        b.ack(batch["batch_id"])
    feed(b, ["A"], 20, start=1_000)                              # much later, full again (an old API kept the first gap)
    first, second = b.gaps()
    assert dt(first["end"]) < at(20) and dt(second["start"]) == at(1_000)
