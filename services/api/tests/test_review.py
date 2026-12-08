"""Review queue routes against an in-memory store (tenant-scoped extractions + a fake shared catalog)."""
from __future__ import annotations

import dataclasses
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
import store
import store.catalog
from store import Evidence, Extraction, StoreInvalidTransition, StoreNotFound

from api.routes import review as review_routes
from v3_harness import TENANT_A, TENANT_B, USER_A, USER_B, install_fake_store, make_client, principal

SCOPES = frozenset({"review:read", "review:write"})
URL = "https://vendor.example/1756-L73"
QUOTE = "The 1756-L73 controller is discontinued."


class FakeExtractions:
    def __init__(self):
        self.rows: dict[UUID, tuple[str, Extraction]] = {}

    def add(self, tenant, *, verified=True, status="proposed", source_kind="web_page",
            target_table="lifecycle_record", **payload):
        p = {"catalog_number": "1756-L73", "manufacturer": "Rockwell Automation", "status": status,
             "lifecycle_status": "discontinued", "successor_catalog_numbers": ["1756-L83E"],
             "source_url": URL, "supporting_quote": QUOTE, "confidence": 0.9, "verified": verified,
             "reasons": [] if verified else ["supporting quote not found verbatim in source page"]}
        p.update(payload)
        x = Extraction(id=uuid4(), source_kind=source_kind, source_document_id=None, target_table=target_table,
                       target_id=None, payload=p, confidence=Decimal("0.9"), model="fake", status="proposed",
                       reviewed_by=None, reviewed_at=None, created_at=datetime.now(timezone.utc),
                       evidence=[Evidence(uuid4(), "text_span", {"url": URL}, QUOTE),
                                 Evidence(uuid4(), "url", {"url": URL}, None)])
        self.rows[x.id] = (tenant, x)
        return x

    def propose(self, s, *, source_kind, target_table, payload, confidence, model=None,
                source_document_id=None, evidence=()):
        """Same shape as store.extractions.propose (used by the e2e worker -> API flow)."""
        x = Extraction(id=uuid4(), source_kind=source_kind, source_document_id=source_document_id,
                       target_table=target_table, target_id=None, payload=dict(payload),
                       confidence=Decimal(str(confidence)), model=model, status="proposed", reviewed_by=None,
                       reviewed_at=None, created_at=datetime.now(timezone.utc),
                       evidence=[Evidence(uuid4(), e.kind, e.locator, e.excerpt) for e in evidence])
        self.rows[x.id] = (s.tenant_id, x)
        return x

    def get(self, s, id_):
        row = self.rows.get(UUID(str(id_)))
        if row is None or row[0] != s.tenant_id:
            raise StoreNotFound(f"extraction {id_} not found")
        return row[1]

    def _review(self, s, id_, reviewer, status, target_id=None, reason=None):
        x = self.get(s, id_)
        if x.status != "proposed":
            raise StoreInvalidTransition(f"extraction {id_} is {x.status}, not proposed")
        x = dataclasses.replace(x, status=status, reviewed_by=reviewer, reviewed_at=datetime.now(timezone.utc),
                                target_id=target_id or x.target_id, review_reason=reason)
        self.rows[x.id] = (s.tenant_id, x)
        return x

    def confirm(self, s, id_, reviewer, target_id=None):
        return self._review(s, id_, reviewer, "confirmed", target_id)

    def reject(self, s, id_, reviewer, reason=None):
        return self._review(s, id_, reviewer, "rejected", reason=reason)

    def list_pending(self, s, cursor=None, limit=None, only=None):
        items = [x for t, x in self.rows.values() if t == s.tenant_id and x.status == "proposed"
                 and (only is None or (x.source_kind, x.target_table) == only)]
        start = int(cursor or 0)
        limit = limit or 50
        nxt = str(start + limit) if start + limit < len(items) else None
        return store.Page(items=items[start:start + limit], next_cursor=nxt)


class FakeCatalog:
    """Records committed writes only: a service session that raises rolls its writes back."""

    def __init__(self):
        self.parts: dict[tuple[str, str], UUID] = {}
        self.lifecycle: list[SimpleNamespace] = []
        self.links: list[SimpleNamespace] = []

    def ensure_part(self, s, manufacturer, catalog_number):
        return self.parts.setdefault((manufacturer, catalog_number), uuid4())

    def record_lifecycle(self, s, *, manufacturer, catalog_number, status, source_url, **_):
        assert isinstance(s, FakeService), "catalog writes need a service session"
        rec = SimpleNamespace(id=uuid4(), catalog_part_id=self.ensure_part(s, manufacturer, catalog_number),
                              status=status, source_url=source_url)
        s.pending.append(("lifecycle", rec))
        return rec

    def link_successor(self, s, *, from_part_id, to_part_id, kind, source_url):
        link = SimpleNamespace(id=uuid4(), from_part_id=from_part_id, to_part_id=to_part_id, kind=kind,
                               source_url=source_url)
        s.pending.append(("link", link))
        return link


@dataclasses.dataclass
class FakeService:
    pending: list = dataclasses.field(default_factory=list)


@pytest.fixture
def api(monkeypatch):
    install_fake_store(monkeypatch)
    ex, cat = FakeExtractions(), FakeCatalog()
    monkeypatch.setattr(store, "extractions", ex)
    monkeypatch.setattr(store, "catalog", cat)

    @contextmanager
    def fake_service_session(engine):
        s = FakeService()
        yield s  # an exception skips the commit below
        for kind, row in s.pending:
            (cat.lifecycle if kind == "lifecycle" else cat.links).append(row)

    monkeypatch.setattr(store, "service_session", fake_service_session)
    client, who = make_client(review_routes.router)
    who.current = principal(scopes=SCOPES)
    return SimpleNamespace(client=client, who=who, ex=ex, cat=cat)


def test_pending_lists_proposals_with_evidence(api):
    x = api.ex.add(TENANT_A)
    api.ex.add(TENANT_A, verified=False)
    r = api.client.get("/review/pending")
    assert r.status_code == 200
    items = r.json()["items"]
    assert len(items) == 2
    first = next(i for i in items if i["id"] == str(x.id))
    assert first["verified"] is True and first["source_kind"] == "web_page"
    assert [e["kind"] for e in first["evidence"]] == ["text_span", "url"]
    assert first["evidence"][0]["excerpt"] == QUOTE
    assert api.client.get(f"/review/{x.id}").json()["payload"]["lifecycle_status"] == "discontinued"


def test_pending_is_paginated(api):
    for _ in range(3):
        api.ex.add(TENANT_A)
    first = api.client.get("/review/pending", params={"limit": 2}).json()
    assert len(first["items"]) == 2 and first["next_cursor"]
    second = api.client.get("/review/pending", params={"limit": 2, "cursor": first["next_cursor"]}).json()
    assert len(second["items"]) == 1 and second["next_cursor"] is None
    assert api.client.get("/review/pending", params={"limit": 500}).status_code == 422


def test_confirm_writes_catalog_with_source_and_reviewer(api):
    x = api.ex.add(TENANT_A)
    r = api.client.post(f"/review/{x.id}/confirm")
    assert r.status_code == 200, r.text
    body = r.json()
    (rec,) = api.cat.lifecycle
    assert rec.status == "discontinued" and rec.source_url == URL
    assert body["lifecycle_record_id"] == str(rec.id) and body["source_url"] == URL
    assert body["confirmed_by"] == USER_A
    assert body["item"]["status"] == "confirmed" and body["item"]["reviewed_by"] == USER_A
    assert body["item"]["target_id"] == str(rec.id)
    (link,) = api.cat.links
    assert link.kind == "needs_migration" and link.source_url == URL
    assert link.to_part_id == api.cat.parts[("Rockwell Automation", "1756-L83E")]
    assert body["successor_link_ids"] == [str(link.id)]
    assert api.client.get("/review/pending").json()["items"] == []


def test_confirm_twice_is_conflict_and_writes_once(api):
    x = api.ex.add(TENANT_A)
    assert api.client.post(f"/review/{x.id}/confirm").status_code == 200
    r = api.client.post(f"/review/{x.id}/confirm")
    assert r.status_code == 409 and r.json()["error"]["code"] == "STORE_INVALID_TRANSITION"
    assert len(api.cat.lifecycle) == 1


def test_reject_keeps_reason_and_never_reaches_catalog(api):
    x = api.ex.add(TENANT_A)
    r = api.client.post(f"/review/{x.id}/reject", json={"reason": "wrong part family"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "rejected" and r.json()["review_reason"] == "wrong part family"
    assert r.json()["reviewed_by"] == USER_A
    assert api.client.post(f"/review/{x.id}/confirm").status_code == 409
    assert api.cat.lifecycle == [] and api.cat.links == []


@pytest.mark.parametrize("body", [{}, {"reason": ""}, {"reason": "x" * 1001}])
def test_reject_requires_reason(api, body):
    x = api.ex.add(TENANT_A)
    assert api.client.post(f"/review/{x.id}/reject", json=body).status_code == 422


def test_unverified_proposal_cannot_be_confirmed(api):
    x = api.ex.add(TENANT_A, verified=False, status="rejected")
    r = api.client.post(f"/review/{x.id}/confirm")
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "STORE_INVALID_TRANSITION"
    assert api.cat.lifecycle == [] and api.ex.get(SimpleNamespace(tenant_id=TENANT_A), x.id).status == "proposed"
    # ...but it can still be rejected, which clears it from the queue.
    assert api.client.post(f"/review/{x.id}/reject", json={"reason": "unverified"}).status_code == 200


@pytest.mark.parametrize("change", [
    {"source_url": None}, {"lifecycle_status": None}, {"verified": True, "status": "rejected"},
])
def test_incomplete_or_inconsistent_payload_cannot_be_confirmed(api, change):
    x = api.ex.add(TENANT_A, **change)
    assert api.client.post(f"/review/{x.id}/confirm").status_code == 409
    assert api.cat.lifecycle == []


def test_non_lifecycle_proposal_cannot_be_confirmed_here(api):
    x = api.ex.add(TENANT_A, source_kind="nameplate_photo", target_table="device")
    assert api.client.post(f"/review/{x.id}/confirm").status_code == 409


def test_failed_tenant_confirm_rolls_back_catalog_write(api, monkeypatch):
    x = api.ex.add(TENANT_A)

    def racing_confirm(s, id_, reviewer, target_id=None):  # someone rejected it in between
        raise StoreInvalidTransition("extraction is rejected, not proposed")

    monkeypatch.setattr(api.ex, "confirm", racing_confirm)
    assert api.client.post(f"/review/{x.id}/confirm").status_code == 409
    assert api.cat.lifecycle == [] and api.cat.links == []


def test_tenant_isolation_of_the_queue(api):
    x = api.ex.add(TENANT_A)
    api.who.current = principal(tenant=TENANT_B, user=USER_B, scopes=SCOPES)
    assert api.client.get("/review/pending").json()["items"] == []
    assert api.client.get(f"/review/{x.id}").status_code == 404
    assert api.client.post(f"/review/{x.id}/confirm").status_code == 404
    assert api.client.post(f"/review/{x.id}/reject", json={"reason": "no"}).status_code == 404
    assert api.cat.lifecycle == []
    api.who.current = principal(scopes=SCOPES)
    assert api.client.get(f"/review/{x.id}").json()["status"] == "proposed"


def test_ownerless_api_key_is_forbidden(api):
    from api.core.auth import Principal

    x = api.ex.add(TENANT_A)
    api.who.current = Principal(kind="service", user_id=None, tenant_id=TENANT_A, scopes=SCOPES)
    assert api.client.post(f"/review/{x.id}/confirm").status_code == 403
    assert api.cat.lifecycle == []


def test_bad_id_is_422(api):
    assert api.client.get("/review/not-a-uuid").status_code == 422


def test_routes_require_review_scopes():
    want = {("GET", "/review/pending"): "review:read", ("GET", "/review/{extraction_id}"): "review:read",
            ("POST", "/review/{extraction_id}/confirm"): "review:write",
            ("POST", "/review/{extraction_id}/reject"): "review:write"}
    got = {}
    for route in review_routes.router.routes:
        dep = next(d for d in route.dependant.dependencies if d.name == "principal")
        scope = next(c.cell_contents for c in (dep.call.__closure__ or ())
                     if isinstance(c.cell_contents, str) and ":" in c.cell_contents)
        got[(next(iter(route.methods)), route.path)] = scope
    assert got == want
