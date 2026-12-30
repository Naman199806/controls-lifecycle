"""E2E (brief 377): the source says who it is with the collector's heartbeat, on a real Postgres with RLS. Kept with the
connection, told apart when it changes, alerted once, in the export, gone with the connection, unseen by another tenant.
Synthetic data only.

Needs STORE_TEST_DATABASE_URL pointing at a throwaway database; skips otherwise. Run time: seconds.
"""
from __future__ import annotations

import zipfile
from datetime import timedelta
from types import SimpleNamespace

from sqlalchemy import text

from test_zz_machine_test import T0, _tenant, engine  # noqa: F401  (the same database fixture)

PLC = {"manufacturer": "Sample Maker", "product": "Sample CPU", "version": "1.0", "serial": "SAMPLE-SERIAL-0377"}


def test_who_the_source_is(engine, monkeypatch, caplog, tmp_path):  # noqa: F811
    from v3_harness import make_client, principal

    import store
    from api.routes import connections, machines, plants
    from worker.schedules.content import identity_changed_alert
    from worker.schedules.jobs import identity_changes

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    clock = {"now": T0}
    monkeypatch.setattr(connections, "_now", lambda: clock["now"])
    caplog.set_level("DEBUG")
    c, who = make_client(plants.router, machines.router, connections.router)
    tid, uid = _tenant(engine, "Sample tenant 377 A")
    other_tid, other_uid = _tenant(engine, "Sample tenant 377 B")
    who.current = principal(tenant=tid, user=uid)
    pid = c.post("/plants", json={"name": "Test plant"}).json()["id"]
    lid = c.post(f"/plants/{pid}/lines", json={"name": "Line 1"}).json()["id"]
    cid = c.post("/connections", json={"line_id": lid, "kind": "opcua", "endpoint_label": "Filler PLC"}).json()["id"]

    def beat(minute, identity=None, status="up"):
        clock["now"] = T0 + timedelta(minutes=minute)
        body = {"status": status} if identity is None else {"status": status, "identity": identity}
        r = c.post(f"/connections/{cid}/collector/health", json=body)
        assert r.status_code == 200, r.text

    def shown():
        r = c.get(f"/connections/{cid}/identity")
        assert r.status_code == 200, r.text
        return r.json()

    beat(0)                                                     # an older collector sends none
    assert shown()["reported"] is False
    beat(1, PLC)
    beat(2, PLC)
    got = shown()
    assert got["identity"]["serial"] == PLC["serial"] and got["change"] is None
    assert got["first_seen"] < got["last_seen"]

    with engine.begin() as conn:                                # turned on (mapping the signals is not the point here)
        conn.execute(text("update connection set status = 'on' where id = :c"), {"c": cid})

    beat(30, {**PLC, "version": "1.1"})
    assert shown()["change"]["kind"] == "software_updated"
    beat(60, {**PLC, "version": "1.1", "serial": "SAMPLE-SERIAL-0378"})
    change = shown()["change"]
    assert change["kind"] == "another_device" and change["before"]["serial"] == PLC["serial"]
    beat(61, {**PLC, "version": "1.1", "serial": "SAMPLE-SERIAL-0378"})

    with store.tenant_session(engine, tid, uid) as s:
        alerts = [identity_changed_alert(x) for x in identity_changes(s, now=clock["now"])]
    assert len(alerts) == 1 and str(cid) in alerts[0].link and "SERIAL" not in alerts[0].text
    assert "SAMPLE-SERIAL" not in caplog.text

    with store.tenant_session(engine, tid, uid) as s:           # values and health go on: nothing is blocked
        status = s.conn.execute(text("select status from connection where id = :c"), {"c": cid}).scalar_one()
    assert status == "on"

    who.current = principal(tenant=other_tid, user=other_uid)
    assert c.get(f"/connections/{cid}/identity").status_code == 404
    with store.tenant_session(engine, other_tid, other_uid) as s:
        assert s.conn.execute(text("select count(*) from connection_identity")).scalar_one() == 0
        assert identity_changes(s, now=clock["now"]) == []

    from store import service_session, tenant_export                 # plant data: in the company's own export

    (tmp_path / "docs").mkdir()
    out = tmp_path / "export.zip"
    with service_session(engine) as svc:
        tenant_export.write_export(svc, tid, out, SimpleNamespace(root=tmp_path / "docs"))
    with zipfile.ZipFile(out) as z:
        assert "SAMPLE-SERIAL-0378" in z.read("tables/connection_identity.csv").decode()

    with engine.begin() as conn:                                # gone with the connection
        conn.execute(text("delete from connection where id = :c"), {"c": cid})
        left = conn.execute(text("select count(*) from connection_identity where connection_id = :c"), {"c": cid})
        assert left.scalar_one() == 0
