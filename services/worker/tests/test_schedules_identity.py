"""Brief 377: a source that says it is something else is told once, with before and after and the time, to the people
who get its connection alerts. In-memory, synthetic data."""
from __future__ import annotations

from dataclasses import dataclass, field
from types import SimpleNamespace
from uuid import UUID

from worker.schedules import content as C
from worker.schedules.jobs import identity_changes

from schedules_fakes import LINE1, MANAGER, OTHER, OWNER, TECH, FakeFacts, at
from test_schedules import World

CONN = UUID("00000000-0000-0000-0000-0000000c0377")
BEFORE = {"manufacturer": "Sample Maker", "product": "CPU <@all>", "version": "1.0", "serial": "SAMPLE-1"}
AFTER = {**BEFORE, "version": "1.1", "serial": "SAMPLE-2"}


def changed(when=None, kind="another_device"):
    return C.IdentityChanged(CONN, LINE1, "Filler line 1", "Filler PLC", when or at(8), kind, BEFORE, AFTER)


@dataclass
class Facts(FakeFacts):
    changed_: list = field(default_factory=list)

    def identity_changes(self):
        return list(self.changed_)


def test_the_alert_says_before_after_and_when_without_the_serial_number_or_mentions():
    a = C.identity_changed_alert(changed())
    assert a.type == "connection_identity" and a.title == "Source changed: Filler PLC (Filler line 1)"
    assert "2026-12-08 08:00" in a.text and "another device" in a.text
    assert "Before: Sample Maker CPU all 1.0. Now: Sample Maker CPU all 1.1." in a.text
    assert "serial number changed" in a.text and "SAMPLE-" not in a.text
    assert "nothing is blocked" in a.text and a.line_ids == (str(LINE1),)
    assert a.link == f"/settings/integrations/connections?id={CONN}"


def test_told_once_to_the_people_of_the_connections_alerts():
    f = Facts(changed_=[changed()])
    w = World(facts=f)
    w.tick(at(8, 5))
    assert {r.user_id for r in w.repo.find(kind="alert")} == {OWNER, TECH, MANAGER}
    assert not w.repo.find(kind="alert", user_id=OTHER)
    n = len(w.repo.find(kind="alert"))
    w.tick(at(8, 10))
    assert len(w.repo.find(kind="alert")) == n
    f.changed_ = [changed(at(9), "software_updated")]
    w.tick(at(9, 5))
    assert len(w.repo.find(kind="alert")) > n


def test_the_store_reader_names_the_connection():
    record = SimpleNamespace(connection_id=CONN, changed_at=at(8), change_kind="certificate", previous=BEFORE,
                             identity=AFTER)
    seen = []
    st = SimpleNamespace(changed_since=lambda s, since: seen.append(since) or [
        SimpleNamespace(record=record, line_id=LINE1, line_name="Filler line 1", endpoint_label="Filler PLC")])
    got = identity_changes(None, now=at(9), store_module=st)
    assert got == [C.IdentityChanged(CONN, LINE1, "Filler line 1", "Filler PLC", at(8), "certificate", BEFORE, AFTER)]
    assert (at(9) - seen[0]).days == 7
