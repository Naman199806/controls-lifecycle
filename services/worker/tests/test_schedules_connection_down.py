"""'Connection down' alerts (briefs 109 + 113): a live connection that is on and down is delivered as an alert
through the notification schedules, once per outage, to the line's people and managers. In-memory; no database."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import UUID

from worker.schedules import content as C
from worker.schedules.jobs import StoreFacts, connections_down

from schedules_fakes import LINE1, MANAGER, OTHER, OWNER, TECH, FakeFacts, at
from test_schedules import World

CONN = UUID("00000000-0000-0000-0000-0000000c0001")


def down(since=None, reason="the collector reports: OPC UA session closed"):
    return C.ConnectionDown(id=CONN, line_id=LINE1, line_name="Filler line 1", endpoint_label="Filler PLC OPC UA",
                            since=since or at(8), reason=reason)


@dataclass
class DownFacts(FakeFacts):
    down_: list = field(default_factory=list)

    def connections_down(self):
        return list(self.down_)


def test_connection_down_alert_text_link_and_group():
    a = C.connection_down_alert(down())
    assert a.type == "connection_down"
    assert a.title == "Connection down: Filler PLC OPC UA (Filler line 1)"
    assert "the collector reports: OPC UA session closed" in a.text and "2026-12-08 08:00" in a.text
    assert a.link == f"/settings/integrations/connections?id={CONN}"
    assert a.line_ids == (str(LINE1),)
    assert a.group == f"connection_down:{CONN}:2026-12-08T08:00:00+00:00"


def test_connection_down_is_delivered_once_per_outage_to_the_line_and_managers():
    f = DownFacts(down_=[down()])
    w = World(facts=f)
    w.tick(at(8, 5))
    got = {r.user_id for r in w.repo.find(kind="alert")}
    assert got == {OWNER, TECH, MANAGER}
    assert OTHER not in got                                                             # other line's engineer
    row = w.repo.find(kind="alert", user_id=OWNER, channel="in_app")[0]
    assert row.subject == "Connection down: Filler PLC OPC UA (Filler line 1)"
    assert row.data["alert_type"] == "connection_down"
    n = len(w.repo.find(kind="alert"))
    w.tick(at(8, 10))                                                                   # same outage: no repeat
    assert len(w.repo.find(kind="alert")) == n
    f.down_ = [down(since=at(9))]                                                       # a new outage alerts again
    w.tick(at(9, 5))
    assert len(w.repo.find(kind="alert")) > n


def test_facts_without_connections_reader_still_tick():
    w = World(facts=FakeFacts())                                                        # older Facts: no reader
    w.tick(at(8, 5))
    assert w.repo.find(kind="alert") == []


# ---- the store-backed reader (fake store modules) ---------------------------------------------------------

NOW = datetime(2026, 12, 8, 8, 30, tzinfo=timezone.utc)


def _conn(id_, status, health, last_seen=None):
    return SimpleNamespace(id=id_, line_id=LINE1, line_name="Filler line 1", endpoint_label=f"ep-{id_.int}",
                           status=status, health=health, last_seen=last_seen)


class FakeConnStore:
    def __init__(self, conns, maps, events):
        self.conns, self.maps, self.events = conns, maps, events

    def list_connections(self, s, *, cursor=None, limit=None):
        return SimpleNamespace(items=self.conns, next_cursor=None)

    def get_map(self, s, cid):
        return self.maps.get(cid, [])

    def list_events(self, s, cid, *, limit=50):
        return self.events.get(cid, [])


def test_connections_down_reads_collector_reports_and_silence():
    a, b, c, d = (UUID(int=i) for i in (1, 2, 3, 4))
    st = FakeConnStore(
        conns=[_conn(a, "on", {"collector": "down", "error": "socket closed"}),
               _conn(b, "on", {"collector": "up"}),
               _conn(c, "on", {"collector": "up"}),
               _conn(d, "off", {"collector": "down"})],                                  # off: never alerts
        maps={b: [SimpleNamespace(last_seen=NOW - timedelta(minutes=2))],
              c: [SimpleNamespace(last_seen=NOW - timedelta(hours=2))]},
        events={a: [SimpleNamespace(kind="up", at=at(6)), SimpleNamespace(kind="down", at=at(7, 50))]})
    got = connections_down(None, now=NOW, store_module=st)
    assert [x.id for x in got] == [a, c]
    assert got[0].since == at(7, 50) and got[0].reason == "the collector reports: socket closed"
    assert got[1].since == NOW - timedelta(hours=2) and "nothing arrived" in got[1].reason


def test_store_facts_exposes_connections_down():
    assert callable(getattr(StoreFacts, "connections_down", None))
