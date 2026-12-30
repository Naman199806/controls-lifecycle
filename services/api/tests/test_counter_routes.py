"""Brief 382: a counter's setting and what was found, without a database. The real flow is tests/e2e/test_zz_wraps.py.
Synthetic data only."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as N

import store

from api.routes import connections as cn
from cov267_api_helpers import client_for, install_session

CID, LID, MID = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
T0 = datetime(2026, 12, 1, 6, tzinfo=timezone.utc)


def _setup(monkeypatch, *, status="on"):
    install_session(monkeypatch)
    row = N(address="Good", machine_id=MID, machine_name="Filler", role="good_count", data_type="Int16",
            params={"ideal_cycle_seconds": 0.3}, counter_limit=None, counter_reset_by_hand=False)
    state = N(address="State", machine_id=MID, machine_name="Filler", role="run_state", params={})
    said: list = []
    rebuilt: list = []

    def set_counter(s, c, address, *, limit, reset_by_hand):
        said.append((address, limit, reset_by_hand))
        return N(**{**row.__dict__, "counter_limit": limit, "counter_reset_by_hand": reset_by_hand})

    drops = [(32_760.0, T0, 5.0, T0 + timedelta(minutes=1))]
    monkeypatch.setattr(store, "connections", N(
        COUNTER_ROLES=("good_count", "reject_count"),
        get=lambda s, c: N(id=CID, line_id=LID, status=status), get_map=lambda s, c: [row, state],
        set_counter=set_counter, counter_drops=lambda s, c, a: drops, first_signal_at=lambda s, c: T0,
        last_signal_at=lambda s, c: T0 + timedelta(hours=1)), raising=False)
    monkeypatch.setattr(cn, "_rebuild", lambda st, s, conn, a, b, **kw: rebuilt.append((a, b)))
    client, _ = client_for(cn.router)
    return client, said, rebuilt


def test_each_counter_says_the_limit_found_and_how_often(monkeypatch):
    client, _said, _ = _setup(monkeypatch)
    (got,) = client.get(f"/connections/{CID}/counters").json()["items"]
    assert (got["address"], got["found_limit"], got["seen"], got["data_type"]) == ("Good", 32_767, 1, "Int16")


def test_a_setting_is_kept_and_the_numbers_worked_out_again(monkeypatch):
    client, said, rebuilt = _setup(monkeypatch)
    got = client.put(f"/connections/{CID}/counters", json={"address": "Good", "reset_by_hand": True}).json()
    assert said == [("Good", None, True)] and got["reset_by_hand"] and got["seen"] == 0
    assert rebuilt == [(T0, T0 + timedelta(hours=1))]


def test_nothing_is_built_for_a_connection_that_is_off(monkeypatch):
    client, said, rebuilt = _setup(monkeypatch, status="off")
    assert client.put(f"/connections/{CID}/counters", json={"address": "Good", "limit": 49_999}).status_code == 200
    assert said == [("Good", 49_999, False)] and rebuilt == []
    assert client.put(f"/connections/{CID}/counters", json={"address": "Good", "limit": 0}).status_code == 422
