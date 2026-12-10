"""Suggestions routes (brief 154) on an in-memory store.suggestions stand-in: the inbox newest first with open counts,
accept returns the pre-filled page and changes nothing else, reject needs a reason, decisions only from open, tenant
isolation, scopes, unsafe hrefs, and the on-demand run. Synthetic data only."""
from __future__ import annotations

from types import SimpleNamespace
from uuid import uuid4

import pytest


@pytest.fixture
def env(monkeypatch):
    import store
    import store.suggestions  # noqa: F401  (import the real module before the fake replaces the attribute)

    from api.routes import suggestions as routes
    from suggestions_fake import FakeSuggestions
    from v3_harness import TENANT_A, TENANT_B, USER_A, install_fake_store, make_client, principal

    install_fake_store(monkeypatch)
    line_id = str(uuid4())
    fake = FakeSuggestions({line_id: "Bottling line 3"})
    monkeypatch.setattr(store, "suggestions", fake, raising=False)
    c, who = make_client(routes.router)
    who.current = principal(scopes=frozenset({"review:read", "review:write"}))
    sa = SimpleNamespace(tenant_id=TENANT_A, user_id=USER_A)
    return SimpleNamespace(c=c, who=who, fake=fake, line_id=line_id, sa=sa, principal=principal, TENANT_B=TENANT_B)


def test_inbox_lists_open_cards_newest_first_with_counts(env):
    from suggestions_fake import seed

    seed(env.fake, env.sa, env.line_id)
    r = env.c.get("/suggestions")
    assert r.status_code == 200, r.text
    b = r.json()
    assert [x["kind"] for x in b["items"]] == ["spare_at_risk", "repeat_stop"]
    assert b["counts"] == {"all": 2, "repeat_stop": 1, "pm_change": 0, "spare_at_risk": 1, "week_change": 0}
    first = b["items"][1]
    assert first["line_name"] == "Bottling line 3" and first["kind_label"] == "Repeat stops"
    assert first["citations"] == [{"ref": "downtime_event:1", "label": "Stop on Jan 5 08:00"}]
    assert first["action"] == {"label": "Open an incident", "href": "/incidents/new?code=E-101"}
    only = env.c.get("/suggestions", params={"kind": "repeat_stop", "line_id": env.line_id}).json()
    assert [x["kind"] for x in only["items"]] == ["repeat_stop"]
    assert env.c.get("/suggestions", params={"status": "maybe"}).status_code == 422


def test_accept_returns_the_page_and_reject_needs_a_reason(env):
    from suggestions_fake import seed

    seed(env.fake, env.sa, env.line_id)
    items = env.c.get("/suggestions").json()["items"]
    spare, repeat = items[0]["id"], items[1]["id"]
    r = env.c.post(f"/suggestions/{repeat}/accept")
    assert r.status_code == 200, r.text
    assert r.json()["href"] == "/incidents/new?code=E-101" and r.json()["item"]["status"] == "accepted"
    assert env.c.post(f"/suggestions/{repeat}/accept").status_code == 409        # only from open
    assert env.c.post(f"/suggestions/{spare}/reject", json={}).status_code == 422
    assert env.c.post(f"/suggestions/{spare}/reject", json={"reason": "no"}).status_code == 422
    no = env.c.post(f"/suggestions/{spare}/reject", json={"reason": "Two are already on order"})
    assert no.status_code == 200 and no.json()["reject_reason"] == "Two are already on order"
    assert env.c.get("/suggestions").json()["counts"]["all"] == 0
    assert [x["id"] for x in env.c.get("/suggestions", params={"status": "rejected"}).json()["items"]] == [spare]


def test_other_tenant_cannot_see_or_decide(env):
    from suggestions_fake import seed

    seed(env.fake, env.sa, env.line_id)
    sid = env.c.get("/suggestions").json()["items"][0]["id"]
    env.who.current = env.principal(tenant=env.TENANT_B, scopes=frozenset({"review:read", "review:write"}))
    assert env.c.get("/suggestions").json()["items"] == []
    assert env.c.get(f"/suggestions/{sid}").status_code == 404
    assert env.c.post(f"/suggestions/{sid}/accept").status_code == 404


def test_a_stored_href_that_leaves_the_app_is_never_returned(env):
    from suggestions_fake import SuggestionIn, seed

    bad = [SuggestionIn(kind="pm_change", dedupe_key=f"pm_change:{h}", title="T", why="W.", rule="r",
                        action={"label": "Go", "href": h}) for h in ("//evil.example/x", "https://evil.example", "/\\x")]
    seed(env.fake, env.sa, env.line_id, items=bad)
    hrefs = {x["action"]["href"] for x in env.c.get("/suggestions").json()["items"]}
    assert hrefs == {"/review?kind=suggestions"}


def test_run_now_queues_one_job_per_line_and_hour(env, monkeypatch):
    import jobqueue.client as jc

    from api.routes import suggestions as routes

    import store
    plant = store.plants.create(env.sa, "Plant")
    line = store.lines.create(env.sa, plant.id, "Bottling line 3")
    sent = []
    monkeypatch.setattr(jc, "KINDS", (*jc.KINDS, routes.JOB_KIND))
    jc.set_dispatcher(lambda kind, kw: sent.append((kind, kw)))
    try:
        r = env.c.post(f"/lines/{line.id}/suggestions/run")
        assert r.status_code == 202, r.text
        again = env.c.post(f"/lines/{line.id}/suggestions/run")
        assert again.json()["job_id"] == r.json()["job_id"] and len(sent) == 1
        kind, kw = sent[0]
        assert kind == "run_suggestions" and kw["line_id"] == str(line.id) and kw["requested_by"]
        assert env.c.post(f"/lines/{uuid4()}/suggestions/run").status_code == 404
    finally:
        jc.set_dispatcher(None)


def test_run_now_without_the_job_kind_is_a_clean_503(env, monkeypatch):
    import store
    from jobqueue import client as jq_client

    monkeypatch.setattr(jq_client, "KINDS", tuple(k for k in jq_client.KINDS if k != "run_suggestions"))

    plant = store.plants.create(env.sa, "Plant")
    line = store.lines.create(env.sa, plant.id, "Line")
    r = env.c.post(f"/lines/{line.id}/suggestions/run")
    assert r.status_code == 503 and "not set up" in r.text
