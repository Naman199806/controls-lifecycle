"""store.routing against a real Postgres with RLS (brief 200). Skipped without a database."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from store import lines, machines, plants, tickets
from store import routing as r
from store.errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound


@pytest.fixture
def site(a, tenants):
    me = (tenants[0].user_id, "Erin Admin")
    with a() as s:
        p = plants.create(s, f"Routing plant {uuid.uuid4().hex[:6]}")
        ln = lines.create(s, p.id, "Line 1")
        m = machines.create(s, ln.id, "Filler")
    return {"plant": p.id, "machine": m.id, "me": me}


def test_defaults_are_seeded_once_and_tenant_b_sees_nothing(a, b, site):
    with a() as s:
        c = r.config(s, site["plant"])
        assert [t["name"] for t in c["teams"]] == list(r.DEFAULT_TEAMS)
        assert len(c["rules"]) == len(r.DEFAULT_RULES) and c["settings"]["escalation_minutes"] == 30
        assert len(r.config(s, site["plant"])["teams"]) == 6
    with b() as s:
        n = s.conn.execute(text("select count(*) from team")).scalar_one()
        assert n == 0
        with pytest.raises(StoreNotFound):
            r.config(s, site["plant"])


def test_teams_rules_owners_and_routing_end_to_end(a, site):
    me, plant = site["me"], site["plant"]
    with a() as s:
        c = r.config(s, plant)
        controls = next(t for t in c["teams"] if t["name"] == "Controls")
        r.save_team(s, plant, name="Controls", team_id=controls["id"], lead=me, members=[me])
        r.set_machine_owner(s, plant, machine_id=site["machine"], team_id=controls["id"], shift_id="*", owner=me)
        c = r.config(s, plant)
        res = r.route(c, kind="work_order", fault_code="F-412", machine_id=site["machine"], machine_name="Filler", at=datetime(2026, 12, 14, 9, tzinfo=timezone.utc))
        assert res["team"]["name"] == "Controls" and res["person"][0] == me[0] and res["role"] == "owner"
        with pytest.raises(StoreInvalidInput):
            r.save_team(s, plant, name="controls")             # same name, another case
        with pytest.raises(StoreInvalidInput) as e:
            r.delete_team(s, controls["id"])                    # rules still send there
        assert e.value.details["routing_code"] == "ROUTING_TEAM_IN_USE"
        reordered = list(reversed(c["rules"]))
        out = r.save_rules(s, plant, reordered)
        assert [x["label"] for x in out] == [x["label"] for x in reordered]
        s2 = r.save_settings(s, plant, escalation_minutes=15, channels={"email": True})
        assert s2["escalation_minutes"] == 15 and s2["channels"]["email"] is True
        with pytest.raises(StoreInvalidInput):
            r.save_settings(s, plant, escalation_minutes=2)


def test_a_ticket_cannot_close_until_the_signoff_is_released(a, site):
    me, plant = site["me"], site["plant"]
    with a() as s:
        c = r.config(s, plant)
        quality = next(t for t in c["teams"] if t["name"] == "Quality")
        t = tickets.create(s, plant, title="Hold pallets 12 to 14", by=me, owner=me, kind="quality_hold", machine_id=site["machine"])
        sid = r.request_signoff(s, t["id"], quality["id"], "Quality release of the held parts", me)
        assert [x["label"] for x in r.open_signoffs(s, t["id"])] == ["Quality release of the held parts"]
        with pytest.raises(StoreInvalidTransition) as e:
            tickets.set_status(s, t["id"], me, "done")
        assert e.value.details["ticket_code"] == r.SIGNOFF_REQUIRED
        with pytest.raises(StoreInvalidInput) as e2:           # not on Quality yet
            r.release_signoff(s, sid, (uuid.uuid4(), "Someone Else"))
        assert e2.value.details["routing_code"] == r.SIGNOFF_TEAM_ONLY
        r.save_team(s, plant, name="Quality", team_id=quality["id"], members=[me])
        r.release_signoff(s, sid, me)
        assert r.open_signoffs(s, t["id"]) == []
        assert tickets.set_status(s, t["id"], me, "done")["status"] == "done"


def test_board_and_guest_links(a, svc, site):
    me, plant = site["me"], site["plant"]
    with a() as s:
        t = tickets.create(s, plant, title="Servo fault", by=me, owner=me, machine_id=site["machine"], description="Drive trips on night shift")
        secret = tickets.create(s, plant, title="HR matter", by=me, owner=me, restricted=True)
        board = r.create_link(s, plant, kind="board", by=me)
        guest = r.create_link(s, plant, kind="guest", by=me, ticket_id=t["id"], label="OEM tech", days=100)
        with pytest.raises(StoreInvalidInput):                  # a restricted ticket is never shared
            r.create_link(s, plant, kind="guest", by=me, ticket_id=secret["id"])
        stored = s.conn.execute(text("select token_hash from access_link where id = :i"), {"i": board["id"]}).scalar_one()
        assert stored == r.hash_token(board["token"]) and board["token"] not in stored
    with svc() as ss:
        bl = r.resolve_link(ss, board["token"])
        assert bl and bl["kind"] == "board"
        titles = [x["title"] for x in r.board(ss, bl["tenant_id"], bl["plant_id"])]
        assert "Servo fault" in titles and "HR matter" not in titles
        gl = r.resolve_link(ss, guest["token"])
        assert gl and gl["expires_at"] <= datetime.now(timezone.utc) + timedelta(days=14, seconds=5)
        r.guest_comment(ss, gl, "Check the encoder cable")
        view = r.guest_ticket(ss, gl)
        assert view["title"] == "Servo fault" and view["comments"][-1]["by_name"] == "Guest (OEM tech)"
        assert "owner" not in view
        assert r.resolve_link(ss, "rlk_nope") is None and r.resolve_link(ss, "") is None
    with a() as s:
        old = board
        again = r.create_link(s, plant, kind="board", by=me)    # a new board link switches the old one off
        assert again["token"] != old["token"]
        r.revoke_link(s, guest["id"])
        assert len(r.list_links(s, plant)) == 1
    with svc() as ss:
        assert r.resolve_link(ss, old["token"]) is None
        assert r.resolve_link(ss, guest["token"]) is None
        assert r.resolve_link(ss, again["token"]) is not None
        future = datetime.now(timezone.utc) + timedelta(days=15)
        assert r.resolve_link(ss, guest["token"], now=future) is None


def test_route_take_hand_back_hand_off_release_and_escalate(a, engine, tenants, site):
    me, plant = site["me"], site["plant"]
    dev = (uuid.uuid4(), "Dev Patel")
    ravi = (uuid.uuid4(), "Ravi Menon")
    now = datetime(2026, 12, 14, 23, 0, tzinfo=timezone.utc)      # night shift
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:a), (:b)"), {"a": dev[0], "b": ravi[0]})
    with a() as s:
        c = r.config(s, plant)
        team = {t["name"]: t for t in c["teams"]}
        r.save_team(s, plant, name="Controls", team_id=team["Controls"]["id"], lead=me, members=[me, ravi, dev])
        r.save_team(s, plant, name="Quality", team_id=team["Quality"]["id"], lead=None, members=[dev])
        r.set_machine_owner(s, plant, machine_id=site["machine"], team_id=team["Controls"]["id"], shift_id="night", owner=ravi, backup=dev)
        t = tickets.create(s, plant, title="Servo fault on filler", by=me, owner=me, priority="high", fault_code="F-412", machine_id=site["machine"])
        routed = r.route_ticket(s, t["id"], me, now=now)
        assert routed["team"] == "Controls" and [a_["user_id"] for a_ in routed["assignees"]] == [str(ravi[0])]
        assert routed["routing"]["reason"] == "Controls · Ravi (owns Filler, night shift) · rule: servo fault F-4xx"
        # Nobody accepts: 30 minutes later it climbs to the backup (Dev), another 30 to the lead (me).
        assert r.escalate_due(s, plant, now=now + timedelta(minutes=29)) == []
        moved = r.escalate_due(s, plant, now=now + timedelta(minutes=30))
        assert [(m["level"], m["role"], m["to"][0]) for m in moved] == [(1, "backup", dev[0])]
        moved = r.escalate_due(s, plant, now=now + timedelta(minutes=61))
        assert [(m["level"], m["role"]) for m in moved] == [(2, "lead")]
        n = s.conn.execute(text("select count(*) from ticket_notice where ticket_id = :i"), {"i": t["id"]}).scalar_one()
        assert n >= 2
        # Dev hands it back (reason required), then the lead takes it.
        with pytest.raises(StoreInvalidInput):
            r.hand_back(s, t["id"], me, " ", now=now)
        back = r.hand_back(s, t["id"], me, "I am on the other line", now=now + timedelta(minutes=62))
        assert back["routing"]["accepted_at"] is None and "handed back" in back["routing"]["reason"]
        taken = r.take(s, t["id"], me, now=now + timedelta(minutes=63))
        assert [a_["user_id"] for a_ in taken["assignees"]] == [str(me[0])] and taken["routing"]["accepted_at"]
        with pytest.raises(StoreInvalidInput):
            r.take(s, t["id"], (uuid.uuid4(), "Outsider"), now=now)
        # Needs Quality sign-off: it moves, cannot close, comes back once Quality releases it.
        moved = r.hand_off(s, t["id"], team["Quality"]["id"], me, mode="signoff", label="Quality release of the first parts", note="Parts 1 to 12", now=now)
        assert moved["team"] == "Quality" and moved["routing"]["return_to"]["team_name"] == "Controls"
        with pytest.raises(StoreInvalidTransition):
            tickets.set_status(s, t["id"], me, "done")
        so = r.open_signoffs(s, t["id"])[0]["id"]
        back_home = r.release_and_return(s, so, dev, now=now + timedelta(hours=1))
        assert back_home["team"] == "Controls" and back_home["routing"]["return_to"] is None
        assert tickets.set_status(s, t["id"], me, "done")["status"] == "done"
        with pytest.raises(StoreInvalidInput):
            r.reassign(s, t["id"], dev, ravi, "x")                     # Ravi is not the lead
