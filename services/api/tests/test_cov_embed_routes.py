"""Coverage for api.routes.embed: engineer token routes, the panel builder, the rung lookup and DbEmbedBackend, over
in-memory stand-ins for store.embed_tokens, store.machine_tags and the sessions."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
from types import SimpleNamespace as N
from uuid import uuid4

import pytest
import store
import store.embed_tokens as et
import store.fault_codes as fault_codes
import store.machine_tags as machine_tags

from api.routes import embed
from api.routes import fault_trace
from cov267_api import install_session, make_client
from v3_harness import TENANT_B, USER_B, principal

NOW = datetime(2026, 12, 8, 6, 0, tzinfo=timezone.utc)
MACHINE, LINE = uuid4(), uuid4()


def token_row(tenant, scope="machine", **kw):
    base = dict(id=uuid4(), scope=scope, machine_id=MACHINE if scope == "machine" else None,
                line_id=LINE if scope == "line" else None, prefix="emb_ab", label="L", allowed_origins=["https://x.test"],
                expires_at=NOW, revoked=False, revoked_at=None, last_used_at=None, created_at=NOW, tenant=tenant)
    base.update(kw)
    return N(**base)


class FakeTokens:
    def __init__(self):
        self.rows = []

    def create(self, s, *, scope, target_id, allowed_origins, label, expires_at):
        row = token_row(s.tenant_id, scope=scope, allowed_origins=allowed_origins, label=label, expires_at=expires_at)
        self.rows.append(row)
        return row, "emb_plain_secret"

    def list_tokens(self, s, *, machine_id=None, line_id=None):
        return [r for r in self.rows if r.tenant == s.tenant_id and (machine_id is None or r.machine_id == machine_id)
                and (line_id is None or r.line_id == line_id)]

    def revoke(self, s, token_id):
        for r in self.rows:
            if r.id == token_id and r.tenant == s.tenant_id:
                r.revoked = True
                return r
        raise store.StoreNotFound("embed token not found")


@pytest.fixture
def env(monkeypatch):
    fake = FakeTokens()
    for n in ("create", "list_tokens", "revoke"):
        monkeypatch.setattr(et, n, getattr(fake, n))
    install_session(monkeypatch)
    c, who = make_client(embed.router)
    return c, who, fake


def test_token_create_list_revoke(env):
    c, _, _ = env
    r = c.post("/embed/tokens", json={"scope": "machine", "target_id": str(MACHINE), "allowed_origins": ["https://x.test"],
                                      "label": "tab", "expires_in_days": 30})
    assert r.status_code == 201, r.text
    b = r.json()
    assert b["token"] == "emb_plain_secret" and b["embed_url"] == f"/embed/machine/{MACHINE}?t=emb_plain_secret"
    line = c.post("/embed/tokens", json={"scope": "line", "target_id": str(LINE)}).json()
    assert line["embed_path"] == f"/embed/line/{LINE}"
    assert len(c.get("/embed/tokens").json()["items"]) == 2
    assert [t["scope"] for t in c.get("/embed/tokens", params={"line_id": str(LINE)}).json()["items"]] == ["line"]
    assert c.get("/embed/tokens", params={"machine_id": str(MACHINE)}).json()["items"][0]["id"] == b["id"]
    assert c.post(f"/embed/tokens/{b['id']}/revoke").json()["revoked"] is True


def test_token_errors_and_isolation(env):
    c, who, _ = env
    b = c.post("/embed/tokens", json={"scope": "machine", "target_id": str(MACHINE)}).json()
    assert c.post("/embed/tokens", json={"scope": "plant", "target_id": str(MACHINE)}).status_code == 422
    assert c.post("/embed/tokens", json={"scope": "machine", "target_id": str(MACHINE), "expires_in_days": 0}).status_code == 422
    assert c.post("/embed/tokens", json={"scope": "machine", "target_id": str(MACHINE), "expires_in_days": 731}).status_code == 422
    assert c.post(f"/embed/tokens/{uuid4()}/revoke").status_code == 404
    who.current = principal(tenant=TENANT_B, user=USER_B)
    assert c.get("/embed/tokens").json()["items"] == []
    assert c.post(f"/embed/tokens/{b['id']}/revoke").status_code == 404
    who.current = principal(scopes=frozenset({"plant:read"}))
    assert c.post("/embed/tokens", json={"scope": "machine", "target_id": str(MACHINE)}).status_code == 403
    assert c.post(f"/embed/tokens/{b['id']}/revoke").status_code == 403
    who.current = principal(scopes=frozenset({"ingest:write"}))
    assert c.get("/embed/tokens").status_code == 403


def test_rate_limit_is_429(env, monkeypatch):
    c, _, _ = env
    embed.get_embed_settings.cache_clear()
    embed._bucket.cache_clear()
    monkeypatch.setenv("EMBED_VIEW_PER_MIN", "1")
    c.app.dependency_overrides[embed.get_embed_backend] = lambda: N(resolve=lambda t: None)
    assert c.get("/embed/frame-policy", headers={"X-Embed-Token": "tok"}).status_code == 401
    r = c.get("/embed/frame-policy", headers={"X-Embed-Token": "tok"})
    assert r.status_code == 429 and "Retry-After" in r.headers
    assert c.get("/embed/frame-policy").status_code == 401
    embed.get_embed_settings.cache_clear()
    embed._bucket.cache_clear()


# ---- panel builder and rung ---------------------------------------------------------------------------------------

def fault(code="F1", i=0):
    return N(id=uuid4(), title=f"Fault {i}", severity=1, fault_code=code, started_at=NOW)


def card(faults):
    m = N(id=MACHINE, name="Robot", line_id=LINE, line_name="Line", plant_name="Plant")
    return N(machine=m, open_faults=faults, fixes=[N(source="incident", id=uuid4(), title="t", fix="f", fault_code="F1", done_at=NOW)],
             spares=[N(catalog_number="A", raw_catalog_number="a", installed=1, on_shelf=2, locations=[("Main", "B1"), ("Aux", None)])],
             sops=[N(id=uuid4(), title="SOP", kind="troubleshoot", fault_code="F1")])


def test_build_machine_panel_adds_meaning_and_rung(monkeypatch):
    faults = [fault("F1", 0), fault(None, 1), fault("F3", 2), fault("F4", 3), fault("F5", 4)]
    monkeypatch.setattr(machine_tags, "card", lambda s, m: card(faults))

    def lookup(s, m, code):
        if code == "F3":
            raise RuntimeError("no library")
        return [N(meaning="Overload", remedy="Reset", page=3, quote="q" * 500, document_filename="Man.pdf")] if code == "F1" else []

    monkeypatch.setattr(fault_codes, "lookup", lookup)
    rung = embed.EmbedRungOut(citation="P/R rung 1", program="P", routine="R", number=1, text="XIC(A)")
    monkeypatch.setattr(embed, "_rung", lambda s, m, t, code: rung)
    panel = embed.build_machine_panel(N(), MACHINE, "t")
    f = panel["open_faults"]
    assert f[0].meaning == "Overload" and f[0].manual == "Man.pdf" and len(f[0].quote) == 400 and f[0].rung == rung
    assert f[1].rung is None and f[2].meaning is None and f[2].rung == rung
    assert f[3].rung is None and f[4].rung is None                    # only the first MAX_RUNG_FAULTS look for a rung
    assert panel["spares"][0].locations == ["Main · bin B1", "Aux"]
    assert panel["machine"].line_name == "Line" and panel["fixes"] and panel["sops"]


def test_rung_found_missing_and_failing(monkeypatch):
    setter = N(citation="P/R rung 2", program="P", routine="R", number=2, comment=None, text="x" * 900)
    ctx = N(index=None, alarm_map={}, fault_text=None, formats=set())
    monkeypatch.setattr(fault_trace, "load_trace_context", lambda s, m, t, code: ctx)
    from rules import fault_trace as ft
    monkeypatch.setattr(ft, "build_fault_trace", lambda *a, **k: N(setters=[setter]))
    out = embed._rung(N(), MACHINE, "t", "F1")
    assert out.number == 2 and len(out.text) == 500
    monkeypatch.setattr(ft, "build_fault_trace", lambda *a, **k: N(setters=[]))
    assert embed._rung(N(), MACHINE, "t", "F1") is None

    def boom(*a, **k):
        raise RuntimeError("no program")

    monkeypatch.setattr(fault_trace, "load_trace_context", boom)
    assert embed._rung(N(), MACHINE, "t", "F1") is None


# ---- DbEmbedBackend ------------------------------------------------------------------------------------------------

def test_db_backend_resolve_panel_line_and_scan(monkeypatch):
    calls = []

    @contextmanager
    def sess(engine, *a):
        calls.append(a)
        yield N(tag="s")

    monkeypatch.setattr(store, "service_session", sess)
    monkeypatch.setattr(store, "tenant_session", sess)
    monkeypatch.setattr(embed, "get_engine", lambda: object())
    grant = N(tenant_id=uuid4(), user_id=uuid4())
    scope = {"ok": True}
    monkeypatch.setattr(et, "resolve", lambda s, token: grant if token == "good" else None)
    monkeypatch.setattr(et, "in_scope", lambda s, g, m: scope["ok"])
    monkeypatch.setattr(et, "line_board", lambda s, line_id: N(line_id=line_id))
    monkeypatch.setattr(embed, "build_machine_panel", lambda s, m, t: {"built": t})
    found = N(machine_id=MACHINE, machine_name="Robot")

    def resolve_label(s, tok):
        if tok == "nope":
            raise store.StoreNotFound("label")
        return found

    monkeypatch.setattr(machine_tags, "resolve", resolve_label)
    b = embed.get_embed_backend()
    assert isinstance(b, embed.DbEmbedBackend)
    assert b.resolve("good") is grant and b.resolve("bad") is None
    assert b.machine_panel(grant, MACHINE) == {"built": str(grant.tenant_id)}
    assert b.line_panel(grant, LINE).line_id == LINE
    assert b.scan(grant, "tag") is found and b.scan(grant, "nope") is None
    scope["ok"] = False
    assert b.machine_panel(grant, MACHINE) is None and b.scan(grant, "tag") is None


def test_settings_default_and_cache():
    embed.get_embed_settings.cache_clear()
    assert embed.get_embed_settings().EMBED_VIEW_PER_MIN > 0
    embed.get_embed_settings.cache_clear()
