"""Stop reasons routes (brief 211). In-memory source: no database, no network, no LLM.
The SQL itself is exercised on Postgres by tests/e2e/test_stop_reasons.py."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

import pytest

from api import stop_reasons_rules as r
from downtime_fake import line_stops
from api.routes import stop_reasons as routes
from v3_harness import make_client, principal

NOW = datetime(2027, 1, 12, 12, 0, tzinfo=timezone.utc)
PLANT, LINE, M1, M2 = uuid4(), uuid4(), uuid4(), uuid4()
READER = principal(scopes=frozenset({"plant:read"}))
WRITER = principal(scopes=frozenset({"plant:read", "plant:write"}))
PHOTO = "floor-photo-" + "a" * 32 + ".jpg"


class FakeTree:
    def __init__(self, fmap=None):
        self.fmap = fmap or {}

    def reasons(self, s, t, p):
        return [r.Reason("jam", "Jam at infeed", "Breakdown › Filler › Jam at infeed", "breakdowns"),
                r.Reason("lbl", "Label roll empty", "Minor stop › Labeller › Label roll empty", "minor_stops")]

    def fault_map(self, s, t, m):
        return self.fmap

    def is_sample(self):
        return False


class FakeSource:
    def __init__(self):
        self.rows: dict[UUID, routes.StopRow] = {}
        self.saved: list[dict] = []
        self.splits: list[tuple[UUID, datetime]] = []
        self.usage_ids: list[str] = []
        self.cal = None

    def add(self, start_min, dur, machine=M1, fault=None, planned=False, name="Filler") -> UUID:
        i = uuid4()
        s = NOW - timedelta(minutes=start_min)
        self.rows[i] = routes.StopRow(r.StopRec(str(i), str(machine), s, None if dur is None else s + timedelta(minutes=dur), fault, planned),
                                       name, str(LINE))
        return i

    def machine(self, s, t, m):
        return routes.MachineInfo(m, "Filler", LINE, PLANT) if m in (M1, M2) else None

    def line(self, s, t, line_id):
        return (PLANT, "Line 1") if line_id == LINE else None

    def stops(self, s, t, *, machine_id, line_id, start, end=None, ids=None):
        rows = [x for x in self.rows.values() if (ids is None or UUID(x.stop.id) in ids)]
        if ids is None:
            rows = [x for x in rows if x.stop.ended_at is None or x.stop.ended_at >= start]
            if end is not None:
                rows = [x for x in rows if x.stop.started_at < end]
        if machine_id:
            rows = [x for x in rows if x.stop.machine_id == str(machine_id)]
        return rows

    def usage(self, s, t, p, since):
        return self.usage_ids

    def history(self, s, t, stop_id):
        return [h for h in reversed(self.saved) if h["stop_id"] == stop_id] and [
            dict(id=uuid4(), segment=h["segment"], reason_id=h["reason_id"], reason_label=h["reason_label"], source=h["source"],
                 fault_code=h["fault_code"], note=h["note"], photo_ref=h["photo_ref"], merge_group=h.get("merge_group"),
                 assigned_by=None, created_at=NOW) for h in reversed(self.saved) if h["stop_id"] == stop_id]

    def add_reasons(self, s, t, u, rows):
        out = []
        for x in rows:
            dup = any(y["client_id"] == x["client_id"] for y in self.saved)
            out.append(not dup)
            if not dup:
                self.saved.append(x)
                row = self.rows[x["stop_id"]]
                row.reasons = [g for g in row.reasons if g.segment != x["segment"]] + [
                    r.Given(str(x["stop_id"]), x["segment"], x["reason_id"], x["reason_label"], x["fault_code"], NOW)]
        return out

    def add_split(self, s, t, u, stop_id, at):
        self.splits.append((stop_id, at))
        self.rows[stop_id].split_at = at

    def merge_exists(self, s, t, client_id):
        for y in self.saved:
            if y["client_id"] == f"{client_id}#0":
                return str(y["merge_group"])
        return None

    def records(self, s, line_id, start, end):
        return line_stops()          # no stop log read here: the faked rows stand

    def calendar(self, s, t, line_id):
        return self.cal


@pytest.fixture
def env(monkeypatch):
    src = FakeSource()

    @contextmanager
    def session(*a, **k):
        yield object()

    monkeypatch.setattr(routes, "_source", lambda: src)
    monkeypatch.setattr(routes, "_loss_tree", lambda: FakeTree({"F21": "jam"}))
    monkeypatch.setattr(routes, "tenant_db", session)
    c, who = make_client(routes.router)
    monkeypatch.setattr(routes, "get_now", lambda: NOW)
    who.current = WRITER
    return c, who, src


def item(stop: UUID, reason="jam", cid=None, **kw):
    return {"client_id": cid or uuid4().hex, "stop_id": str(stop), "reason_id": reason, **kw}


# ---- queue ---------------------------------------------------------------------------------------------------------

def test_queue_lists_unreasoned_stops_newest_first_with_duration_and_a_suggestion(env):
    c, _, src = env
    old = src.add(300, 12)
    new = src.add(60, 15, fault="f21")
    src.add(30, 5, planned=True)
    src.add(20, 3, machine=M2)
    body = c.get(f"/machines/{M1}/stop-reasons/queue").json()
    assert [x["stop_id"] for x in body["stops"]] == [str(new), str(old)]
    top = body["stops"][0]
    assert top["minutes"] == 15 and top["ask_now"] is True and top["running"] is False
    assert top["suggestion"]["text"] == "Suggested: Jam at infeed (fault F21)" and top["suggestion"]["rule"] == "fault_map"
    assert body["stops"][1]["suggestion"] is None and body["threshold_minutes"] == 10


def test_queue_tiles_are_the_most_used_first_then_the_trees_order_and_search_has_everything(env):
    c, _, src = env
    src.usage_ids = ["lbl", "lbl", "jam", "gone"]
    body = c.get(f"/lines/{LINE}/stop-reasons/queue").json()
    assert [t["id"] for t in body["tiles"]] == ["lbl", "jam"] and len(body["reasons"]) == 2 and body["sample_tree"] is False


def test_a_running_stop_is_listed_but_does_not_ask_yet(env):
    c, _, src = env
    src.add(40, None)
    s = c.get(f"/machines/{M1}/stop-reasons/queue").json()["stops"][0]
    assert s["running"] is True and s["minutes"] is None and s["ask_now"] is False


def test_unknown_machine_and_line_are_404(env):
    c, _, _ = env
    assert c.get(f"/machines/{uuid4()}/stop-reasons/queue").status_code == 404
    assert c.get(f"/lines/{uuid4()}/stop-reasons/queue").status_code == 404


def test_a_second_stop_with_the_same_fault_is_suggested_the_reason_just_given(env):
    c, _, src = env
    first = src.add(120, 5, fault="F7")
    second = src.add(100, 5, fault="F7")
    assert c.post("/stop-reasons/sync", json={"items": [item(first, "lbl")]}).json()["results"][0]["status"] == "saved"
    q = c.get(f"/machines/{M1}/stop-reasons/queue").json()["stops"]
    assert [x["stop_id"] for x in q] == [str(second)] and q[0]["suggestion"]["rule"] == "same_as_last_stop"
    assert q[0]["suggestion"]["text"] == "Suggested: Label roll empty (fault F7)"


# ---- giving a reason -----------------------------------------------------------------------------------------------

def test_a_reason_is_saved_once_and_leaves_the_queue(env):
    c, _, src = env
    s = src.add(60, 15)
    it = item(s, note=" belt slipped ", photo_ref=PHOTO, confirmed_suggestion=True)
    assert c.post("/stop-reasons/sync", json={"items": [it]}).json()["results"] == [{"client_id": it["client_id"], "status": "saved", "code": None, "message": None}]
    assert c.post("/stop-reasons/sync", json={"items": [it]}).json()["results"][0]["status"] == "duplicate", "a retry stores once"
    assert len(src.saved) == 1 and src.saved[0]["note"] == "belt slipped" and src.saved[0]["source"] == "suggestion_confirmed"
    assert c.get(f"/machines/{M1}/stop-reasons/queue").json()["stops"] == []


def test_one_bad_item_does_not_sink_the_batch(env):
    c, _, src = env
    ok, planned = src.add(60, 15), src.add(50, 5, planned=True)
    items = [item(ok), item(planned), item(uuid4()), item(ok, "nope"), item(ok, segment=1), item(ok, photo_ref="../etc/passwd")]
    res = c.post("/stop-reasons/sync", json={"items": items}).json()["results"]
    assert [x["status"] for x in res] == ["saved", "rejected", "rejected", "rejected", "rejected", "rejected"]
    assert all(x["code"] == "STOP_REASON_REFUSED" and x["message"] for x in res[1:])
    assert "planned" in res[1]["message"] and "loss tree" in res[3]["message"]


def test_reading_scope_cannot_give_reasons(env):
    c, who, src = env
    who.current = READER
    assert c.post("/stop-reasons/sync", json={"items": [item(src.add(60, 15))]}).status_code == 403
    assert c.post(f"/stops/{src.add(60, 15)}/split", json={"split_at": NOW.isoformat()}).status_code == 403
    assert c.get(f"/machines/{M1}/stop-reasons/queue").status_code == 200


def test_changing_a_reason_keeps_the_history_and_the_newest_is_in_force(env):
    c, _, src = env
    s = src.add(60, 15, fault="F21")
    for reason in ("jam", "lbl"):
        c.post("/stop-reasons/sync", json={"items": [item(s, reason)]})
    h = c.get(f"/stops/{s}/reasons").json()
    assert [(x["reason_id"], x["in_force"]) for x in h["reasons"]] == [("lbl", True), ("jam", False)]
    assert h["fault_code"] == "F21" and "never changed" in h["original_note"]


# ---- split ---------------------------------------------------------------------------------------------------------

def test_split_makes_two_queue_entries_and_covers_each_part_on_its_own(env):
    c, _, src = env
    s = src.add(60, 30)                                     # NOW-60 .. NOW-30
    at = (NOW - timedelta(minutes=45)).isoformat()
    res = c.post(f"/stops/{s}/split", json={"split_at": at})
    assert res.status_code == 201 and [p["minutes"] for p in res.json()["parts"]] == [15, 15]
    q = c.get(f"/machines/{M1}/stop-reasons/queue").json()["stops"]
    assert sorted(x["segment"] for x in q) == [0, 1] and all(x["split"] and x["minutes"] == 15 for x in q)
    assert c.post("/stop-reasons/sync", json={"items": [item(s, segment=1)]}).json()["results"][0]["status"] == "saved"
    assert [x["segment"] for x in c.get(f"/machines/{M1}/stop-reasons/queue").json()["stops"]] == [0]
    assert src.rows[s].stop.ended_at == NOW - timedelta(minutes=30), "the original stop is untouched"


def test_split_outside_the_stop_or_of_a_running_stop_is_refused(env):
    c, _, src = env
    s, running = src.add(60, 30), src.add(20, None)
    assert c.post(f"/stops/{s}/split", json={"split_at": (NOW - timedelta(minutes=30)).isoformat()}).status_code == 422
    assert c.post(f"/stops/{running}/split", json={"split_at": (NOW - timedelta(minutes=10)).isoformat()}).status_code == 422
    assert c.post(f"/stops/{uuid4()}/split", json={"split_at": NOW.isoformat()}).status_code == 404
    assert src.splits == []


# ---- merge ---------------------------------------------------------------------------------------------------------

def test_merge_gives_one_reason_to_each_short_stop_and_a_retry_adds_nothing(env):
    c, _, src = env
    a, b = src.add(60, 3), src.add(50, 4)
    body = {"client_id": "merge-0001", "stop_ids": [str(a), str(b)], "reason_id": "lbl", "note": "same roll"}
    ok = c.post("/stop-reasons/merge", json=body).json()
    assert ok["duplicate"] is False and ok["stop_ids"] == [str(a), str(b)]
    assert {x["merge_group"] for x in src.saved} == {UUID(ok["merge_group"])} and len(src.saved) == 2
    again = c.post("/stop-reasons/merge", json=body).json()
    assert again["duplicate"] is True and again["merge_group"] == ok["merge_group"] and len(src.saved) == 2
    assert c.get(f"/machines/{M1}/stop-reasons/queue").json()["stops"] == []


@pytest.mark.parametrize("other", [dict(start_min=50, dur=40), dict(start_min=50, dur=3, machine=M2), dict(start_min=50, dur=None),
                                   dict(start_min=200, dur=3)])
def test_merge_refuses_what_the_rules_refuse(env, other):
    c, _, src = env
    a, b = src.add(60, 3), src.add(**other)
    res = c.post("/stop-reasons/merge", json={"client_id": "merge-0002", "stop_ids": [str(a), str(b)], "reason_id": "lbl"})
    assert res.status_code == 422 and src.saved == []


def test_merge_refuses_a_stop_that_already_has_a_reason_and_an_unknown_reason(env):
    c, _, src = env
    a, b = src.add(60, 3), src.add(50, 3)
    c.post("/stop-reasons/sync", json={"items": [item(b, "jam")]})
    both = [str(a), str(b)]
    assert c.post("/stop-reasons/merge", json={"client_id": "merge-0003", "stop_ids": both, "reason_id": "lbl"}).status_code == 422
    c2 = src.add(40, 3)
    assert c.post("/stop-reasons/merge", json={"client_id": "merge-0004", "stop_ids": [str(a), str(c2)], "reason_id": "zzz"}).status_code == 422
    assert c.post("/stop-reasons/merge", json={"client_id": "merge-0005", "stop_ids": [str(a), str(uuid4())], "reason_id": "lbl"}).status_code == 404


# ---- coverage ------------------------------------------------------------------------------------------------------

def test_coverage_by_whole_day_when_the_line_has_no_calendar(env):
    c, _, src = env
    a, _b = src.add(120, 30), src.add(60, 10)
    c.post("/stop-reasons/sync", json={"items": [item(a)]})
    body = c.get(f"/lines/{LINE}/stop-reasons/coverage?days=1").json()
    assert body["by_shift"] is False and body["downtime_minutes"] == 40 and body["with_reason_minutes"] == 30 and body["pct"] == 75.0


def test_coverage_per_shift_when_the_line_has_a_calendar(env):
    c, _, src = env
    src.cal = {"tz": "UTC", "shifts": [{"name": "Early", "start": "06:00", "end": "14:00"}]}
    a = src.add(120, 30)                                    # 09:50-10:20 UTC on the 12th, in the Early shift
    c.post("/stop-reasons/sync", json={"items": [item(a)]})
    body = c.get(f"/lines/{LINE}/stop-reasons/coverage?days=2").json()
    early = [x for x in body["shifts"] if x["downtime_minutes"]]
    assert body["by_shift"] is True and [x["pct"] for x in early] == [100.0] and early[0]["label"].endswith("Early")
    assert body["pct"] == 100.0 and any(x["pct"] is None for x in body["shifts"]), "a shift with no downtime has no number"


def test_coverage_with_no_downtime_is_none_not_100(env):
    c, _, _ = env
    assert c.get(f"/lines/{LINE}/stop-reasons/coverage").json()["pct"] is None
    assert c.get(f"/lines/{uuid4()}/stop-reasons/coverage").status_code == 404
    assert c.get(f"/lines/{LINE}/stop-reasons/coverage?days=90").status_code == 422
