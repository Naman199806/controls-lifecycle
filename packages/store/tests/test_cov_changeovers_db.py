"""Coverage for store.changeovers over a real Postgres: settings, templates, runs and taps (idempotent), the signals and
stops detection reads, SMED projects, and tenant isolation. Synthetic data only."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from store import changeovers as C
from store import connections, lines, loss_tree, machines, plants, projects
from store.errors import StoreInvalidInput, StoreNotFound


@pytest.fixture(scope="module", autouse=True)
def _clock():
    """Read the clock when this module's tests start, never at import (brief 320)."""
    global NOW
    NOW = datetime.now(timezone.utc).replace(microsecond=0)


def tag() -> str:
    return uuid.uuid4().hex[:6]


def world(s):
    t = tag()
    p = plants.create(s, f"Changeover plant {t}")
    ln = lines.create(s, p.id, f"Changeover line {t}")
    return p, ln, machines.create(s, ln.id, f"Changeover machine {t}")


def values(conn_id=None, **over):
    base = {"connection_id": conn_id, "product_address": "Prod", "count_address": "Count", "ideal_rate_per_min": 60.0,
            "target_pct": 90.0, "sustain_minutes": 5.0, "ideal_by_product": {"A": 80}}
    base.update(over)
    return base


def test_line_ref_settings_and_templates(a, b):
    with a() as s:
        p, ln, m = world(s)
        ref = C.line_ref(s, ln.id)
        assert ref["name"] == ln.name and ref["tz"] == "UTC" and ref["shifts"] == [] and ref["plant_id"] == p.id
        s.conn.execute(text("insert into line_shift_calendar (tenant_id, line_id, tz, shifts) values (:t, :l, 'America/Chicago', cast(:s as jsonb))"),
                       {"t": s.tenant_id, "l": ln.id, "s": '[{"name": "Day", "start": "06:00", "end": "14:00"}]'})
        assert C.line_ref(s, ln.id)["tz"] == "America/Chicago" and C.line_ref(s, ln.id)["shifts"][0]["name"] == "Day"
        with pytest.raises(StoreNotFound):
            C.line_ref(s, uuid.uuid4())
        assert C.get_setting(s, ln.id) is None
        c = connections.create(s, ln.id, "mes_rest", "MES")
        C.save_setting(s, ln.id, s.user_id, values(c.id))
        got = C.get_setting(s, ln.id)
        assert got["connection_id"] == str(c.id) and got["ideal_by_product"] == {"A": 80} and got["target_pct"] == 90.0
        C.save_setting(s, ln.id, None, values(None, target_pct=80.0, ideal_by_product=None))      # replaces
        again = C.get_setting(s, ln.id)
        assert again["connection_id"] is None and again["target_pct"] == 80.0 and again["ideal_by_product"] == {}
        with pytest.raises(StoreInvalidInput) as e:
            C.save_setting(s, ln.id, None, values(uuid.uuid4()))                                    # not this line's connection
        assert e.value.details["field"] == "connection_id"
        with pytest.raises(StoreNotFound):
            C.save_setting(s, uuid.uuid4(), None, values())
        assert C.templates(s, ln.id) == []
        C.save_template(s, ln.id, "A", "B", 30.0, [{"id": "s1", "name": "Clean"}])
        C.save_template(s, ln.id, "A", "B", 25.0, [{"id": "s1", "name": "Clean"}, {"id": "s2", "name": "Fit"}])   # replaces
        C.save_template(s, ln.id, "", "", None, [])
        got = C.templates(s, ln.id)
        assert [(t["from_product"], t["to_product"], t["planned_minutes"], len(t["steps"])) for t in got] == [("", "", None, 0), ("A", "B", 25.0, 2)]
        with pytest.raises(StoreNotFound):
            C.save_template(s, uuid.uuid4(), "A", "B", 1.0, [])
        lid = ln.id
    with b() as s:
        assert C.get_setting(s, lid) is None and C.templates(s, lid) == []
        with pytest.raises(StoreNotFound):
            C.line_ref(s, lid)
        with pytest.raises(StoreNotFound):
            C.save_setting(s, lid, None, values())
        with pytest.raises(StoreNotFound):
            C.save_template(s, lid, "A", "B", 1.0, [])


def test_runs_start_from_their_template_and_taps_are_idempotent(a, b):
    with a() as s:
        p, ln, m = world(s)
        C.save_template(s, ln.id, "A", "B", 25.0, [{"id": "s1", "name": "Clean"}])
        C.save_template(s, ln.id, "", "", 40.0, [{"id": "g1", "name": "Generic"}])
        r1, r2, r3 = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
        assert C.start_run(s, ln.id, s.user_id, r1, from_product="A", to_product="B", started_at=NOW) is True
        assert C.start_run(s, ln.id, s.user_id, r1, from_product="A", to_product="B", started_at=NOW) is False    # a retry
        assert C.start_run(s, ln.id, s.user_id, r2, from_product="X", to_product="Y", started_at=NOW - timedelta(hours=1)) is True
        got = {r["id"]: r for r in C.runs(s, ln.id, NOW - timedelta(days=1))}
        assert got[str(r1)]["planned_minutes"] == 25.0 and got[str(r1)]["steps"][0]["name"] == "Clean"
        assert got[str(r2)]["planned_minutes"] == 40.0 and got[str(r2)]["steps"][0]["name"] == "Generic"   # the generic template
        assert list(got) == [str(r1), str(r2)]                                                            # newest first
        assert C.add_tap(s, r1, s.user_id, client_id="tap-0000001", step_id="s1", at=NOW, undo=False) is True
        assert C.add_tap(s, r1, s.user_id, client_id="tap-0000001", step_id="s1", at=NOW, undo=False) is False
        assert C.add_tap(s, r1, None, client_id="tap-0000002", step_id="s1", at=NOW + timedelta(seconds=5), undo=True) is True
        taps = C.runs(s, ln.id, NOW - timedelta(days=1))[0]["taps"]
        assert [(t["step_id"], t["undo"]) for t in taps] == [("s1", False), ("s1", True)]
        with pytest.raises(StoreNotFound):
            C.add_tap(s, r3, s.user_id, client_id="tap-0000003", step_id="s1", at=NOW, undo=False)
        assert C.runs(s, ln.id, NOW + timedelta(days=1)) == []
        with pytest.raises(StoreNotFound):
            C.start_run(s, uuid.uuid4(), s.user_id, r3, from_product="", to_product="", started_at=NOW)
        # update: only the allowed, non-null fields change; nothing to change is a no-op; an unknown run is 404
        C.update_run(s, r1, {"finished_at": NOW + timedelta(minutes=20), "crew": "Pat, Lee", "notes": "Fine", "planned_minutes": 30.0})
        C.update_run(s, r1, {"crew": None, "bogus": 1})
        C.update_run(s, r1, {})
        done = next(r for r in C.runs(s, ln.id, NOW - timedelta(days=1)) if r["id"] == str(r1))
        assert done["crew"] == "Pat, Lee" and done["notes"] == "Fine" and done["planned_minutes"] == 30.0 and done["finished_at"] is not None
        with pytest.raises(StoreNotFound):
            C.update_run(s, uuid.uuid4(), {"crew": "x"})
        lid, rid = ln.id, r1
    with b() as s:
        assert C.runs(s, lid, NOW - timedelta(days=1)) == []
        with pytest.raises(StoreNotFound):
            C.add_tap(s, rid, None, client_id="tap-0000009", step_id="s1", at=NOW, undo=False)
        with pytest.raises(StoreNotFound):
            C.update_run(s, rid, {"crew": "hijack"})


def test_signals_connection_options_and_smed_projects(a, b):
    with a() as s:
        p, ln, m = world(s)
        c = connections.create(s, ln.id, "mes_rest", "MES")
        s.conn.execute(text("update connection set browse = cast(:b as jsonb) where id = :i"),
                       {"b": '[{"address": "Line.Product"}, {"address": "Line.Count"}, {"name": "no address"}]', "i": c.id})
        s.conn.execute(text("insert into signal_map (id, tenant_id, connection_id, address, machine_id, role) values (:i, :t, :c, 'Line.Speed', :m, 'speed')"),
                       {"i": uuid.uuid4(), "t": s.tenant_id, "c": c.id, "m": m.id})
        opts = C.connection_options(s, ln.id)
        assert opts[0]["id"] == str(c.id) and opts[0]["addresses"] == ["Line.Count", "Line.Product", "Line.Speed"]
        s.conn.execute(text("insert into connection (id, tenant_id, line_id, kind, endpoint_label, status) values (:i, :t, :l, 'mes_rest', 'No browse', 'on')"),
                       {"i": uuid.uuid4(), "t": s.tenant_id, "l": ln.id})
        assert len(C.connection_options(s, ln.id)) == 2
        for i, (num, txt) in enumerate(((1.0, None), (None, "Product B"), (3.0, None))):
            s.conn.execute(text("insert into connection_signal (id, tenant_id, connection_id, address, ts, value_num, value_text) "
                                "values (:i, :t, :c, 'Line.Product', :ts, :n, :x)"),
                           {"i": uuid.uuid4(), "t": s.tenant_id, "c": c.id, "ts": NOW - timedelta(minutes=30 - i), "n": num, "x": txt})
        sig = C.signals(s, c.id, "Line.Product", NOW - timedelta(hours=1), NOW)
        assert [v for _, v in sig] == [1.0, "Product B", 3.0] and sig == sorted(sig, key=lambda x: x[0])      # oldest first
        assert C.signals(s, c.id, "Other", NOW - timedelta(hours=1), NOW) == []
        pr = projects.create(s, ln.id, title="SMED", kind="improvement", owner_name="Ada", owner_id=s.user_id)
        assert C.smed_projects(s, ln.id) == []
        C.link_project(s, ln.id, pr.id, "A", "B")
        C.link_project(s, ln.id, pr.id, "A", "C")                                                            # re-link replaces the pair
        got = C.smed_projects(s, ln.id)
        assert [(x["title"], x["from_product"], x["to_product"]) for x in got] == [("SMED", "A", "C")]
        with pytest.raises(StoreNotFound):
            C.link_project(s, ln.id, uuid.uuid4(), "A", "B")
        other = lines.create(s, p.id, f"Other line {tag()}")
        with pytest.raises(StoreNotFound):
            C.link_project(s, other.id, pr.id, "A", "B")                                                     # not on that line
        cid, lid = c.id, ln.id
    with b() as s:
        assert C.connection_options(s, lid) == [] and C.smed_projects(s, lid) == []
        assert C.signals(s, cid, "Line.Product", NOW - timedelta(hours=1), NOW) == []


def stop(s, ln, m, start, minutes, *, text_=None, code=None):
    sid = uuid.uuid4()
    s.conn.execute(text("insert into downtime_event (id, tenant_id, line_id, machine_id, natural_key, started_at, ended_at, reason_text, reason_code) "
                        "values (:i, :t, :l, :m, :k, :a, :b, :rt, :rc)"),
                   {"i": sid, "t": s.tenant_id, "l": ln.id, "m": m.id, "k": uuid.uuid4().hex, "a": start,
                    "b": start + timedelta(minutes=minutes), "rt": text_, "rc": code})
    return sid


def test_changeover_stops_without_a_tree_use_the_word_with_a_tree_use_the_loss_tree(a, b):
    with a() as s:
        p, ln, m = world(s)
        start, end = NOW - timedelta(hours=10), NOW
        words = stop(s, ln, m, NOW - timedelta(hours=5), 20, text_="Change-over to product B")
        stop(s, ln, m, NOW - timedelta(hours=4), 10, text_="Jam at infeed")
        given = stop(s, ln, m, NOW - timedelta(hours=3), 15, text_="Something else")
        s.conn.execute(text("insert into stop_reason (id, tenant_id, stop_id, segment, reason_id, reason_label) values (:i, :t, :s, 0, 'changeover', 'Changeover')"),
                       {"i": uuid.uuid4(), "t": s.tenant_id, "s": given})
        got = C.changeover_stops(s, ln.id, p.id, start, end)
        assert [x["id"] for x in got] == [str(words), str(given)] and got[0]["end"] is not None            # oldest first
        stop(s, ln, m, NOW - timedelta(days=3), 10, text_="Changeover long ago")
        assert len(C.changeover_stops(s, ln.id, p.id, start, end)) == 2                                    # outside the window
        # with a tree, the words no longer count: only what the tree classes as setup and changeover, or a given reason
        by = (s.user_id, "Ada")
        tree = loss_tree.start_sample(s, p.id, by)
        fmt = next(n for n in tree["nodes"] if n["name"] == "Format change")
        stop(s, ln, m, NOW - timedelta(hours=2), 12, code="FC1")
        loss_tree.save_map(s, p.id, [{"code": "FC1", "reason_id": fmt["id"], "machine_id": m.id}], by)
        tree_hits = C.changeover_stops(s, ln.id, p.id, start, end)
        assert str(words) not in [x["id"] for x in tree_hits] and len(tree_hits) == 2                       # the mapped fault and the given reason
        lid, pid = ln.id, p.id
    with b() as s:
        with pytest.raises(StoreNotFound):
            C.changeover_stops(s, lid, pid, start, end)


def test_what_was_found_is_stored_read_and_never_replaced_behind_the_removal_line(a, b):
    hour = NOW.replace(minute=0, second=0)
    early, late = hour - timedelta(hours=50), hour - timedelta(hours=5)

    def row(start, **over):
        base = {"started_at": start, "ended_at": start + timedelta(minutes=30), "settled_at": start + timedelta(minutes=30),
                "from_product": "A", "to_product": "B", "status": "done", "trigger_kind": "tag", "stop_ids": [],
                "rule": "sample rule", "came_from": [{"signal": "count", "at": start.isoformat(), "value": "1"}]}
        return {**base, **over}

    with a() as s:
        _p, ln, _m = world(s)
        c = connections.create(s, ln.id, "opcua", "Sample PLC")
        C.save_setting(s, ln.id, s.user_id, values(c.id))
        assert (s.tenant_id, ln.id) in C.found_targets(s) and C.lines_of(s, c.id) == [ln.id]
        assert C.found_state(s, ln.id) == (None, [])
        assert C.lock_state(s, s.tenant_id, ln.id) == (None, [])
        connections.save_signals(s, c.id, [connections.SignalIn("Prod", early, "A"), connections.SignalIn("Count", late, 4)],
                                 received_at=NOW)
        assert C.oldest_value(s, c.id, ["Prod", "Count"]) == early and C.oldest_value(s, c.id, ["Other"]) is None
        assert C.signals(s, c.id, "Prod", early, NOW, every=True) == [(early, "A")]
        assert C.value_before(s, c.id, "Count", NOW) == (late, 4) and C.value_before(s, c.id, "Count", early) is None
        assert C.clock(s, c.id) == (None, None)

        C.replace_found(s, s.tenant_id, ln.id, c.id, early, hour, [row(early), row(late)], [["s1", "x", None]])
        assert C.found_state(s, ln.id) == (hour, [["s1", "x", None]])
        assert [r["started_at"] for r in C.stored(s, ln.id, early, hour)] == [early, late]
        assert C.stored(s, ln.id, early, None) == []               # not worked out yet and all held: read from values
        C.redo(s, ln.id, hour - timedelta(hours=10))
        assert C.found_state(s, ln.id)[0] == hour - timedelta(hours=10)
        C.redo(s, ln.id, hour - timedelta(hours=1))                # never forward
        C.redo(s, ln.id, hour + timedelta(days=3650))              # nothing of an unfinished hour is stored
        assert C.found_state(s, ln.id)[0] == hour - timedelta(hours=10)
        C.keep_upto(s, ln.id, hour)

        # the values behind the early one are removed: it stays, whatever is worked out again
        s.conn.execute(text("update connection set raw_removed_before = :t where id = :c"),
                       {"t": hour - timedelta(hours=24), "c": c.id})
        C.replace_found(s, s.tenant_id, ln.id, c.id, early, hour,
                        [row(early + timedelta(minutes=5), to_product="C"), row(late, to_product="D")], [])
        got = C.stored(s, ln.id, early, hour)
        assert [(r["started_at"], r["to_product"], r["held"]) for r in got] == [(early, "B", False), (late, "D", True)]
        C.redo(s, ln.id, None)
        assert C.found_state(s, ln.id) == (None, [])
        assert [r["started_at"] for r in C.stored(s, ln.id, early, None)] == [early]
    with b() as s:
        assert C.stored(s, ln.id, early, hour) == [] and C.lines_of(s, c.id) == []
