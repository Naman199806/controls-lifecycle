"""E2E (brief 128): line main everywhere. An engineer publishes a guide to the line (brief 121), Olga approves it,
and from then on the floor card, the machine page and the Teams/Slack answer read it first. A contractor reads line
main until their end date and then cannot, even though they are still a member of the company.

Real Postgres via STORE_TEST_DATABASE_URL or a testcontainer (skips otherwise). The routes are the real
``api.routes.line_hub`` / ``line_members`` / ``floor`` on a local app (the lead registers them in api.main); the
answer path is the real ``DbChatBackend`` on ``FakeLLM``. No network, no LLM.
"""
from __future__ import annotations

import json
import os
import sys
import uuid
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS = ROOT / "db" / "migrations"
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
READ = frozenset({"plant:read"})
WRITE = frozenset({"plant:read", "plant:write"})
GUIDE = ("E21 capper jam\n1. Stop the capper at the end of the cycle.\n2. Clear the cap from the starwheel pocket.\n"
         "3. Reset E21 on the HMI and run 10 caps.")


def _psycopg(url: str) -> str:
    for prefix in ("postgresql+psycopg2://", "postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


@pytest.fixture(scope="module")
def engine():
    url = os.environ.get("STORE_TEST_DATABASE_URL")
    container = None
    if not url:
        try:
            from testcontainers.postgres import PostgresContainer
        except ImportError:
            pytest.skip("testcontainers not installed and STORE_TEST_DATABASE_URL not set")
        try:
            container = PostgresContainer("pgvector/pgvector:pg16")
            container.start()
        except Exception as e:  # docker missing, daemon down, image pull blocked...
            pytest.skip(f"Docker unavailable for Postgres testcontainer: {type(e).__name__}: {e}")
        url = container.get_connection_url()
    from store import make_engine

    eng = make_engine(_psycopg(url))
    with eng.begin() as conn:
        raw = conn.connection.driver_connection
        if raw.execute("select to_regclass('public.line_member')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted(MIGRATIONS.glob("0*_*.sql"))
            else:  # a database another suite migrated before 0057 existed
                files = [MIGRATIONS / "0057_line_members.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()
    if container is not None:
        container.stop()


@pytest.fixture
def plant(engine):
    """One company: Olga owns it and the line, Erin engineers, Tom maintains, Cory is a contractor."""
    people: dict[str, str] = {}
    with engine.begin() as conn:
        tid = conn.execute(text("insert into tenant (name) values (:n) returning id"),
                           {"n": f"Line Main Everywhere {uuid.uuid4().hex[:6]}"}).scalar_one()
        for name, role in (("olga", "owner"), ("erin", "member"), ("tom", "member"), ("cory", "viewer")):
            uid = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)"),
                         {"t": tid, "u": uid, "r": role})
            people[name] = str(uid)
    from store import lines, machines, plants, tenant_session
    with tenant_session(engine, tid, people["olga"]) as s:
        ln = lines.create(s, plants.create(s, "Bottling plant").id, "Line 3 capper")
        m = machines.create(s, ln.id, "Capper SC-400")
    return str(tid), people, str(ln.id), str(m.id)


def test_contractor_reads_line_main_until_the_end_date_then_cannot(engine, plant, monkeypatch, tmp_path):
    from ai.core.fake import FakeLLM
    from ai.core.llm import LLMResponse
    from jobqueue import LocalDocumentStore, configure_documents
    from v3_harness import make_client, principal

    from api.routes import chat, floor, line_hub, line_members

    tid, who_is, line_id, machine_id = plant
    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    monkeypatch.setattr(chat, "get_engine", lambda: engine)
    configure_documents(LocalDocumentStore(tmp_path))
    c, who = make_client(line_hub.router, line_members.router, floor.router)
    c.app.dependency_overrides[line_hub.get_hub_today] = lambda: date(2026, 12, 8)

    def as_(name: str, scopes=WRITE):
        who.current = principal(tenant=tid, user=who_is[name], scopes=scopes)
        return c

    # Olga owns the line; Erin drafts a guide and publishes it; Olga approves: it is line main now
    assert as_("olga").put(f"/lines/{line_id}/stewards", json={"stewards": [
        {"user_id": who_is["olga"], "role": "owner", "display_name": "Olga"},
        {"user_id": who_is["erin"], "role": "backup", "display_name": "Erin"}]}).status_code == 200
    guide = as_("erin").post("/workspace/items", json={"kind": "troubleshooting", "title": "E21 capper jam",
                                                       "body": GUIDE, "line_id": line_id, "machine_id": machine_id}).json()
    cr = as_("erin").post(f"/lines/{line_id}/change-requests", json={
        "item_ids": [guide["id"]], "title": "E21 guide", "reason": "Night shift lost 40 min on E21", "your_name": "Erin"})
    assert cr.status_code == 201, cr.text
    done = as_("olga").post(f"/change-requests/{cr.json()['id']}/reviews", json={"decision": "approve"})
    assert done.status_code == 200 and done.json()["status"] == "merged", done.text
    item_id = done.json()["items"][0]["library_item_id"]
    as_("erin").post("/workspace/items", json={"kind": "note", "title": "Erin's private E21 theory",
                                               "body": "maybe the starwheel", "line_id": line_id})

    # Olga adds Cory as a contractor whose last day is today, and Tom as maintenance
    r = as_("olga").post(f"/lines/{line_id}/members", json={"user_id": who_is["cory"], "role": "contractor",
                                                            "display_name": "Cory Contractor", "until": _today(engine)})
    assert r.status_code == 201, r.text
    member_id = r.json()["id"]
    assert as_("olga").post(f"/lines/{line_id}/members", json={"user_id": who_is["tom"], "role": "maintenance",
                                                               "display_name": "Tom Tech"}).status_code == 201
    assert [m["display_name"] for m in as_("olga").get(f"/lines/{line_id}/members").json()["expiring_soon"]] == [
        "Cory Contractor"]

    # Cory's last day: the machine page list, the floor card and the answer sources all show line main
    cory = as_("cory", READ)
    got = cory.get(f"/machines/{machine_id}/line-main").json()["items"]
    assert [(i["label"], i["title"], i["revision"]) for i in got] == [("line main", "E21 capper jam", "A")]
    card = cory.get(f"/machines/{machine_id}/floor/card").json()
    assert [(x["label"], x["title"]) for x in card["line_main"]] == [("line main", "E21 capper jam")]
    assert card["line_main"][0]["text"] == GUIDE                         # the text the floor app keeps offline

    # The Teams/Slack answer reads line main first and never Erin's draft
    reply = {"causes": [], "checks": [], "parts": [], "not_covered": None,
             "fix_steps": [{"text": "Clear the cap from the starwheel pocket.", "sources": [f"linemain:{item_id}"]}]}
    llm = FakeLLM([LLMResponse(text=json.dumps(reply), model="fake-1")])
    ans = chat.DbChatBackend(llm).answer(SimpleNamespace(tenant_id=tid, user_id=who_is["olga"], install_id=uuid.uuid4()),
                                         uuid.UUID(machine_id), question="E21 capper jam", fault_code=None)
    assert ans["tool_calls"][0] == "search_line_main"
    assert "private E21 theory" not in llm.calls[0]["messages"][0].text
    assert ans["fix_steps"][0]["sources"] == [f"linemain:{item_id}"]

    # The end date passes. Cory is still in the company but line main is closed to them, even with the setting on
    with engine.begin() as conn:
        conn.execute(text("update line_member set until = current_date - 1 where id = :i"), {"i": member_id})
    me = cory.get(f"/lines/{line_id}/access/me").json()
    assert me["can_read"] is False and me["expired"] is True and me["role"] == "contractor"
    assert cory.get(f"/machines/{machine_id}/line-main").json()["items"] == []
    assert cory.get(f"/machines/{machine_id}/floor/card").json()["line_main"] == []
    assert cory.get(f"/lines/{line_id}/main").json()["items"] == []
    assert cory.get(f"/lines/{line_id}/answer-sources").json()["sources"] == []
    assert len(as_("tom", READ).get(f"/machines/{machine_id}/line-main").json()["items"]) == 1   # others unaffected
    listed = as_("olga").get(f"/lines/{line_id}/members").json()["members"]
    assert [(m["display_name"], m["expired"]) for m in listed] == [("Cory Contractor", True), ("Tom Tech", False)]

    # Olga extends the contract: access returns. Then she turns "everyone reads every line" off for the plant
    assert as_("olga").patch(f"/line-members/{member_id}", json={"until": _today(engine, 14)}).status_code == 200
    assert len(cory.get(f"/machines/{machine_id}/line-main").json()["items"]) == 1
    assert as_("olga").put("/line-access", json={"everyone_reads_every_line": False}).status_code == 200
    # Tom has a line row, so he still reads; once his row is removed he is shut out while the setting is off
    assert as_("tom", READ).get(f"/lines/{line_id}/access/me").json()["can_read"] is True
    assert as_("olga").get(f"/lines/{line_id}/members").json()["everyone_reads_every_line"] is False
    with engine.begin() as conn:
        conn.execute(text("delete from line_member where user_id = :u"), {"u": who_is["tom"]})
    assert as_("tom", READ).get(f"/machines/{machine_id}/line-main").json()["items"] == []
    assert len(as_("olga", READ).get(f"/machines/{machine_id}/line-main").json()["items"]) == 1   # owners always read
    assert as_("olga").put("/line-access", json={"everyone_reads_every_line": True}).status_code == 200
    assert len(as_("tom", READ).get(f"/machines/{machine_id}/line-main").json()["items"]) == 1


def _today(engine, days: int = 0) -> str:
    with engine.connect() as conn:
        return str(conn.execute(text("select current_date + :d"), {"d": days}).scalar_one())
