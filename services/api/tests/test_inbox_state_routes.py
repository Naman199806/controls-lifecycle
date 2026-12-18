"""Brief 258: Done and Snooze on inbox items. Routes on an in-memory store; the SQL and RLS run in
packages/store/tests/test_inbox_state_db.py."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
import store
from inbox_state_fake import FakeInboxState
from v3_harness import USER_A, USER_B, install_fake_store, make_client, principal

from api.routes import notifications as routes

UTC = timezone.utc
NOW = datetime(2026, 12, 18, 9, 0, tzinfo=UTC)
READ = frozenset({"plant:read"})


@pytest.fixture
def env(monkeypatch):
    install_fake_store(monkeypatch)
    repo = FakeInboxState(lambda: NOW)
    monkeypatch.setattr(store, "inbox_state", repo, raising=False)
    client, who = make_client(routes.router)
    who.current = principal(scopes=READ)
    return client, who, repo


def iso(dt):
    return dt.isoformat()


def put(client, *entries):
    return client.put("/me/inbox/state", json={"entries": list(entries)})


def test_done_is_kept_with_a_copy_of_the_item(env):
    client, _, _ = env
    r = put(client, {"item_id": "alert:1", "state": "done", "snapshot": {"text": "Line 3 jam", "type": "alert"}})
    assert r.status_code == 200, r.text
    got = client.get("/me/inbox/state").json()["entries"]
    assert [(e["item_id"], e["state"], e["until"]) for e in got] == [("alert:1", "done", None)]
    assert got[0]["snapshot"]["text"] == "Line 3 jam"


def test_snooze_needs_a_future_time_within_30_days(env):
    client, _, _ = env
    ok = put(client, {"item_id": "alert:1", "state": "snoozed", "until": iso(NOW + timedelta(hours=1))})
    assert ok.status_code == 200 and ok.json()["entries"][0]["state"] == "snoozed"
    for until in (None, iso(NOW - timedelta(minutes=1)), iso(NOW + timedelta(days=31))):
        body = {"item_id": "alert:2", "state": "snoozed"}
        if until:
            body["until"] = until
        r = put(client, body)
        assert r.status_code == 422 or r.status_code == 400, r.text


def test_open_puts_an_item_back(env):
    client, _, _ = env
    put(client, {"item_id": "alert:1", "state": "done"}, {"item_id": "alert:2", "state": "done"})
    r = put(client, {"item_id": "alert:1", "state": "open"})
    assert [e["item_id"] for e in r.json()["entries"]] == ["alert:2"]


def test_done_then_snooze_replaces_and_keeps_the_copy(env):
    client, _, _ = env
    put(client, {"item_id": "alert:1", "state": "done", "snapshot": {"text": "keep me"}})
    r = put(client, {"item_id": "alert:1", "state": "snoozed", "until": iso(NOW + timedelta(hours=4))})
    e = r.json()["entries"][0]
    assert e["state"] == "snoozed" and e["snapshot"] == {"text": "keep me"}


def test_state_is_per_person(env):
    client, who, _ = env
    put(client, {"item_id": "alert:1", "state": "done"})
    who.current = principal(user=USER_B, scopes=READ)
    assert client.get("/me/inbox/state").json()["entries"] == []
    assert USER_A != USER_B


def test_batch_is_bounded_and_a_bad_entry_is_refused(env):
    client, _, _ = env
    assert put(client).status_code == 422
    many = [{"item_id": f"alert:{i}", "state": "done"} for i in range(101)]
    assert put(client, *many).status_code == 422
    assert put(client, {"item_id": "x" * 201, "state": "done"}).status_code == 422
    assert put(client, {"item_id": "alert:1", "state": "gone"}).status_code == 422
    r = put(client, {"item_id": "alert:1", "state": "done", "snapshot": {"text": "x" * 3000}})
    assert r.status_code in (400, 422)


def test_snooze_that_has_ended_is_not_listed(env):
    client, _, repo = env
    put(client, {"item_id": "alert:1", "state": "snoozed", "until": iso(NOW + timedelta(hours=1))})
    repo.clock = lambda: NOW + timedelta(hours=2)
    assert client.get("/me/inbox/state").json()["entries"] == []
