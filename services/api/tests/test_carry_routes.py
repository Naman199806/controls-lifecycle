"""api.routes.carry (brief 359) without a database: the store is faked, the rules and the mapping are real. The flow on
a real Postgres is tests/e2e/test_zz_nothing_forgotten.py. Sample data only."""
from __future__ import annotations

from contextlib import nullcontext
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace as N
from uuid import uuid4

import pytest
from store import carry, handover, repairs, shifts
from v3_harness import make_client, principal

from api.routes import carry as routes

UTC = timezone.utc
NOW = datetime(2026, 12, 23, 22, 30, tzinfo=UTC)
LINE, HID = uuid4(), uuid4()
SCOPES = frozenset({"plant:read", "plant:write"})


def item(ref="incident:1", **kw):
    d = dict(ref=ref, kind=ref.split(":")[0], text="Infeed jam", machine_id=None, machine_name="Filler", href="/incidents/1",
             opened_at=NOW - timedelta(hours=30), due_on=None, safety=False, stops_line=True)
    d.update(kw)
    return carry.OpenItem(**d)


def repair(answer="temporary", days=1, closed=False, sid=None):
    return repairs.Repair(id=uuid4(), line_id=LINE, machine_id=None, source_kind="ticket", source_id=sid or uuid4(),
                          answer=answer, what="Cable tie", machine_name="Filler", answered_name="Ana",
                          answered_at=NOW - timedelta(days=days), closed_how="accepted" if closed else None,
                          closed_reason="ok" if closed else None, closed_name="Ana" if closed else None,
                          closed_at=NOW if closed else None)


@pytest.fixture
def world(monkeypatch):
    w = N(status="draft", safety={}, kept=None, items=[item()], temporary=[], fixes=[], said={}, saved=[], frozen=None,
          calendar=None, alarms=[], answered=None)

    def window(s, i):
        return N(line_id=LINE, start_at=NOW - timedelta(hours=8), end_at=NOW, status=w.status, safety=w.safety)

    def keep(**kw):
        w.kept = carry.Carry(LINE, kw.get("safety_none"), kw.get("safety_note"), kw.get("safety_name"),
                             kw.get("picks", w.kept.picks if w.kept else []), kw.get("snapshot"), kw.get("frozen_at"))

    fakes = {
        shifts: {"get_report": window, "get_calendar": lambda s, line: w.calendar},
        handover: {"get": window, "collect": lambda s, line, a, b: N(safety_alarms=w.alarms)},
        carry: {"get": lambda s, kind, i: w.kept, "open_items": lambda s, line, now: w.items,
                "saved_fixes": lambda s, line, a, b: w.fixes,
                "set_safety": lambda s, kind, i, line, **kw: keep(safety_none=kw["none"], safety_note=kw["note"], safety_name=kw["name"]),
                "set_picks": lambda s, kind, i, line, picks: keep(picks=picks, safety_none=w.kept.safety_none if w.kept else None),
                "freeze": lambda s, kind, i, line, snap: setattr(w, "frozen", snap)},
        repairs: {"open_temporary": lambda s, **kw: w.temporary, "answers_for": lambda s, refs: w.said,
                  "find": lambda s, kind, i: w.answered, "answer": lambda s, kind, i, value, name: repair(value, sid=i),
                  "close": lambda s, i, how, reason, name: repair(closed=True)},
    }
    for module, things in fakes.items():
        for name, fn in things.items():
            monkeypatch.setattr(module, name, fn)
    monkeypatch.setattr(routes, "tenant_db", lambda p: nullcontext(N()))
    monkeypatch.setattr(routes, "_now", lambda: NOW)
    w.client, who = make_client(routes.router)
    who.current = principal(scopes=SCOPES)
    return w


def get(w, kind="handover"):
    r = w.client.get(f"/handover-carry/{kind}/{HID}")
    assert r.status_code == 200, r.text
    return r.json()


def test_the_view_counts_days_with_no_calendar_and_shifts_with_one(world):
    got = get(world)
    assert got["open"][0]["carried"]["text"] == "open for 1 day, since Tuesday" and not got["safety"]["answered"]
    assert got["suggestions"] == [{"ref": "incident:1", "why": "stops"}] and "Safety: not answered" in got["text"]
    world.calendar = N(line_id=LINE, tz="UTC", planned_output=None, thresholds={}, updated_at=NOW,
                       shifts=[{"name": "Late", "start": "14:00", "end": "22:00"}, {"name": "Night", "start": "22:00", "end": "06:00"},
                               {"name": "Early", "start": "06:00", "end": "14:00"}])
    assert get(world)["open"][0]["carried"] == {"count": 5, "unit": "shifts", "since": "2026-12-22", "since_shift": "Late",
                                                "text": "open for 5 shifts, since Tuesday, Late shift"}


def test_temporary_repairs_alarms_and_saved_repairs(world):
    sid = uuid4()
    held = repair(sid=sid)
    world.temporary = [held]
    world.items = [item(f"repair:{sid}", text="Cable tie", stops_line=False)]
    world.alarms = [N(source_id="a1", text="Filler: Guard door open", href="/lines/x/live", at=NOW - timedelta(hours=1))]
    world.fixes = [carry.SavedFix("ticket", str(sid), "Cable tie", "Filler", f"/tickets/{sid}", NOW),
                   carry.SavedFix("incident", str(uuid4()), "Reset", None, "/incidents/2", NOW)]
    world.said = {("ticket", str(sid)): held}
    got = get(world)
    assert got["temporary"][0]["repair_id"] == str(held.id) and got["open"] == []
    assert [i["kind"] for i in got["safety"]["items"]] == ["alarm"] and got["suggestions"][0]["why"] == "safety"
    assert [f["answer"] for f in got["repairs"]] == ["temporary", None]
    assert "Filler: Cable tie (temporary)" in got["text"] and "Reset (lasting or temporary: not said)" in got["text"]


def test_safety_and_picks_while_a_draft_and_nothing_after(world):
    url = f"/handover-carry/handover/{HID}"
    r = world.client.put(url, json={"safety": {"none": True}, "picks": [{"ref": "incident:1", "who": "Raj"}], "your_name": "Ana"})
    assert r.status_code == 200, r.text
    got = r.json()
    assert got["safety"]["none"] and got["picks"] == [{"ref": "incident:1", "who": "Raj", "text": "Filler: Infeed jam"}]
    assert "Safety: none reported" in got["text"] and "Filler: Infeed jam (Raj)" in got["text"]
    assert world.client.put(url, json={"picks": [{"ref": "incident:9", "who": "Raj"}]}).status_code == 422
    assert world.client.put(url, json={"picks": [{"ref": "incident:1", "who": "R"}] * 4}).status_code == 422
    assert world.client.put(f"/handover-carry/report/{HID}", json={"safety": {"none": True}}).status_code == 422
    world.status = "signed"
    assert world.client.put(url, json={"picks": []}).status_code == 409


def test_signing_freezes_the_view_and_an_older_signature_says_it_was_not_kept(world):
    routes.on_signed(N(), "handover", HID)
    assert world.frozen["signed"] and not world.frozen["can_edit"] and world.frozen["open"][0]["ref"] == "incident:1"
    world.status = "signed"
    assert get(world)["recorded"] is False
    world.kept = carry.Carry(LINE, True, None, "Ana", [], world.frozen, NOW)
    world.items = []
    assert get(world)["open"][0]["ref"] == "incident:1"


def test_the_shift_report_keeps_its_own_safety_count(world):
    world.safety = {}
    assert get(world, "report")["safety"]["answered"] is False
    world.safety = {"events": 0}
    assert get(world, "report")["safety"] == {"answered": True, "none": True, "note": None, "events": 0, "name": None, "items": []}
    world.safety = {"events": 2}
    assert "2 safety events reported" in get(world, "report")["text"]


def test_a_handover_from_live_data_needs_the_safety_answer_to_be_signed(world):
    from store.errors import StoreInvalidInput

    with pytest.raises(StoreInvalidInput):
        routes.require_safety(N(), HID)
    world.kept = carry.Carry(LINE, True, None, None, [], None, None)
    routes.require_safety(N(), HID)


def test_answer_close_list_and_weekly_review(world):
    sid = uuid4()
    assert world.client.get(f"/repairs/ticket/{sid}").json() == {"answer": None, "repair": None}
    world.answered = repair("lasting", sid=sid)
    assert world.client.get(f"/repairs/ticket/{sid}").json()["answer"] == "lasting"
    said = world.client.put(f"/repairs/incident/{sid}", json={"answer": "temporary", "your_name": "Ana"})
    assert said.json()["answer"] == "temporary"
    closed = world.client.post(f"/repairs/{uuid4()}/close", json={"how": "accepted", "reason": "ok", "your_name": "Ana"})
    assert closed.json()["closed_how"] == "accepted" and closed.json()["carried"] is None
    world.temporary = [repair(days=9), repair(days=2)]
    for path in (f"/lines/{LINE}/repairs", f"/machines/{uuid4()}/repairs"):
        assert [r["carried"]["count"] for r in world.client.get(path).json()["items"]] == [9, 2]
    world.items = [item(opened_at=NOW - timedelta(days=9)), item("ticket:2", opened_at=NOW - timedelta(days=1)),
                   item("repair:3", opened_at=NOW - timedelta(days=30), due_on=date(2026, 12, 1))]
    review = world.client.get(f"/lines/{LINE}/carried-over").json()
    assert len(review["temporary"]) == 1 and [i["ref"] for i in review["open"]] == ["incident:1"] and not review["calendar"]
