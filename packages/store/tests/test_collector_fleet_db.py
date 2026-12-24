"""Collector fleet (brief 302): pure rules, then the SQL on a real Postgres with RLS. Sample data only."""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from store import StoreInvalidTransition, StoreNotFound, audit, connections, lines, machines, plants
from store import collector_fleet as fleet
from store.errors import StoreInvalidInput

NOW = datetime(2026, 12, 1, 8, 0, tzinfo=timezone.utc)


def rel(version, stage="all"):
    return fleet.Release(version, "{}", "sig", stage, NOW)


def manifest(version):
    return json.dumps({"version": version, "url": "https://api.example.test/x.exe", "sha256": "a" * 64, "size": 10})


@pytest.mark.parametrize("bad", [
    None, {"write": 1}, {"signals": [1]}, {"signals": {"c": {}}}, {"signals": {"c": [{"value": 1}]}},
    {"signals": {"c": [{"params": {"setpoint": 1}}]}}, {"read": {"x": 1}}, {"read": {"period_ms": True}},
    {"blocked_windows": "x"}, {"blocked_windows": [{"start": "25:00", "end": "01:00"}]},
    {"blocked_windows": [{"start": "01:00", "end": "01:00"}]},
    {"blocked_windows": [{"start": "01:00", "end": "02:00", "days": [7]}]}, {"blocked_windows": [{"kind": 1}]},
    {"signals": {"c": [{"address": "a" * 300_000}]}},
])
def test_the_config_allow_list(bad):
    with pytest.raises(StoreInvalidInput):
        fleet.validate_document(bad)


def test_canary_gets_canary_releases_and_a_rolled_back_one_is_never_offered_again():
    releases = [rel("1.1.0"), rel("1.3.0", "canary"), rel("1.4.0", "halted")]
    assert fleet.choose_release(releases, ring="stable", current="1.0.0").version == "1.1.0"
    assert fleet.choose_release(releases, ring="canary", current="1.0.0").version == "1.3.0"
    assert fleet.choose_release(releases, ring="canary", current="1.0.0", failed=["1.3.0"]).version == "1.1.0"
    assert fleet.choose_release(releases, ring="canary", current="1.3.0") is None


def test_collector_config_diagnostics_releases_and_rls(engine, a, b, svc, tenants):
    user = tenants[0].user_id
    with a() as s:
        line = lines.create(s, plants.create(s, "Fleet plant").id, "Sample line")
        machine = machines.create(s, line.id, "Filler")
        conn = connections.create(s, line.id, "opcua", "Sample PLC")
        c = fleet.check_in(s, site="Fleet site", version="1.0.0")
        again = fleet.check_in(s, site="Fleet site", version="1.0.1")
    assert c.id == again.id and again.version == "1.0.1" and again.ring == "stable"

    signal = {"address": "ns=2;s=State", "machine_id": str(machine.id), "role": "run_state"}
    doc = {"signals": {str(conn.id): [signal]}, "read": {"period_ms": 500}}
    with a() as s:
        v1 = fleet.publish_config(s, c.id, doc, note="first", user_id=user)
        assert [m.address for m in connections.get_map(s, conn.id)] == ["ns=2;s=State"]
        fleet.publish_config(s, c.id, {"read": {"period_ms": 900}}, user_id=user)
        v3 = fleet.revert_config(s, c.id, v1.version, user_id=user)
        assert (v3.version, v3.reverted_from, v3.document["read"]) == (3, 1, {"period_ms": 500})
        assert fleet.pending_config(s, fleet.get_collector(s, c.id)).version == 3
        assert [v.version for v in fleet.list_configs(s, c.id)] == [3, 2, 1]
        actions = [e.action for e in audit.search(s, audit.AuditFilter(action="collector.")).items]
        assert actions.count("collector.config.published") == 2 and "collector.config.reverted" in actions
        with pytest.raises(StoreInvalidInput):
            fleet.publish_config(s, c.id, {"signals": {"not-a-uuid": [signal]}}, user_id=user)
        with pytest.raises(StoreNotFound):
            fleet.get_config(s, c.id, 99)

    with b() as s:                                                    # another company sees nothing
        assert fleet.list_collectors(s).items == []
        for call in (lambda: fleet.get_collector(s, c.id), lambda: fleet.publish_config(s, c.id, {}),
                     lambda: fleet.request_diagnostics(s, c.id, now=NOW)):
            with pytest.raises(StoreNotFound):
                call()
        theirs = fleet.check_in(s, site="Other site", version="1.0.0")

    with svc() as s:                                                  # Racklore staff: every tenant, still tenant-safe
        assert {x.id for x in fleet.list_collectors(s, limit=50).items} >= {c.id, theirs.id}
        first = fleet.list_collectors(s, limit=1)
        assert first.next_cursor and fleet.list_collectors(s, cursor=first.next_cursor).items[0].id != first.items[0].id
        with pytest.raises(StoreNotFound):                            # not with another tenant's connection
            fleet.publish_config(s, theirs.id, {"signals": {str(conn.id): [signal]}}, user_id=None)
        assert fleet.set_ring(s, c.id, "canary", None).ring == "canary"
        with pytest.raises(StoreInvalidInput):
            fleet.set_ring(s, c.id, "beta", None)

    with a() as s:
        d = fleet.request_diagnostics(s, c.id, now=NOW, user_id=user)
        assert fleet.request_diagnostics(s, c.id, now=NOW).id == d.id
        assert fleet.pending_diagnostics(s, fleet.get_collector(s, c.id)) == d.id
        with pytest.raises(StoreNotFound):
            fleet.get_bundle(s, c.id, d.id, now=NOW)
        fleet.save_diagnostics(s, d.id, {"logs": []}, now=NOW)
        with pytest.raises(StoreNotFound):
            fleet.save_diagnostics(s, d.id, {}, now=NOW)
        with pytest.raises(StoreInvalidInput):
            fleet.save_diagnostics(s, d.id, {"x": "y" * (fleet.MAX_BUNDLE_BYTES + 1)}, now=NOW)
        assert fleet.get_bundle(s, c.id, d.id, now=NOW + timedelta(days=29)) == {"logs": []}
        later = NOW + timedelta(days=31)                              # kept 30 days
        assert fleet.list_diagnostics(s, c.id, now=later) == []
        assert fleet.purge_diagnostics(s, later) == 1

    version = f"{uuid.uuid4().int % 1000 + 2}.0.0"
    with svc() as s:
        assert fleet.publish_release(s, manifest(version), "sig").stage == "canary"
        with pytest.raises(StoreInvalidTransition):
            fleet.publish_release(s, manifest(version), "sig")
        for bad in ("not json", manifest("x")):
            with pytest.raises(StoreInvalidInput):
                fleet.publish_release(s, bad, "sig")
        with pytest.raises(StoreInvalidTransition):
            fleet.set_stage(s, version, "all")
    with a() as s:                                                    # members read releases, never write them
        assert fleet.get_release(s, version).stage == "canary"
        fleet.check_in(s, site="Fleet site", version=version)
    with pytest.raises(Exception):
        with a() as s:
            s.conn.execute(text("insert into collector_release (version, manifest, signature) values ('9', 'm', 's')"))
    with svc() as s:
        assert fleet.set_stage(s, version, "all").stage == "all"
        with pytest.raises(StoreInvalidInput):
            fleet.set_stage(s, version, "canary")
        assert fleet.set_stage(s, version, "halted").stage == "halted"
        with pytest.raises(StoreInvalidTransition):
            fleet.set_stage(s, version, "all")
    with a() as s:
        rolled = fleet.check_in(s, site="Fleet site", version="1.0.1",
                                update={"status": "rolled_back", "version": version, "detail": "silent"})
        fleet.check_in(s, site="Fleet site", version="1.0.1", update={"status": "rolled_back", "version": version})
        assert fleet.get_collector(s, c.id).failed_versions == [version] == rolled.failed_versions
        with pytest.raises(StoreInvalidInput):
            fleet.check_in(s, site="Fleet site", version="1", update={"status": "odd"})


def test_a_hosted_file_pause_and_a_held_collector(engine, a, b, svc, tenants):
    """Brief 331: offered only once the file is stored and not paused; a plant may hold one of its own collectors."""
    version = f"{uuid.uuid4().int % 1000 + 2000}.0.0"
    url = f"https://api.example.test{fleet.file_path(version)}"
    text_ = json.dumps({"version": version, "url": url, "sha256": "a" * 64, "size": 10})
    with svc() as s:
        r = fleet.publish_release(s, text_, "sig")
        assert r.hosted and not r.file_ready and r.file_parts == 0
    with a() as s:
        c = fleet.check_in(s, site="Held site", version="1.0.0")
    with svc() as s:
        fleet.set_ring(s, c.id, "canary", None)
    with a() as s:
        c = fleet.find_collector(s, "Held site")
        assert [x.id for x in fleet.tenant_collectors(s) if x.id == c.id] == [c.id]
        assert fleet.offered_to([fleet.get_release(s, version)], c) is None
    with svc() as s:
        fleet.set_file_progress(s, version, parts=1, ready=True)
        fleet.set_file_progress(s, version, parts=0, ready=False)          # a stored file is never taken back
        assert fleet.get_release(s, version).file_ready and fleet.get_release(s, version).file_parts == 1
        assert fleet.set_paused(s, version, True).paused
        assert fleet.offered_to([fleet.get_release(s, version)], c) is None
        assert not fleet.set_paused(s, version, False).paused
    with a() as s:
        assert fleet.offered_to([fleet.get_release(s, version)], c).version == version
        held = fleet.set_updates_paused(s, c.id, True, tenants[0].user_id)
        assert held.updates_paused and not fleet.may_download(fleet.get_release(s, version), [held])
        actions = [e.action for e in audit.search(s, audit.AuditFilter(action="collector.updates")).items]
        assert "collector.updates.paused" in actions
    with b() as s:
        assert fleet.find_collector(s, "Held site") is None
        with pytest.raises(StoreNotFound):
            fleet.set_updates_paused(s, c.id, False, None)
    with svc() as s:
        fleet.set_stage(s, version, "halted")
