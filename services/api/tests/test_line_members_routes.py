"""Line members routes (brief 128). The flow runs on a real Postgres (all migrations, RLS) and skips without
STORE_TEST_DATABASE_URL; validation is tested without a database. No network, no LLM.

The router is not registered in api.main yet (lead-owned); these tests mount it on a local app."""
from __future__ import annotations

import os
import uuid
from datetime import date, timedelta
from pathlib import Path

import pytest
from sqlalchemy import text

from api.routes import line_members as routes

REPO = Path(__file__).resolve().parents[3]
READ = frozenset({"plant:read"})
WRITE = frozenset({"plant:read", "plant:write"})
GUIDE = "1. Check the starwheel for a jammed cap.\n2. Clear it.\n3. Reset E21 on the HMI."


def test_validation_without_a_database():
    from v3_harness import make_client, principal
    c, who = make_client(routes.router)
    who.current = principal(scopes=WRITE)
    lid = uuid.uuid4()
    uid = str(uuid.uuid4())
    assert c.post(f"/lines/{lid}/members", json={"user_id": uid, "role": "captain", "display_name": "A"}).status_code == 422
    assert c.post(f"/lines/{lid}/members", json={"user_id": uid, "role": "viewer", "display_name": ""}).status_code == 422
    assert c.post(f"/lines/{lid}/members", json={"user_id": "nope", "role": "viewer", "display_name": "A"}).status_code == 422
    assert c.put("/line-access", json={}).status_code == 422
    assert c.patch(f"/line-members/{uuid.uuid4()}", json={"role": "captain"}).status_code == 422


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
        if raw.execute("select to_regclass('public.line_member')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((REPO / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((REPO / "db" / "migrations").glob("0*_*.sql"))
            else:  # a database another suite migrated before 0057 existed
                files = [REPO / "db" / "migrations" / "0057_line_members.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((REPO / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


@pytest.fixture(scope="module")
def people(engine):
    out: dict[str, tuple[str, str]] = {}
    with engine.begin() as conn:
        ta = conn.execute(text("insert into tenant (name) values ('Members Tenant A') returning id")).scalar_one()
        tb = conn.execute(text("insert into tenant (name) values ('Members Tenant B') returning id")).scalar_one()
        for name, t, role in (("owner", ta, "owner"), ("tech", ta, "member"), ("con", ta, "viewer"),
                              ("other", tb, "owner")):
            uid = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)"),
                         {"t": t, "u": uid, "r": role})
            out[name] = (str(t), str(uid))
    return out


@pytest.fixture
def client(engine, people, monkeypatch):
    from v3_harness import make_client, principal

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    c, who = make_client(routes.router)

    def as_(name: str, scopes=WRITE):
        t, u = people[name]
        who.current = principal(tenant=t, user=u, scopes=scopes)
        return c
    return as_


@pytest.fixture
def line(engine, people):
    from store import lines, machines, plants, tenant_session

    t, u = people["owner"]
    with tenant_session(engine, t, u) as s:
        ln = lines.create(s, plants.create(s, f"Members plant {uuid.uuid4().hex[:5]}").id, "Capper line")
        m = machines.create(s, ln.id, "Capper 1")
        iid, rid = uuid.uuid4(), uuid.uuid4()
        s.conn.execute(text("""insert into library_item (id, tenant_id, scope, scope_id, line_id, kind, title, tags)
                               values (:i, :t, 'line', :l, :l, 'procedure', 'Capper jam E21', array['hub:troubleshooting'])"""),
                       {"i": iid, "t": t, "l": ln.id})
        s.conn.execute(text("""insert into library_revision (id, tenant_id, item_id, label, body, status, approver_name,
                                                              released_at)
                               values (:r, :t, :i, 'B', cast(:b as jsonb), 'released', 'Olga Owner', now())"""),
                       {"r": rid, "t": t, "i": iid, "b": '{"text": "' + GUIDE.replace("\n", "\\n") + '"}'})
        s.conn.execute(text("update library_item set current_revision_id = :r where id = :i"), {"r": rid, "i": iid})
    return ln, m


def _until(engine, days: int) -> str:
    with engine.connect() as conn:
        return str(conn.execute(text("select current_date + :d"), {"d": days}).scalar_one())


def test_add_list_update_remove_and_expiring(client, engine, people, line):
    ln, _ = line
    c = client("owner")
    assert c.get(f"/lines/{ln.id}/members").json()["members"] == []
    r = c.post(f"/lines/{ln.id}/members", json={"user_id": people["tech"][1], "role": "maintenance",
                                                "display_name": "Tom Tech"})
    assert r.status_code == 201, r.text
    mid = r.json()["id"]
    r = c.post(f"/lines/{ln.id}/members", json={"user_id": people["con"][1], "role": "contractor",
                                                "display_name": "Cory Contractor", "until": _until(engine, 3)})
    assert r.status_code == 201 and r.json()["active"] is True
    assert c.post(f"/lines/{ln.id}/members", json={"user_id": people["con"][1], "role": "contractor",
                                                  "display_name": "No end date"}).status_code == 422
    body = c.get(f"/lines/{ln.id}/members").json()
    assert [m["display_name"] for m in body["members"]] == ["Cory Contractor", "Tom Tech"]
    assert [m["display_name"] for m in body["expiring_soon"]] == ["Cory Contractor"]
    assert body["can_manage"] is True and body["everyone_reads_every_line"] is True
    assert c.patch(f"/line-members/{mid}", json={"role": "engineer"}).json()["role"] == "engineer"
    assert c.delete(f"/line-members/{mid}").status_code == 204
    assert c.delete(f"/line-members/{mid}").status_code == 404


def test_a_plain_member_may_read_but_not_manage(client, people, line):
    ln, _ = line
    c = client("tech")
    body = c.get(f"/lines/{ln.id}/members").json()
    assert body["can_manage"] is False
    r = c.post(f"/lines/{ln.id}/members", json={"user_id": people["tech"][1], "role": "owner", "display_name": "Me"})
    assert r.status_code == 403
    assert c.put("/line-access", json={"everyone_reads_every_line": False}).status_code == 403


def test_contractor_reads_line_main_until_the_end_date_then_cannot(client, engine, people, line):
    ln, m = line
    owner = client("owner")
    r = owner.post(f"/lines/{ln.id}/members", json={"user_id": people["con"][1], "role": "contractor",
                                                    "display_name": "Cory", "until": _until(engine, 0)})
    assert r.status_code == 201
    mid = r.json()["id"]
    con = client("con")
    assert con.get(f"/lines/{ln.id}/access/me").json() == {
        "can_read": True, "role": "contractor", "until": _until(engine, 0), "expired": False}
    got = con.get(f"/machines/{m.id}/line-main").json()
    assert [i["title"] for i in got["items"]] == ["Capper jam E21"] and got["items"][0]["label"] == "line main"
    assert got["items"][0]["revision"] == "B" and "starwheel" in got["items"][0]["text"]
    with engine.begin() as conn:                      # the end date passes
        conn.execute(text("update line_member set until = current_date - 1 where id = :i"), {"i": mid})
    me = con.get(f"/lines/{ln.id}/access/me").json()
    assert me["can_read"] is False and me["expired"] is True
    assert con.get(f"/machines/{m.id}/line-main").json()["items"] == []


def test_setting_off_hides_line_main_from_people_not_on_the_line(client, people, line):
    ln, m = line
    owner = client("owner")
    assert owner.get("/line-access").json()["everyone_reads_every_line"] is True
    assert owner.put("/line-access", json={"everyone_reads_every_line": False}).json()["everyone_reads_every_line"] is False
    try:
        assert client("tech").get(f"/machines/{m.id}/line-main").json()["items"] == []
        assert client("tech").get(f"/lines/{ln.id}/access/me").json()["can_read"] is False
        assert len(client("owner").get(f"/machines/{m.id}/line-main").json()["items"]) == 1
    finally:
        client("owner").put("/line-access", json={"everyone_reads_every_line": True})
    assert len(client("tech").get(f"/machines/{m.id}/line-main").json()["items"]) == 1


def test_other_company_gets_404(client, line):
    ln, m = line
    c = client("other")
    assert c.get(f"/lines/{ln.id}/members").status_code == 404
    assert c.get(f"/machines/{m.id}/line-main").status_code == 404


def test_floor_card_carries_line_main_and_only_my_drafts(client, engine, people, line, monkeypatch):
    """The floor card (brief 110) lists line main for the machine and the asker's own drafts, labelled."""
    from store import line_hub as hub, tenant_session

    from api.routes import floor

    ln, m = line
    t, u = people["owner"]
    with tenant_session(engine, t, u) as s:
        hub.create_item(s, hub.WorkItemIn(kind="troubleshooting", title="Owner draft", body="my idea", line_id=ln.id))
    from v3_harness import make_client, principal
    fc, who = make_client(floor.router)
    who.current = principal(tenant=t, user=u, scopes=WRITE)
    card = fc.get(f"/machines/{m.id}/floor/card").json()
    assert [(x["label"], x["title"]) for x in card["line_main"]] == [("line main", "Capper jam E21"),
                                                                      ("draft", "Owner draft")]
    who.current = principal(tenant=people["tech"][0], user=people["tech"][1], scopes=WRITE)
    assert [x["label"] for x in fc.get(f"/machines/{m.id}/floor/card").json()["line_main"]] == ["line main"]


def test_chat_answer_reads_line_main_first_and_never_a_draft(engine, people, line, monkeypatch, tmp_path):
    """Teams/Slack path (brief 117): the bot runs as the installer but answers a whole channel, so it reads line
    main only. The installer's own draft must not reach the model or the reply."""
    import json
    from types import SimpleNamespace as N

    from ai.core.fake import FakeLLM
    from ai.core.llm import LLMResponse
    from jobqueue import LocalDocumentStore, configure_documents
    from store import line_hub as hub, tenant_session

    from api.routes import chat

    ln, m = line
    t, u = people["owner"]
    with tenant_session(engine, t, u) as s:
        hub.create_item(s, hub.WorkItemIn(kind="troubleshooting", title="Private E21 idea", body="secret starwheel idea",
                                          line_id=ln.id))
        item = s.conn.execute(text("select id from library_item where line_id = :l"), {"l": ln.id}).scalar_one()
    monkeypatch.setattr(chat, "get_engine", lambda: engine)
    configure_documents(LocalDocumentStore(tmp_path))
    reply = {"causes": [], "checks": [], "parts": [], "not_covered": None,
             "fix_steps": [{"text": "Check the starwheel for a jammed cap.", "sources": [f"linemain:{item}"]}]}
    llm = FakeLLM([LLMResponse(text=json.dumps(reply), model="fake-1")])
    backend = chat.DbChatBackend(llm)
    out = backend.answer(N(tenant_id=t, user_id=u, install_id=uuid.uuid4()), m.id, question="E21 capper jam",
                         fault_code=None)
    assert out["tool_calls"][0] == "search_line_main"
    assert [c["id"] for c in out["citations"] if c["kind"] in ("line_main", "draft")] == [f"linemain:{item}"]
    sent = llm.calls[0]["messages"][0].text
    assert "Capper jam E21" in sent and "Private E21 idea" not in sent and "secret" not in sent
    assert out["fix_steps"][0]["text"] == "Check the starwheel for a jammed cap."
