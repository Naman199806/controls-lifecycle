"""Brief 376 without a database: what was removed is said, and a rebuild never reaches behind the removal line. The real
flow on Postgres is tests/e2e/test_zz_live_retention.py. Synthetic data only."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as N

from store import timeseries

from api.routes import connections, data_retention
from cov267_api_helpers import WRITE, client_for, install_session

CID, LID, MID = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
LINE = datetime(2026, 11, 1, 8, tzinfo=timezone.utc)


def test_removed_values_are_listed_with_the_setting(monkeypatch):
    install_session(monkeypatch)
    asked = []

    def removed_values(s, line_id=None):
        asked.append(line_id)
        return [N(connection_id=CID, line_id=LID, label="Sample PLC", before=LINE, on=LINE + timedelta(days=30))]

    monkeypatch.setattr(data_retention, "_connections", lambda: N(removed_values=removed_values))
    monkeypatch.setattr(timeseries, "get_retention", lambda s: N(raw_days=30))
    client, _ = client_for(data_retention.router, scopes=WRITE)
    body = client.get(f"/settings/data-retention/removed?line_id={LID}").json()
    assert body["raw_days"] == 30 and asked == [LID]
    assert body["items"][0]["label"] == "Sample PLC" and body["items"][0]["removed_before"].startswith("2026-11-01T08")


def test_a_rebuild_wholly_behind_the_line_does_nothing_and_says_so(monkeypatch):
    monkeypatch.setattr(connections, "_corrected", lambda st, s, cid: st)
    conn = N(id=CID, health={}, raw_removed_before=LINE)
    out, new = connections._rebuild(N(), None, conn, LINE - timedelta(days=2), LINE - timedelta(days=1))
    assert (out.kept_from, out.stops, out.periods, new) == (LINE, 0, 0, [])
    out, _ = connections._rebuild(N(), None, conn, LINE - timedelta(days=2), LINE + timedelta(days=1), until=LINE)
    assert out.kept_from == LINE


def test_a_stop_carried_past_the_line_is_the_one_with_the_same_state():
    ws = LINE
    stop = lambda mid, state, start: N(machine_id=str(mid), state=state, start=start, is_stop=state != "running")  # noqa: E731
    other = uuid.uuid4()
    st = N(newest_stop_states=lambda s, cid, at: {MID: "stopped", other: "faulted"})
    built = [stop(MID, "stopped", ws), stop(other, "stopped", ws), stop(MID, "stopped", ws + timedelta(hours=1))]
    got = connections._carried_on(st, None, N(id=CID), {MID: (ws, ws), other: (ws, ws)}, built, ws, [])
    assert got == {MID: built[0]}
    assert connections._carried_on(st, None, N(id=CID), {}, built, ws, []) == {}
