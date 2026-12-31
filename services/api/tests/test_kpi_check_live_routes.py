"""Our number next to theirs (brief 369): the routes without a database, so both sides' assembly is covered in the
API suite. The real flow on Postgres is tests/e2e/test_kpi_check_live.py. Synthetic data only."""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace as N

import store

from api.routes import kpi_check as kc
from cov267_api_helpers import WRITE, client_for, install_session

LID, MID, M2 = uuid.uuid4(), str(uuid.uuid4()), str(uuid.uuid4())
T0 = datetime(2026, 12, 1, 6, tzinfo=timezone.utc)
NOW = datetime(2026, 12, 3, tzinfo=timezone.utc)


def at(minutes: float) -> datetime:
    return T0 + timedelta(minutes=minutes)


def _count(start, end, good, mid=MID, file=None, row=None, a=None, o=None):
    return N(machine_id=mid, machine_name="Filler" if mid == MID else "Capper", started_at=start, ended_at=end,
             good=good, scrap=0, ideal_cycle_seconds=30.0, source_file=file, source_row=row, plant_availability=a,
             plant_oee=o)


def _stop(a, b, file=None):
    return N(machine_id=MID, started_at=at(a), ended_at=at(b), planned=False, reason="Jam", source_file=file)


def _setup(monkeypatch, *, live=(), export=(), live_stops=(), log=(), method=None, typed=(), limits=(),
           calendar=True, pilot=True, recount=None):
    install_session(monkeypatch)
    saved: list = []
    cal = N(tz="UTC", shifts=[{"name": "A", "start": "06:00", "end": "14:00"}]) if calendar else None
    monkeypatch.setattr(store, "lines", N(get=lambda s, i: N(name="Line 4")), raising=False)
    monkeypatch.setattr(store, "shifts", N(get_calendar=lambda s, i: cal), raising=False)
    monkeypatch.setattr(store, "connections", N(list_connections=lambda s, **kw: N(items=[N(endpoint_label="PLC")])),
                        raising=False)
    terms = {"limits": list(limits), "method": [method] if method else []}
    monkeypatch.setattr(store, "kpi_check", N(
        live_counts=lambda s, l, a, b: list(live), export_counts=lambda s, l, a, b: list(export),
        live_stops=lambda s, l, a, b: list(live_stops), export_stops=lambda s, l, a, b: list(log),
        typed_between=lambda s, l, a, b: list(typed), notes_between=lambda s, l, a, b: [
            N(shift_start=T0, metric="good", stance="right", reason="ok", noted_by="Priya Shah", created_at=NOW)],
        terms=lambda s, l, k: terms[k], add_typed=lambda *a: saved.append(a[1:]),
        add_terms=lambda *a: saved.append(a[1:]), add_note=lambda s, l, **kw: saved.append(kw)), raising=False)
    monkeypatch.setattr(kc, "_pilot_of", lambda s, i: N(id=uuid.uuid4(), start_date=date(2026, 11, 1)) if pilot else None)
    monkeypatch.setattr(kc, "_unread", lambda *a: [])
    monkeypatch.setattr(store, "kpis", N(unread_rows=lambda *a: []), raising=False)
    monkeypatch.setattr(kc, "_recount", lambda s, l, m, a, b: recount(a) if recount else None)
    c, _ = client_for(kc.router, scopes=WRITE)
    c.app.dependency_overrides[kc.get_now] = lambda: NOW
    return c, saved


def _get(c):
    r = c.get(f"/lines/{LID}/kpi-check/shifts", params={"from": "2026-12-01", "to": "2026-12-02"})
    assert r.status_code == 200, r.text
    return r.json()


def _metric(body, name):
    return next(m for m in body["shifts"][0]["metrics"] if m["metric"] == name)


def test_export_beside_live_with_another_shift_start_and_limits(monkeypatch):
    limits = [N(body={"good": 5}, agreed_by="Sam Ortiz", created_at=NOW),
              N(body={"good": 1}, agreed_by="Sam Ortiz", created_at=T0)]
    c, _ = _setup(monkeypatch, live=[_count(at(0), at(480), 800)], live_stops=[_stop(5, 25)],
                  export=[_count(at(30), at(510), 760, mid=None, file="counts.csv", row=2, a=0.95, o=0.8),
                          _count(at(-600), at(840), 9999, mid=None, file="daily.csv", row=2)],
                  log=[_stop(200, 210, "stops.csv"), _stop(-900, -890, "stops.csv")], limits=limits,
                  recount=lambda a: (40, 0) if a == at(0) else (0, 0))   # 40 parts before their shift began
    body = _get(c)
    good = _metric(body, "good")
    assert good["ours"] == 800 and good["theirs"] == 760          # the daily row is in no shift
    assert good["parts"] == [{"cause": "shift_start", "amount": 40.0, "minutes": None}]
    assert body["shifts"][0]["status"] == "outside" and body["shifts"][0]["notes"][0]["name"] == "Priya Shah"
    assert body["limits"]["values"]["good"] == 5 and body["earlier_limits"][0]["values"]["good"] == 1
    assert body["limits_agreed_after_start"] and body["count_machine_id"] == MID
    assert _metric(body, "availability")["theirs"] == 95 and _metric(body, "downtime_minutes")["theirs"] == 10
    lines = " ".join(kc.report_lines(kc.LiveCheckOut(**body)))
    assert "1 shifts, 1 compared, 0 not compared" in lines and "The limits were changed." in lines


def test_typed_numbers_name_the_person_and_two_counters_ask_which_counts(monkeypatch):
    typed = [N(shift_start=T0, typed={"good": 700, "oee": 70, "their_start": at(0).isoformat(),
                                      "their_end": at(480).isoformat()}, typed_by="Priya Shah", created_at=NOW)]
    live = [_count(at(0), at(480), 800), _count(at(0), at(480), 750, mid=M2)]
    c, _ = _setup(monkeypatch, live=live, typed=typed, pilot=False)
    body = _get(c)
    assert "count_machine" in body["missing"] and _metric(body, "good")["ours"] is None
    assert _metric(body, "good")["theirs_source"].startswith("typed by Priya Shah")
    method = N(body={"count_machine_id": M2, "short_stop_minutes": 5}, agreed_by="Sam Ortiz", created_at=NOW)
    c, _ = _setup(monkeypatch, live=live, typed=typed, method=method)
    body = _get(c)
    assert _metric(body, "good")["ours"] == 750 and _metric(body, "good")["difference"] == 50
    out = " ".join(kc.report_lines(kc.LiveCheckOut(**body)))
    assert "No limits were agreed" in out and "Good parts differences were: not explained 50 parts." in out


def test_no_calendar_and_nothing_read_say_what_is_missing(monkeypatch):
    c, _ = _setup(monkeypatch, calendar=False)
    body = _get(c)
    assert body["shifts"] == [] and body["missing"] == ["calendar"] and kc.report_lines(kc.LiveCheckOut(**body)) == ()
    c, _ = _setup(monkeypatch)
    body = _get(c)
    assert body["missing"] == ["live_data", "plant_numbers"] and body["shifts"][0]["status"] == "not_compared"
    assert c.get(f"/lines/{LID}/kpi-check/shifts", params={"from": "2026-01-01", "to": "2026-12-01"}).status_code == 422
    assert c.get(f"/lines/{LID}/kpi-check/shifts", params={"from": "2026-12-02", "to": "2026-12-01"}).status_code == 422


def test_writes_are_validated_and_appended(monkeypatch):
    c, saved = _setup(monkeypatch)
    base = f"/lines/{LID}/kpi-check"
    ok = {"shift_start": at(0).isoformat(), "name": "Priya Shah", "good": 10, "their_start": at(0).isoformat(),
          "their_end": at(480).isoformat()}
    assert c.post(f"{base}/theirs", json=ok).status_code == 204
    for bad in ({**ok, "good": None}, {**ok, "their_end": None}, {**ok, "name": ""}):
        assert c.post(f"{base}/theirs", json=bad).status_code == 422
    assert c.post(f"{base}/limits", json={"name": "Sam", "values": {}}).status_code == 422
    assert c.post(f"{base}/limits", json={"name": "Sam", "values": {"oee": 2}}).status_code == 204
    assert c.post(f"{base}/method", json={"name": "Sam", "values": {"short_stop_minutes": 5}}).status_code == 204
    note = {"shift_start": at(0).isoformat(), "metric": "good", "stance": "wrong", "reason": "r", "name": "Priya"}
    assert c.post(f"{base}/notes", json=note).status_code == 204
    assert len(saved) == 4
    c, _ = _setup(monkeypatch, pilot=False)
    assert c.post(f"{base}/limits", json={"name": "Sam", "values": {"oee": 2}}).status_code == 409
