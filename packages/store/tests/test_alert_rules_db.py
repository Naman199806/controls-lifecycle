"""Line-owner alert rules, push subscriptions and alert events (brief 129) on a real Postgres with RLS.
Skipped without a database. Synthetic data only."""
from __future__ import annotations

import re
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import text

from store import alerts, lines, machines, plants, service_session, tenant_session
from store import line_hub as hub
from store.alerts import AlertRuleIn, SendIn
from store.errors import StoreInvalidInput, StoreNotFound

NOW = datetime(2026, 12, 8, 14, 0, tzinfo=timezone.utc)
MIGRATION = Path(__file__).resolve().parents[3] / "db" / "migrations" / "0058_alerts.sql"
ENDPOINT = "https://push.example.test/send/abc123456789"


@pytest.fixture
def world(engine, tenants):
    """Tenant A: owner + backup stewards on one line with a critical machine."""
    t = tenants[0]
    backup = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": backup})
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'member')"),
                     {"t": t.tenant_id, "u": backup})
    own = lambda: tenant_session(engine, t.tenant_id, t.user_id)          # noqa: E731
    bk = lambda: tenant_session(engine, t.tenant_id, backup)              # noqa: E731
    tag = uuid.uuid4().hex[:6]
    with own() as s:
        p = plants.create(s, f"Phone plant {tag}")
        ln = lines.create(s, p.id, f"Filler line {tag}")
        m = machines.create(s, ln.id, "Filler", criticality=5)
        hub.set_stewards(s, ln.id, [hub.StewardIn(user_id=t.user_id, role="owner", display_name="Olga Owner"),
                                    hub.StewardIn(user_id=backup, role="backup", display_name="Ben Backup")])
    return dict(own=own, bk=bk, line=ln, machine=m, owner=t.user_id, backup=backup, tenant=t.tenant_id, engine=engine)


def send(w, who="owner", key="downtime:1", **kw):
    base = dict(recipient_id=w[who], line_id=w["line"].id, kind="line_down", event_key=key, title="Filler line was down 40 min",
                detail="Starwheel jam", deep_link="/lines/x", channel="push", rule="ALERT-THRESHOLD-1", source="s")
    base.update(kw)
    return SendIn(**base)


def test_kinds_match_the_migration():
    sql = MIGRATION.read_text(encoding="utf-8")
    inside = re.search(r"kind\s+text not null check \(kind in \(([^)]*)\)", sql).group(1)
    assert set(re.findall(r"'([a-z_]+)'", inside)) == set(alerts.RULE_KINDS)


def test_rules_save_list_and_update_are_mine_only(world):
    w = world
    with w["own"]() as s:
        saved = alerts.save_alert_rules(s, w["line"].id, [
            AlertRuleIn(kind="line_down", threshold=20, quiet_start="22:00", quiet_end="06:00", utc_offset_minutes=-300),
            AlertRuleIn(kind="review_waiting", threshold=6, enabled=False)])
        assert [(r.kind, r.threshold, r.enabled) for r in saved] == [("line_down", 20.0, True), ("review_waiting", 6.0, False)]
        again = alerts.save_alert_rules(s, w["line"].id, [AlertRuleIn(kind="line_down", threshold=45)])
        assert [(r.kind, r.threshold, r.quiet_start) for r in again] == [("line_down", 45.0, None), ("review_waiting", 6.0, None)]
    with w["bk"]() as s:
        assert alerts.list_alert_rules(s, w["line"].id) == []                  # the backup sees none of the owner's rules
        alerts.save_alert_rules(s, w["line"].id, [AlertRuleIn(kind="line_down", threshold=90)])
    with w["own"]() as s:
        assert {r.threshold for r in alerts.list_alert_rules(s, w["line"].id) if r.kind == "line_down"} == {45.0}


@pytest.mark.parametrize("bad", [
    dict(kind="coffee"), dict(kind="line_down", channel="sms"), dict(kind="line_down", threshold=-1),
    dict(kind="line_down", quiet_start="22:00"), dict(kind="line_down", quiet_start="25:00", quiet_end="06:00"),
    dict(kind="line_down", escalate_after_minutes=0), dict(kind="line_down", daily_cap=0),
    dict(kind="line_down", utc_offset_minutes=2000)])
def test_rule_validation(world, bad):
    with world["own"]() as s, pytest.raises(StoreInvalidInput):
        alerts.save_alert_rules(s, world["line"].id, [AlertRuleIn(**bad)])


def test_rules_other_tenant_line_and_duplicates(world, b):
    with b() as s:
        p = plants.create(s, "Other tenant plant")
        other = lines.create(s, p.id, "Other line")
    with world["own"]() as s:
        with pytest.raises(StoreNotFound):
            alerts.save_alert_rules(s, other.id, [AlertRuleIn(kind="line_down")])
        with pytest.raises(StoreInvalidInput):
            alerts.save_alert_rules(s, world["line"].id, [AlertRuleIn(kind="line_down"), AlertRuleIn(kind="line_down")])
        assert alerts.list_alert_rules(s, other.id) == []


def test_push_subscriptions(world, b):
    w = world
    with w["own"]() as s:
        alerts.add_push_subscription(s, endpoint=ENDPOINT, p256dh="k1", auth="a1", user_agent="Phone")
        alerts.add_push_subscription(s, endpoint=ENDPOINT, p256dh="k2", auth="a2")        # refresh, not a second row
        with pytest.raises(StoreInvalidInput):
            alerts.add_push_subscription(s, endpoint="http://insecure.test/x1234", p256dh="k", auth="a")
        with pytest.raises(StoreInvalidInput):
            alerts.add_push_subscription(s, endpoint=ENDPOINT + "x", p256dh="", auth="a")
    with service_session(w["engine"]) as sv:
        got = alerts.push_targets(sv, w["tenant"], w["owner"])
        assert [(g.endpoint, g.p256dh) for g in got] == [(ENDPOINT, "k2")]
        assert alerts.push_targets(sv, w["tenant"], w["backup"]) == []
    with w["bk"]() as s:                     # another person cannot take over or remove the endpoint
        alerts.add_push_subscription(s, endpoint=ENDPOINT, p256dh="evil", auth="evil")
        assert alerts.remove_push_subscription(s, ENDPOINT) is False
    with service_session(w["engine"]) as sv:
        assert alerts.push_targets(sv, w["tenant"], w["owner"])[0].p256dh == "k2"
        alerts.drop_push_endpoint(sv, ENDPOINT)
        assert alerts.push_targets(sv, w["tenant"], w["owner"]) == []


def test_push_limit_per_person(world):
    with world["own"]() as s:
        for i in range(alerts.MAX_PUSH_PER_USER):
            alerts.add_push_subscription(s, endpoint=f"https://push.example.test/{i:04d}abcdef", p256dh="k", auth="a")
        with pytest.raises(StoreInvalidInput):
            alerts.add_push_subscription(s, endpoint="https://push.example.test/onetoomany", p256dh="k", auth="a")


def test_events_are_once_private_and_acknowledged(world):
    w = world
    with service_session(w["engine"]) as sv:
        first = alerts.record_sends(sv, w["tenant"], [send(w), send(w, "backup", key="downtime:1#esc", escalated_from="downtime:1")], NOW)
        again = alerts.record_sends(sv, w["tenant"], [send(w)], NOW + timedelta(minutes=1))     # a retried job
        assert len(first) == 2 and again == []
        alerts.mark_push(sv, first[0].id, "sent")
    with w["own"]() as s:
        page = alerts.list_my_events(s)
        assert [e.event_key for e in page.items] == ["downtime:1"] and page.items[0].line_name
        assert alerts.unread_alert_count(s) == 1
        got = alerts.acknowledge_event(s, page.items[0].id)
        assert got.acknowledged_at is not None
        assert alerts.acknowledge_event(s, page.items[0].id).acknowledged_at == got.acknowledged_at   # idempotent
        assert alerts.unread_alert_count(s) == 0 and alerts.list_my_events(s, open_only=True).items == []
        with pytest.raises(StoreNotFound):                                  # the backup's alert is not mine to read
            alerts.get_my_event(s, first[1].id)
    with w["bk"]() as s:
        assert [e.escalated_from for e in alerts.list_my_events(s).items] == ["downtime:1"]
        with pytest.raises(StoreNotFound):
            alerts.acknowledge_event(s, first[0].id)


def test_events_paging(world):
    w = world
    with service_session(w["engine"]) as sv:
        alerts.record_sends(sv, w["tenant"], [send(w, key=f"k{i}") for i in range(5)], NOW)
    with w["own"]() as s:
        p1 = alerts.list_my_events(s, limit=2)
        p2 = alerts.list_my_events(s, limit=2, cursor=p1.next_cursor)
        keys, page = [], alerts.list_my_events(s, limit=2)
        while True:
            keys += [e.event_key for e in page.items]
            assert len(page.items) <= 2
            if page.next_cursor is None:
                break
            page = alerts.list_my_events(s, limit=2, cursor=page.next_cursor)
        assert p1.next_cursor and p2.items and len(set(keys)) == len(keys)
        assert {f"k{i}" for i in range(5)} <= set(keys)


def test_evaluation_inputs_reads_the_plants_facts(world):
    w = world
    eng, t, ln, m = w["engine"], w["tenant"], w["line"], w["machine"]
    with eng.begin() as c:
        c.execute(text("insert into downtime_event (tenant_id, line_id, machine_id, natural_key, started_at, ended_at, "
                       "reason_text, planned) values (:t, :l, :m, 'k1', :a, :b, 'Starwheel jam', false), "
                       "(:t, :l, :m, 'k2', :a, :b, 'Changeover', true), "
                       "(:t, :l, :m, 'k3', :a, :c, 'Short stop', false)"),
                  dict(t=t, l=ln.id, m=m.id, a=NOW - timedelta(minutes=60), b=NOW - timedelta(minutes=20),
                       c=NOW - timedelta(minutes=57)))
        c.execute(text("insert into shift_report (id, tenant_id, line_id, shift_name, shift_day, start_at, end_at, sections) "
                       "values (:i, :t, :l, 'A', :d, :a, :b, cast(:s as jsonb))"),
                  dict(i=uuid.uuid4(), t=t, l=ln.id, d=NOW.date(), a=NOW - timedelta(hours=8), b=NOW - timedelta(hours=1),
                       s='{"numbers": {"oee": 0.58}}'))
        cr = uuid.uuid4()
        c.execute(text("insert into change_request (id, tenant_id, line_id, author_name, title, reason, status, created_at, updated_at) "
                       "values (:i, :t, :l, 'Eng', 'Jam guide', 'why', 'open', :a, :a)"),
                  dict(i=cr, t=t, l=ln.id, a=NOW - timedelta(hours=9)))
        part = c.execute(text("insert into manufacturer (name) values (:n) returning id"), {"n": "Acme " + uuid.uuid4().hex[:5]}).scalar_one()
        cp = c.execute(text("insert into catalog_part (manufacturer_id, catalog_number) values (:m, 'X-1') returning id"), {"m": part}).scalar_one()
        panel = c.execute(text("insert into panel (tenant_id, machine_id, name) values (:t, :m, 'P') returning id"), dict(t=t, m=m.id)).scalar_one()
        c.execute(text("insert into device (tenant_id, panel_id, catalog_part_id, raw_catalog_number, source) "
                       "values (:t, :p, :c, 'X-1', 'manual')"), dict(t=t, p=panel, c=cp))
        c.execute(text("insert into storeroom_item (tenant_id, catalog_part_id, raw_part_number, quantity, min_qty) "
                       "values (:t, :c, 'X-1', 0, 2)"), dict(t=t, c=cp))
    with service_session(eng) as sv:
        assert t in alerts.alert_tenants(sv)
        inp = alerts.evaluation_inputs(sv, t, NOW)
    by = {f.kind: f for f in inp.facts}
    assert sorted(by) == ["critical_spare_below_min", "line_down", "oee_below_target", "review_waiting"]
    down = [f for f in inp.facts if f.kind == "line_down"]
    assert len(down) == 2 and round(max(f.value for f in down)) == 40 and all(f.key.startswith("downtime:") for f in down)
    assert by["oee_below_target"].value == 58.0
    assert round(by["review_waiting"].value) == 9 and by["review_waiting"].deep_link.endswith(f"/hub/changes/{cr}")
    assert by["critical_spare_below_min"].value == 0 and by["critical_spare_below_min"].limit == 2
    assert {x.role for x in inp.stewards} == {"owner", "backup"}


def test_evaluation_inputs_plc_change_and_existing_events(world):
    w = world
    eng, t, m = w["engine"], w["tenant"], w["machine"]
    with eng.begin() as c:
        v = [uuid.uuid4(), uuid.uuid4()]
        for i, vid in enumerate(v):
            c.execute(text("insert into plc_version (id, tenant_id, machine_id, sha256) values (:i, :t, :m, :h)"),
                      dict(i=vid, t=t, m=m.id, h=str(i) * 64))
        ch = uuid.uuid4()
        c.execute(text("insert into plc_change (id, tenant_id, machine_id, from_version_id, to_version_id, created_at) "
                       "values (:i, :t, :m, :a, :b, :c)"), dict(i=ch, t=t, m=m.id, a=v[0], b=v[1], c=NOW - timedelta(hours=3)))
    with service_session(eng) as sv:
        facts = alerts.evaluation_inputs(sv, t, NOW).facts
        assert [(f.kind, round(f.value), f.key) for f in facts if f.kind == "unapproved_plc_change"] == [
            ("unapproved_plc_change", 3, f"plc_change:{ch}")]
        key = "downtime:" + uuid.uuid4().hex
        alerts.record_sends(sv, t, [send(w, key=key), send(w, "backup", key=key + "#esc", escalated_from=key)], NOW)
        ex = {e.event_key: e for e in alerts.evaluation_inputs(sv, t, NOW + timedelta(minutes=5)).existing}
    assert ex[key].escalated is True and ex[key + "#esc"].is_escalation is True
    assert ex[key].acknowledged is False


def test_evaluation_with_no_stewards_is_empty(engine, tenants):
    with service_session(engine) as sv:
        inp = alerts.evaluation_inputs(sv, tenants[1].tenant_id, NOW)
    assert inp.facts == () and inp.stewards == ()
    with pytest.raises(StoreInvalidInput), service_session(engine) as sv:
        alerts.evaluation_inputs(sv, tenants[1].tenant_id, datetime(2026, 1, 1))
