"""Ticket files, signed links, hide, sample tickets and routing on create (brief 203).

The first group needs no database. The second runs on a real Postgres with RLS (skips without STORE_TEST_DATABASE_URL;
give this module a fresh database) and a throwaway local document store.
"""
from __future__ import annotations

import io
import os
import uuid
from pathlib import Path

import pytest
from sqlalchemy import text

from api.routes import ticket_files as files
from api.routes import tickets as tickets_routes

REPO = Path(__file__).resolve().parents[3]
READ = frozenset({"plant:read"})
WRITE = frozenset({"plant:read", "plant:write"})


def person(name, uid):
    return {"user_id": str(uid), "name": name}


def png(size=(3000, 2000)) -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", size, (200, 30, 30)).save(buf, "PNG")
    return buf.getvalue()


# ---- no database ------------------------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def secret(monkeypatch):
    monkeypatch.setenv("FILE_LINK_SECRET", "test-secret-for-links")


def test_links_are_signed_expire_and_cannot_be_tampered_with():
    tenant = str(uuid.uuid4())
    key = f"tickets/{tenant}/{uuid.uuid4()}/a-b.png"
    token, exp = files.sign_link(tenant_id=tenant, key=key, name="b.png", mime="image/png", now=1000)
    assert exp == 1000 + files.LINK_SECONDS == 1300
    assert files.read_link(token, now=1100)["k"] == key
    assert files.read_link(token, now=1300) is None                      # expired
    body, sig = token.split(".")
    flipped = ("B" if sig[0] == "A" else "A") + sig[1:]                   # always a different signature (the old "...AA" tail
    assert flipped != sig                                                # was the signature itself 1 time in 4096: tenant and
    assert files.read_link(body + "." + flipped, now=1100) is None       # key are random uuids)  # wrong signature
    assert files.read_link("junk", now=1100) is None and files.read_link("a.b", now=1100) is None
    other = files.sign_link(tenant_id=str(uuid.uuid4()), key=key, name="b.png", mime="image/png", now=1000)[0]
    assert files.read_link(other, now=1100) is None                      # key not under the claimed tenant


def test_no_secret_is_a_503_not_an_open_door(monkeypatch):
    from fastapi import HTTPException

    monkeypatch.delenv("FILE_LINK_SECRET")
    monkeypatch.delenv("SUPABASE_JWT_SECRET", raising=False)
    with pytest.raises(HTTPException) as e:
        files.read_link("a.b")
    assert e.value.status_code == 503


def test_names_are_made_safe_and_previews_only_for_pictures():
    assert files.safe_name("../../etc/passwd") == "passwd"
    assert files.safe_name("C:\\x\\bad name<>.png") == "bad name_.png"
    assert files.safe_name("...") == "file"
    small = files.make_preview(png(), "image/png")
    from PIL import Image

    assert max(Image.open(io.BytesIO(small)).size) == files.PREVIEW_PX
    assert files.make_preview(b"%PDF-1.4", "application/pdf") is None
    assert files.make_preview(b"not an image", "image/png") is None


# ---- on a real database -----------------------------------------------------------------------------------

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
            raw.execute((REPO / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
            for f in sorted((REPO / "db" / "migrations").glob("0*_*.sql")):
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((REPO / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


@pytest.fixture
def world(engine, monkeypatch, tmp_path):
    from jobqueue import LocalDocumentStore, configure_documents
    from store import plants, tenant_session
    from v3_harness import make_client, principal

    users: dict[str, tuple[str, str]] = {}
    with engine.begin() as conn:
        for key, role, tkey in (("boss", "owner", "a"), ("member", "member", "a"), ("worker", "member", "a"), ("other", "owner", "b")):
            if tkey not in users:
                users[tkey] = (str(conn.execute(text("insert into tenant (name) values (:n) returning id"),
                                                 {"n": f"Files {tkey} {uuid.uuid4().hex[:6]}"}).scalar_one()), "")
            uid = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)"), {"t": users[tkey][0], "u": uid, "r": role})
            users[key] = (users[tkey][0], str(uid))
    with tenant_session(engine, *users["boss"]) as s:
        plant = plants.create(s, "Plant 1").id
    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    monkeypatch.setattr("api.routes.routing.get_engine", lambda: engine, raising=False)
    store = LocalDocumentStore(tmp_path / "docs")
    configure_documents(store)
    c, who = make_client(tickets_routes.router, files.router, files.public_router)

    def as_(key, scopes=WRITE):
        who.current = principal(tenant=users[key][0], user=users[key][1], scopes=scopes)
        return c

    yield as_, users, str(plant), engine, store
    configure_documents(None)


def make(c, plant, users, **extra):
    body = {"title": "Capper torque fault", "your_name": "Boss", "owner": person("Boss", users["boss"][1]), "auto_route": False, **extra}
    r = c.post(f"/plants/{plant}/tickets", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def send(c, tid, data, name="photo.png", mime="image/png", upload_id=None, who="Boss"):
    q = {"name": name, "your_name": who, **({"upload_id": upload_id} if upload_id else {})}
    return c.post(f"/tickets/{tid}/files", params=q, content=data, headers={"content-type": mime})


def test_upload_preview_signed_download_and_hide(world):
    as_, users, plant, engine, store = world
    c = as_("boss")
    t = make(c, plant, users)
    r = send(c, t["id"], png(), upload_id="phone-0001")
    assert r.status_code == 201, r.text
    att = r.json()["attachments"][0]
    assert att["name"] == "photo.png" and att["has_preview"] is True and att["size_bytes"] > 0 and r.json()["attachment_count"] == 1
    # bytes are in the tenant's private folder; the record never carries a link
    assert "storage_key" not in att
    # short-lived link -> the original, and the phone-size copy
    link = as_("worker").get(f"/ticket-attachments/{att['id']}/link").json()
    got = c.get(link["url"])
    assert got.status_code == 200 and got.content == png() and got.headers["cache-control"] == "private, no-store"
    assert got.headers["content-type"] == "image/png" and got.headers["x-content-type-options"] == "nosniff"
    small = c.get(c.get(f"/ticket-attachments/{att['id']}/link", params={"preview": True}).json()["url"])
    assert small.status_code == 200 and small.headers["content-type"] == "image/jpeg" and len(small.content) < len(got.content)
    assert c.get("/public/ticket-files/" + link["url"].rsplit("/", 1)[1] + "x").status_code == 404
    # hide: not listed, not downloadable, the row and the bytes stay for audit
    gone = as_("boss").delete(f"/ticket-attachments/{att['id']}", params={"your_name": "Boss"}).json()
    assert gone["attachments"] == [] and gone["attachment_count"] == 0
    assert gone["events"][-1]["text"].startswith("Removed photo.png")
    assert as_("boss").get(f"/ticket-attachments/{att['id']}/link").status_code == 404
    with engine.begin() as conn:
        row = conn.execute(text("select hidden_at, hidden_by_name, storage_key from ticket_attachment where id = :i"), {"i": att["id"]}).one()
    assert row.hidden_at is not None and row.hidden_by_name == "Boss"
    assert store.get(row.storage_key, users["boss"][0]) == png()


def test_a_retry_after_a_dropped_connection_does_not_add_a_second_copy(world):
    as_, users, plant, engine, store = world
    c = as_("boss")
    t = make(c, plant, users)
    a = send(c, t["id"], b"%PDF-1.4 one", name="manual.pdf", mime="application/pdf", upload_id="retry-abcdef")
    b = send(c, t["id"], b"%PDF-1.4 one", name="manual.pdf", mime="application/pdf", upload_id="retry-abcdef")
    assert a.status_code == b.status_code == 201
    assert len(b.json()["attachments"]) == 1 and b.json()["attachments"][0]["has_preview"] is False
    again = send(c, t["id"], b"%PDF-1.4 two", name="other.pdf", mime="application/pdf", upload_id="retry-uvwxyz")
    assert len(again.json()["attachments"]) == 2
    # a document is always a download, never shown inline
    link = c.get(f"/ticket-attachments/{b.json()['attachments'][0]['id']}/link").json()
    dl = c.get(link["url"])
    assert dl.headers["content-disposition"].startswith("attachment") and dl.headers["content-type"] == "application/octet-stream"


def test_size_limit_empty_files_and_permissions(world):
    as_, users, plant, engine, store = world
    c = as_("boss")
    t = make(c, plant, users)
    big = send(c, t["id"], b"x" * (files.MAX_BYTES + 1), name="big.bin", mime="application/octet-stream")
    assert big.status_code == 422 and "25 MB" in big.json()["error"]["message"]
    exact = send(c, t["id"], b"y" * files.MAX_BYTES, name="edge.bin", mime="application/octet-stream")
    assert exact.status_code == 201
    assert send(c, t["id"], b"", name="empty.txt", mime="text/plain").status_code == 422
    assert as_("worker", READ).post(f"/tickets/{t['id']}/files", params={"name": "a.txt", "your_name": "W"}, content=b"hi").status_code == 403
    assert send(as_("boss"), uuid.uuid4(), b"hi").status_code == 404


def test_other_tenants_and_restricted_tickets_get_a_404(world):
    as_, users, plant, engine, store = world
    c = as_("boss")
    t = make(c, plant, users, restricted=True)
    att = send(c, t["id"], b"secret notes", name="hr.txt", mime="text/plain").json()["attachments"][0]
    # a plain member of the same tenant cannot reach a restricted ticket's file
    assert as_("member").get(f"/ticket-attachments/{att['id']}/link").status_code == 404
    assert send(as_("member"), t["id"], b"x", name="peek.txt", mime="text/plain", who="Mia").status_code == 404
    assert as_("member").delete(f"/ticket-attachments/{att['id']}", params={"your_name": "Mia"}).status_code == 404
    # another tenant cannot either, and a link made for tenant A cannot be replayed with another tenant's key
    assert as_("other").get(f"/ticket-attachments/{att['id']}/link").status_code == 404
    assert as_("other").delete(f"/ticket-attachments/{att['id']}", params={"your_name": "X"}).status_code == 404
    # open ticket: only the person who added a file or an admin may remove it
    t2 = make(as_("boss"), plant, users, title="Open one")
    mine = send(as_("worker"), t2["id"], b"abc", name="w.txt", mime="text/plain", who="Wes").json()["attachments"][0]
    assert as_("member").delete(f"/ticket-attachments/{mine['id']}", params={"your_name": "Mia"}).status_code == 409
    assert as_("worker").delete(f"/ticket-attachments/{mine['id']}", params={"your_name": "Wes"}).status_code == 200
    again = send(as_("worker"), t2["id"], b"abc", name="w2.txt", mime="text/plain", who="Wes").json()["attachments"][0]
    assert as_("boss").delete(f"/ticket-attachments/{again['id']}", params={"your_name": "Boss"}).status_code == 200   # admin


def test_sample_tickets_load_once_and_are_labelled(world):
    as_, users, plant, engine, store = world
    c = as_("boss")
    first = c.post(f"/plants/{plant}/tickets/samples", json={"your_name": "Boss"})
    assert first.status_code == 201 and len(first.json()) == 4
    assert all("sample" in t["labels"] and t["title"].startswith("Sample:") for t in first.json())
    assert c.post(f"/plants/{plant}/tickets/samples", json={"your_name": "Boss"}).json() == []
    assert c.get(f"/plants/{plant}/tickets").json()["open"] == 4
    # another tenant's plant is not reachable
    assert as_("other").post(f"/plants/{plant}/tickets/samples", json={"your_name": "X"}).status_code == 404


def test_the_server_routes_a_new_ticket_and_stores_the_reason(world):
    as_, users, plant, engine, store = world
    c = as_("boss")
    body = {"title": "Capper fault", "your_name": "Boss", "owner": person("Boss", users["boss"][1]), "kind": "controls_check"}
    t = c.post(f"/plants/{plant}/tickets", json=body).json()
    assert t["team"] and any("Routed to" in e["text"] for e in t["events"])
    with engine.begin() as conn:
        routing = conn.execute(text("select routing from ticket where id = :i"), {"i": t["id"]}).scalar_one()
    assert routing["reason"] and routing["team_name"] == t["team"]
    # a ticket made with a team chosen keeps it, and so does one made with auto_route off
    kept = c.post(f"/plants/{plant}/tickets", json={**body, "team": "Maintenance"}).json()
    assert kept["team"] == "Maintenance" and not any("Routed to" in e["text"] for e in kept["events"])
    off = c.post(f"/plants/{plant}/tickets", json={**body, "auto_route": False}).json()
    assert off["team"] == ""
