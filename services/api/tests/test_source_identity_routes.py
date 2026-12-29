"""Brief 377 without a database: what a heartbeat's identity becomes and what the connection page is given.
The store is a dict; the SQL, RLS, export and delete are proven by tests/e2e/test_zz_source_identity.py."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Optional
from uuid import UUID

import store

from api import source_identity as sid

CID = UUID(int=377)
T0 = datetime(2026, 12, 1, 8, tzinfo=timezone.utc)


@dataclass
class Identity:
    connection_id: UUID
    identity: dict
    first_seen: datetime
    last_seen: datetime
    previous: Optional[dict] = None
    changed_at: Optional[datetime] = None
    change_kind: Optional[str] = None


class Repo:
    Identity = Identity

    def __init__(self):
        self.row: Any = None

    def get(self, s, cid):
        return self.row

    def save(self, s, x):
        self.row = x


def _repo(monkeypatch) -> Repo:
    repo = Repo()
    monkeypatch.setattr(store, "source_identity", repo, raising=False)
    monkeypatch.setitem(__import__("sys").modules, "store.source_identity", repo)
    return repo


def take(minutes, **words):
    sid.take(None, CID, sid.SourceIdentityIn(**words), T0 + timedelta(minutes=minutes))


def test_kept_with_first_and_last_seen_and_a_change_keeps_before_and_after(monkeypatch):
    repo = _repo(monkeypatch)
    assert sid.out(None, CID).reported is False
    take(0)                                                              # the source offers nothing: a normal answer
    assert sid.out(None, CID).reported and repo.row.identity == {}
    take(1, product="Sample\x00 CPU", serial="SAMPLE-1", a_newer_field="x")
    assert repo.row.identity == {"product": "Sample CPU", "serial": "SAMPLE-1"} and repo.row.change_kind is None
    take(2)                                                              # refused this time: nothing is forgotten
    take(3, product="Sample CPU", serial="SAMPLE-1")
    got = sid.out(None, CID)
    assert (got.first_seen, got.last_seen, got.change) == (T0 + timedelta(minutes=1), T0 + timedelta(minutes=3), None)

    take(60, product="Sample CPU", serial="SAMPLE-2")
    got = sid.out(None, CID)
    assert got.change.kind == "another_device" and got.change.fields == ["serial"]
    assert got.change.before.serial == "SAMPLE-1" and got.identity.serial == "SAMPLE-2"
    assert got.change.at == got.first_seen == T0 + timedelta(minutes=60)


def test_two_collectors_that_disagree_do_not_report_a_change_every_minute(monkeypatch):
    repo = _repo(monkeypatch)
    take(0, serial="A")
    take(60, serial="B")
    take(61, serial="A")
    take(62, serial="B")
    assert repo.row.changed_at == T0 + timedelta(minutes=60)
    take(200, serial="A")                                                # much later it is news again
    assert repo.row.changed_at == T0 + timedelta(minutes=200)


def test_a_known_simulator_is_named_with_its_source(monkeypatch):
    _repo(monkeypatch)
    take(0, product="IoT Edge OPC UA PLC")
    got = sid.out(None, CID)
    assert got.simulator.name == "Microsoft OPC PLC simulator" and got.simulator.source.startswith("https://")


def test_the_machine_test_reads_a_listed_simulator_as_simulator():
    from api.routes.machine_tests import what_it_is

    conn = type("C", (), {"kind": "opcua", "endpoint_label": "Filler PLC", "browse": []})()
    assert what_it_is(conn, sample=False, identity={"product": "IoT Edge OPC UA PLC"}) == "simulator"
    assert what_it_is(conn, sample=False, identity={"product": "Sample CPU"}) == "unknown"    # no tag list: no guess
