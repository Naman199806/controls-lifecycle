"""E2E (brief 227): department front doors on real Postgres with row-level security.

An engineer asks for an engineering change; the requester cannot approve it, it cannot close until Quality and Production
have. An operator sends an idea; CI turns it into a project and the author stays credited. A stop is tagged to quality and
its minutes count there. A ticket that breached twice is escalated once. Another tenant sees none of it.

Skips without STORE_TEST_DATABASE_URL (one fresh database per module). Read-only toward plant systems.
"""
from __future__ import annotations

import os
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[2]


def _url() -> str:
    url = os.environ.get("STORE_TEST_DATABASE_URL")
    if not url:
        pytest.skip("STORE_TEST_DATABASE_URL not set")
    for prefix in ("postgresql+psycopg2://", "postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


@pytest.fixture(scope="module")
def engine():
    from store import make_engine

    eng = make_engine(_url())
    with eng.begin() as conn:
        raw = conn.connection.driver_connection
        if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
            raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
            for f in sorted((ROOT / "db" / "migrations").glob("0*_*.sql")):
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


def test_department_front_doors(engine):
    from store import department_work as D
    from store import lines, plants, projects, tenant_session, tickets
    from store.errors import StoreError, StoreNotFound

    who: dict[str, tuple[uuid.UUID, str]] = {}
    with engine.begin() as conn:
        tenant = str(conn.execute(text("insert into tenant (name) values ('E2E departments') returning id")).scalar_one())
        other = str(conn.execute(text("insert into tenant (name) values ('E2E departments other') returning id")).scalar_one())
        for key, role, t in (("ada", "owner", tenant), ("eng", "member", tenant), ("zed", "owner", other)):
            uid = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)"), {"t": t, "u": uid, "r": role})
            who[key] = (uid, key.capitalize())
    ada, eng = who["ada"], who["eng"]

    def as_(person, t=tenant):
        return tenant_session(engine, t, str(person[0]))

    with as_(ada) as s:
        plant = plants.create(s, "Plant 1").id
        line = lines.create(s, plant, "Line 1").id

    # engineering change: quality and production approve, the requester cannot
    with as_(eng) as s:
        ecr = D.create(s, plant, "eng_change", {"what": "New guide rail", "why": "Jams", "affected": "Capper, SOP-4"}, eng, line_id=line)
        tid = ecr["ticket"]["id"]
        assert ecr["ticket"]["team"] == "Engineering" and ecr["ticket"]["labels"] == ["eng_change"]
        assert ecr["approval"]["pending"] == ["Quality", "Production"]
        with pytest.raises(StoreError):
            D.decide(s, tid, ecr["approval"]["teams"][0]["team_id"], "approve", eng)
        with pytest.raises(StoreError):
            tickets.set_status(s, tid, eng, "done")
    with as_(ada) as s:
        for team in ecr["approval"]["teams"]:
            done = D.decide(s, tid, team["team_id"], "approve", ada)
        assert done["approval"]["state"] == "approved"
        assert tickets.set_status(s, tid, ada, "done")["status"] == "done"

    # idea to project: the author stays credited, nothing is claimed before it is measured
    with as_(eng) as s:
        idea = D.create(s, plant, "ci_idea", {"category": "speed", "idea": "Stage the caps at the capper"}, eng, line_id=line)
    with as_(ada) as s:
        turned = D.idea_to_project(s, idea["ticket"]["id"], ada)
        again = D.idea_to_project(s, idea["ticket"]["id"], ada)
        assert turned["project_id"] == again["project_id"]
        assert turned["author_name"] == "Eng" and turned["outcome"]["state"] == "no_data"
        assert "Idea by Eng" in projects.get(s, turned["project_id"]).description
        assert tickets.get(s, idea["ticket"]["id"])["project_id"] == turned["project_id"]

    # a stop tagged to quality counts its own minutes there
    start = datetime.now(timezone.utc) - timedelta(days=1)
    with as_(ada) as s:
        stop = s.conn.execute(text(
            "insert into downtime_event (tenant_id, line_id, natural_key, started_at, ended_at) "
            "values (:t, :l, 'e2e-1', :a, :b) returning id"),
            {"t": tenant, "l": line, "a": start, "b": start + timedelta(minutes=18)}).scalar_one()
        D.tag_stop(s, stop, "quality", ada)
        since = start - timedelta(days=1)
        assert D.work_counts(s, "quality", plant, since)["cause_minutes"] == 18.0
        assert D.work_counts(s, "controls", plant, since)["cause_minutes"] == 0.0
        assert D.stops(s, plant, since=since)[0]["department_key"] == "quality"
        D.tag_stop(s, stop, None, ada)
        assert D.work_counts(s, "quality", plant, since)["cause_minutes"] == 0.0

    # two breaches escalate once
    with as_(eng) as s:
        issue = D.create(s, plant, "npi_issue", {"product": "Widget B", "issue": "Label skew"}, eng)
    later = datetime.now(timezone.utc) + timedelta(hours=97)
    with as_(ada) as s:
        made = D.escalate_due(s, plant, ada, now=later)
        assert [m["source_ticket_id"] for m in made if m["source_ticket_id"] == issue["ticket"]["id"]]
        assert D.escalate_due(s, plant, ada, now=later) == []
        queue = D.queue(s, "plant_leadership", plant)
        assert any(i["source_ticket_id"] == issue["ticket"]["id"] for i in queue.items)
        assert any(i["kind_key"] == "npi_issue" for i in D.queue(s, "npi", plant).items)
        assert D.queue(s, "npi", plant, limit=1).next_cursor is None

    with as_(who["zed"], other) as s:
        assert D.queue(s, "npi", plant).items == []
        with pytest.raises(StoreNotFound):
            D.get(s, issue["ticket"]["id"])
