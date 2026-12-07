"""Alert routes over the in-memory store stand-in (the real store is covered by
packages/store/tests/test_alerts_db.py). The router is mounted on a local app here and the job kind
is registered locally; registration in api.main / jobqueue.KINDS is an integration note for the lead."""
from __future__ import annotations

import uuid

import pytest

import store
from api.routes import alerts as alert_routes
from store.alerts import AlertIn
from v3_harness import TENANT_B, USER_B, FakeSession, install_fake_store, make_client, principal
from alerts_fake import install_fake_alerts

SRC = "https://vendor.example/notices/1756-L73"


@pytest.fixture
def api(monkeypatch):
    db = install_fake_store(monkeypatch)
    fake = install_fake_alerts(monkeypatch, db)
    client, who = make_client(alert_routes.router)
    return client, who, fake


def seed(fake, tenant=None, user=None, n=3):
    s = FakeSession(tenant_id=tenant or principal().tenant_id, user_id=user or principal().user_id)
    made = fake.commit_scan(s, {}, [
        AlertIn(kind="lifecycle_change", subject=f"lifecycle:{i}", title=f"1756-L73/B is now End of life {i}",
                body="PLC on Press 1 changed.", old_value="active", new_value="end_of_life",
                catalog_number="1756-L73/B", source_url=SRC, source_note="Confirmed lifecycle record")
        for i in range(n)])
    return [str(a.id) for a in made]


def test_list_newest_first_with_unread_count(api):
    client, _, fake = api
    ids = seed(fake)
    r = client.get("/alerts")
    assert r.status_code == 200, r.text
    body = r.json()
    assert [a["id"] for a in body["items"]] == list(reversed(ids))
    assert body["unread_count"] == 3 and all(a["read"] is False for a in body["items"])
    first = body["items"][0]
    assert first["kind"] == "lifecycle_change" and first["source_url"] == SRC
    assert first["source_note"] == "Confirmed lifecycle record"
    assert client.get("/alerts/unread-count").json() == {"unread": 3}


def test_paging(api):
    client, _, fake = api
    ids = seed(fake, n=5)
    got, cursor = [], None
    while True:
        page = client.get("/alerts", params={"limit": 2, **({"cursor": cursor} if cursor else {})}).json()
        got += [a["id"] for a in page["items"]]
        cursor = page["next_cursor"]
        if not cursor:
            break
    assert got == list(reversed(ids))
    r = client.get("/alerts", params={"cursor": "garbage"})
    assert r.status_code == 400 and r.json()["error"]["code"] == "STORE_INVALID_CURSOR"


def test_mark_read_is_per_user(api):
    client, who, fake = api
    ids = seed(fake)
    r = client.post("/alerts/read", json={"ids": [ids[0], ids[0]]})
    assert r.status_code == 200 and r.json() == {"marked": 1, "unread": 2}
    assert client.post("/alerts/read", json={"ids": [ids[0]]}).json()["marked"] == 0
    unread = client.get("/alerts", params={"unread_only": True}).json()["items"]
    assert ids[0] not in {a["id"] for a in unread}
    who.current = principal(user="00000000-0000-0000-0000-00000000cccc")
    assert client.get("/alerts/unread-count").json() == {"unread": 3}
    assert client.post("/alerts/read-all").json() == {"marked": 3, "unread": 0}
    who.current = principal()
    assert client.get("/alerts/unread-count").json() == {"unread": 2}


def test_mark_read_validates_body(api):
    client, _, _ = api
    assert client.post("/alerts/read", json={"ids": []}).status_code == 422
    assert client.post("/alerts/read", json={"ids": ["not-a-uuid"]}).status_code == 422
    assert client.post("/alerts/read", json={"ids": [str(uuid.uuid4())] * 501}).status_code == 422


def test_filter_by_kind(api):
    client, _, fake = api
    seed(fake, n=1)
    assert client.get("/alerts", params={"kind": "spare_zero"}).json()["items"] == []
    assert len(client.get("/alerts", params={"kind": "lifecycle_change"}).json()["items"]) == 1
    assert client.get("/alerts", params={"kind": "nope"}).status_code == 422


def test_tenant_isolation(api):
    client, who, fake = api
    ids = seed(fake)
    who.current = principal(tenant=TENANT_B, user=USER_B)
    assert client.get("/alerts").json()["items"] == []
    assert client.post("/alerts/read", json={"ids": ids}).json() == {"marked": 0, "unread": 0}


def test_preferences_round_trip(api):
    client, who, _ = api
    assert client.get("/alerts/preferences").json()["digest_opt_out"] is False
    r = client.put("/alerts/preferences", json={"digest_opt_out": True})
    assert r.status_code == 200 and r.json()["digest_opt_out"] is True and r.json()["updated_at"]
    assert client.get("/alerts/preferences").json()["digest_opt_out"] is True
    assert client.put("/alerts/preferences", json={"digest_opt_out": "maybe"}).status_code == 422
    who.current = principal(user="00000000-0000-0000-0000-00000000cccc")
    assert client.get("/alerts/preferences").json()["digest_opt_out"] is False


def test_scan_submits_job(api, monkeypatch):
    client, who, _ = api
    import jobqueue.client as jq
    sent = []
    monkeypatch.setattr(jq, "KINDS", (*jq.KINDS, alert_routes.SCAN_JOB_KIND))
    jq.set_dispatcher(lambda kind, kw: sent.append((kind, kw)))
    try:
        r = client.post("/alerts/scan", json={"risk_threshold": 60}, headers={"Idempotency-Key": "k1"})
        assert r.status_code == 202, r.text
        assert r.json()["state"] == "queued"
        again = client.post("/alerts/scan", json={"risk_threshold": 60}, headers={"Idempotency-Key": "k1"})
        assert again.json()["job_id"] == r.json()["job_id"]
        assert client.post("/alerts/scan").status_code == 202
    finally:
        jq.set_dispatcher(None)
    assert sent[0][0] == "scan_alerts"
    assert sent[0][1]["risk_threshold"] == 60 and sent[0][1]["user_id"] == principal().user_id
    assert "risk_threshold" not in sent[1][1]
    assert client.post("/alerts/scan", json={"risk_threshold": 0}).status_code == 422


def test_routes_declare_scopes():
    """make_client overrides the principal, so check the declared scopes directly."""
    want = {("GET", "/alerts"): "plant:read", ("POST", "/alerts/read"): "plant:read",
            ("PUT", "/alerts/preferences"): "plant:read", ("POST", "/alerts/scan"): "plant:write"}
    for route in alert_routes.router.routes:
        for method in route.methods:
            if (method, route.path) in want:
                import inspect
                [dep] = [d.call for d in route.dependant.dependencies if d.name == "principal"]
                assert inspect.getclosurevars(dep).nonlocals["scope"] == want.pop((method, route.path))
    assert want == {}
