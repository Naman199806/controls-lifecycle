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
ROW_TEXT = "PMP-0042 | AIR COMPRESSOR ATLAS GA37 | Utilities"
MANUAL_QUOTE = "2   1756-IB16   Digital input module 16 pt   2   Rockwell"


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

    def _pending(self, s, kinds):
        return [x for t, x in self.rows.values() if t == s.tenant_id and x.status == "proposed"
                and (kinds is None or (x.source_kind, x.target_table) in kinds)]

    def list_pending(self, s, cursor=None, limit=None, only=None, kinds=None):
        """Same contract as the store: a cursor carries the kinds it was issued for."""
        kinds = [only] if only is not None else kinds
        name = ",".join(sorted(f"{a}/{b}" for a, b in kinds)) if kinds is not None else "*"
        items = self._pending(s, kinds)
        start = 0
        if cursor:
            got_name, _, pos = cursor.rpartition("@")
            if got_name != name:
                raise store.StoreInvalidCursor("invalid pagination cursor")
            start = int(pos)
        limit = limit or 50
        nxt = f"{name}@{start + limit}" if start + limit < len(items) else None
        return store.Page(items=items[start:start + limit], next_cursor=nxt)

    def count_pending(self, s, kinds):
        out = {}
        for x in self._pending(s, list(kinds)):
            out[(x.source_kind, x.target_table)] = out.get((x.source_kind, x.target_table), 0) + 1
        return out

    def add_asset(self, tenant, *, machine_id=None, row_text=ROW_TEXT, **payload):
        p = {"kind": "asset_normalize", "machine_id": str(machine_id or uuid4()), "import_id": str(uuid4()),
             "external_id": "PMP-0042", "status": "proposed", "manufacturer": "Atlas Copco", "model": "GA 37",
             "category": "compressor", "confidence": 0.82, "notes": "maker named in the description",
             "warnings": []}
        p.update(payload)
        ev = [Evidence(uuid4(), "text_span", {"file": "assets.csv", "row": 12, "external_id": "PMP-0042"},
                       row_text)] if row_text is not None else []
        return self._put(tenant, "asset_register", "machine", p, ev, model="fake")

    def add_manual(self, tenant, *, machine_id=None, quote=MANUAL_QUOTE, **payload):
        p = {"machine_id": str(machine_id or uuid4()), "origin": "ai", "part_number": "1756-IB16",
             "catalog_number": "1756-IB16", "series": None, "description": "Digital input module 16 pt",
             "quantity": 2, "manufacturer": "Rockwell Automation", "page": 2, "line": 4}
        p.update(payload)
        ev = [Evidence(uuid4(), "text_span", {"document_id": str(uuid4()), "page": p.get("page"), "line": 4},
                       quote)] if quote is not None else []
        return self._put(tenant, "manual_pdf", "machine_spare_part", p, ev, model="fake")

    def _put(self, tenant, source_kind, target_table, payload, evidence, model=None):
        x = Extraction(id=uuid4(), source_kind=source_kind, source_document_id=None, target_table=target_table,
                       target_id=None, payload=payload, confidence=Decimal("0.8"), model=model, status="proposed",
                       reviewed_by=None, reviewed_at=None, created_at=datetime.now(timezone.utc), evidence=evidence)
        self.rows[x.id] = (tenant, x)
        return x


class FakeAssets:
    """store.assets.accept_proposal on the fake extractions: applies values to an in-memory machine."""

    def __init__(self, ex: FakeExtractions):
        self.ex = ex
        self.machines: dict[str, dict] = {}
        self.calls: list[dict] = []

    def accept_proposal(self, s, extraction_id, reviewer, *, manufacturer=None, model=None, category=None):
        from parser.assets import MACHINE_CATEGORIES
        from store.errors import StoreInvalidInput

        x = self.ex.get(s, extraction_id)
        if (x.source_kind, x.target_table) != ("asset_register", "machine"):
            raise StoreInvalidTransition("not an asset proposal")
        if x.status != "proposed":
            raise StoreInvalidTransition(f"extraction {extraction_id} is {x.status}, not proposed")
        cat = (category if category is not None else x.payload.get("category")) or "other"
        if cat not in MACHINE_CATEGORIES:
            raise StoreInvalidInput(f"unknown category {cat!r}")
        mid = x.payload["machine_id"]
        m = self.machines.setdefault(mid, {"id": mid, "oem": None, "model": None, "category": "other"})
        m["oem"] = (manufacturer if manufacturer is not None else x.payload.get("manufacturer")) or m["oem"]
        m["model"] = (model if model is not None else x.payload.get("model")) or m["model"]
        if cat != "other":
            m["category"] = cat
        self.calls.append({"id": str(extraction_id), "reviewer": str(reviewer), "manufacturer": manufacturer,
                           "model": model, "category": category})
        done = self.ex.confirm(s, extraction_id, reviewer, target_id=UUID(mid))
        return SimpleNamespace(**m), done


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
    assets = FakeAssets(ex)
    monkeypatch.setattr(store, "extractions", ex)
    monkeypatch.setattr(store, "catalog", cat)
    monkeypatch.setattr(store, "assets", assets)

    @contextmanager
    def fake_service_session(engine):
        s = FakeService()
        yield s  # an exception skips the commit below
        for kind, row in s.pending:
            (cat.lifecycle if kind == "lifecycle" else cat.links).append(row)

    monkeypatch.setattr(store, "service_session", fake_service_session)
    client, who = make_client(review_routes.router)
    who.current = principal(scopes=SCOPES)
    return SimpleNamespace(client=client, who=who, ex=ex, cat=cat, assets=assets)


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


# ---- one queue for every kind of proposal (brief 69) --------------------------------------

def _seed_all(api, tenant=TENANT_A):
    return SimpleNamespace(life=api.ex.add(tenant), asset=api.ex.add_asset(tenant), manual=api.ex.add_manual(tenant),
                           other=api.ex.add(tenant, source_kind="nameplate_photo", target_table="device"))


def test_pending_all_kinds_with_kind_field_and_counts(api):
    seeded = _seed_all(api)
    api.ex.add_manual(TENANT_A)
    body = api.client.get("/review/pending").json()
    kinds = {i["id"]: i["kind"] for i in body["items"]}
    assert sorted(kinds.values()) == ["asset", "lifecycle", "manual_part", "manual_part"]
    assert (kinds[str(seeded.life.id)], kinds[str(seeded.asset.id)], kinds[str(seeded.manual.id)]) == (
        "lifecycle", "asset", "manual_part")
    assert str(seeded.other.id) not in kinds          # not reviewable here
    assert body["counts"] == {"all": 4, "lifecycle": 1, "asset": 1, "manual_part": 2, "fault_code": 0}
    assert api.client.get("/review/pending", params={"kind": "all"}).json()["counts"] == body["counts"]


@pytest.mark.parametrize("kind,attr", [("lifecycle", "life"), ("asset", "asset"), ("manual_part", "manual")])
def test_pending_filters_by_kind(api, kind, attr):
    seeded = _seed_all(api)
    body = api.client.get("/review/pending", params={"kind": kind}).json()
    assert [i["id"] for i in body["items"]] == [str(getattr(seeded, attr).id)]
    assert body["items"][0]["kind"] == kind
    assert body["counts"]["all"] == 3                 # counts are for every chip, whatever the filter


def test_unknown_kind_filter_is_422(api):
    assert api.client.get("/review/pending", params={"kind": "nameplate"}).status_code == 422


def test_pagination_is_per_kind(api):
    for _ in range(3):
        api.ex.add_asset(TENANT_A)
        api.ex.add(TENANT_A)
    first = api.client.get("/review/pending", params={"kind": "asset", "limit": 2}).json()
    assert [i["kind"] for i in first["items"]] == ["asset", "asset"] and first["next_cursor"]
    second = api.client.get("/review/pending", params={"kind": "asset", "limit": 2,
                                                       "cursor": first["next_cursor"]}).json()
    assert [i["kind"] for i in second["items"]] == ["asset"] and second["next_cursor"] is None
    # A cursor only continues the list it came from.
    r = api.client.get("/review/pending", params={"kind": "lifecycle", "cursor": first["next_cursor"]})
    assert r.status_code == 400 and r.json()["error"]["code"] == "STORE_INVALID_CURSOR"


def test_items_carry_trust_label_and_verification(api):
    seeded = _seed_all(api)
    rule = api.ex.add_manual(TENANT_A, origin="rule")
    items = {i["id"]: i for i in api.client.get("/review/pending").json()["items"]}
    for x in (seeded.life, seeded.asset, seeded.manual):
        item = items[str(x.id)]
        assert item["label"] == "AI suggestion · needs review" and item["origin"] == "ai"
        assert item["verified"] is True and item["reasons"] == [] and item["missing_fields"] == []
    assert items[str(rule.id)]["origin"] == "rule"
    assert items[str(rule.id)]["label"] == "Read from parts table · needs review"


# -- asset proposals

def test_confirm_asset_applies_to_machine_through_store_accept(api):
    x = api.ex.add_asset(TENANT_A)
    r = api.client.post(f"/review/{x.id}/confirm")
    assert r.status_code == 200, r.text
    body = r.json()
    mid = x.payload["machine_id"]
    assert body["kind"] == "asset" and body["machine_id"] == mid and body["target_id"] == mid
    assert body["confirmed_by"] == USER_A and body["lifecycle_record_id"] is None
    assert body["item"]["status"] == "confirmed" and body["item"]["reviewed_by"] == USER_A
    assert body["item"]["reviewed_at"]
    assert api.assets.machines[mid] == {"id": mid, "oem": "Atlas Copco", "model": "GA 37", "category": "compressor"}
    assert api.assets.calls[0]["reviewer"] == USER_A
    assert api.cat.lifecycle == []                    # nothing reaches the lifecycle catalog
    assert api.client.get("/review/pending").json()["counts"]["asset"] == 0


def test_confirm_asset_with_corrections(api):
    x = api.ex.add_asset(TENANT_A, manufacturer=None)
    r = api.client.post(f"/review/{x.id}/confirm", json={"manufacturer": "Atlas Copco", "category": "compressor"})
    assert r.status_code == 200, r.text
    assert api.assets.calls[0]["manufacturer"] == "Atlas Copco"
    bad = api.ex.add_asset(TENANT_A)
    assert api.client.post(f"/review/{bad.id}/confirm", json={"category": "spaceship"}).status_code == 422
    assert api.ex.get(SimpleNamespace(tenant_id=TENANT_A), bad.id).status == "proposed"


@pytest.mark.parametrize("change,reason", [
    ({"row_text": None}, "row text"),
    ({"category": "spaceship"}, "category"),
    ({"status": "rejected"}, "status"),
])
def test_unverified_asset_cannot_be_confirmed(api, change, reason):
    x = api.ex.add_asset(TENANT_A, **change)
    item = api.client.get(f"/review/{x.id}").json()
    assert item["verified"] is False and any(reason in r for r in item["reasons"])
    r = api.client.post(f"/review/{x.id}/confirm")
    assert r.status_code == 409 and r.json()["error"]["code"] == "STORE_INVALID_TRANSITION"
    assert api.assets.calls == []
    assert api.client.post(f"/review/{x.id}/reject", json={"reason": "not ours"}).status_code == 200


def test_asset_missing_manufacturer_cannot_be_confirmed_as_is(api):
    x = api.ex.add_asset(TENANT_A, manufacturer=None)
    assert api.client.get(f"/review/{x.id}").json()["missing_fields"] == ["manufacturer"]
    r = api.client.post(f"/review/{x.id}/confirm")
    assert r.status_code == 409 and "missing required fields" in r.json()["error"]["message"]
    assert api.assets.calls == []


# -- manual part rows

def test_confirm_manual_part_records_catalog_part(api):
    x = api.ex.add_manual(TENANT_A)
    r = api.client.post(f"/review/{x.id}/confirm")
    assert r.status_code == 200, r.text
    body = r.json()
    part_id = api.cat.parts[("Rockwell Automation", "1756-IB16")]
    assert body["kind"] == "manual_part" and body["catalog_part_id"] == str(part_id)
    assert body["target_id"] == str(part_id) and body["machine_id"] == x.payload["machine_id"]
    assert body["item"]["status"] == "confirmed" and body["item"]["reviewed_by"] == USER_A
    assert body["confirmed_by"] == USER_A
    assert api.cat.lifecycle == [] and api.assets.calls == []


def test_manual_part_without_manufacturer_needs_one_named(api):
    x = api.ex.add_manual(TENANT_A, manufacturer=None)
    assert api.client.get(f"/review/{x.id}").json()["missing_fields"] == ["manufacturer"]
    r = api.client.post(f"/review/{x.id}/confirm")
    assert r.status_code == 409 and "manufacturer" in r.json()["error"]["message"]
    assert api.cat.parts == {}
    r = api.client.post(f"/review/{x.id}/confirm", json={"manufacturer": "Rockwell Automation"})
    assert r.status_code == 200, r.text
    assert ("Rockwell Automation", "1756-IB16") in api.cat.parts


@pytest.mark.parametrize("kw,reason", [
    ({"quote": "2   some other line"}, "quoted line"),
    ({"quote": None}, "quoted line"),
    ({"part_number": "?"}, "part number"),
    ({"page": None}, "page"),
])
def test_unverified_manual_part_cannot_be_confirmed(api, kw, reason):
    x = api.ex.add_manual(TENANT_A, **kw)
    item = api.client.get(f"/review/{x.id}").json()
    assert item["verified"] is False and any(reason in r for r in item["reasons"]), item["reasons"]
    r = api.client.post(f"/review/{x.id}/confirm")
    assert r.status_code == 409 and r.json()["error"]["code"] == "STORE_INVALID_TRANSITION"
    assert api.cat.parts == {}
    assert api.client.post(f"/review/{x.id}/reject", json={"reason": "bad row"}).json()["status"] == "rejected"


def test_lifecycle_confirm_takes_no_corrections(api):
    x = api.ex.add(TENANT_A)
    assert api.client.post(f"/review/{x.id}/confirm", json={"manufacturer": "Siemens"}).status_code == 422
    assert api.cat.lifecycle == []


def test_unknown_kind_confirm_is_409_with_a_clear_message(api):
    x = api.ex.add(TENANT_A, source_kind="nameplate_photo", target_table="device")
    r = api.client.post(f"/review/{x.id}/confirm")
    assert r.status_code == 409
    assert "nameplate_photo -> device" in r.json()["error"]["message"]
    assert api.client.get(f"/review/{x.id}").json()["kind"] == "other"
    assert api.client.post(f"/review/{x.id}/reject", json={"reason": "n/a"}).status_code == 200


@pytest.mark.parametrize("attr", ["asset", "manual"])
def test_reject_works_for_every_kind_and_records_reviewer(api, attr):
    x = getattr(_seed_all(api), attr)
    r = api.client.post(f"/review/{x.id}/reject", json={"reason": "wrong machine"})
    assert r.status_code == 200, r.text
    assert (r.json()["status"], r.json()["reviewed_by"], r.json()["review_reason"]) == (
        "rejected", USER_A, "wrong machine")
    assert r.json()["reviewed_at"]
    assert api.client.post(f"/review/{x.id}/confirm").status_code == 409


def test_tenant_isolation_for_asset_and_manual_proposals(api):
    seeded = _seed_all(api)
    api.who.current = principal(tenant=TENANT_B, user=USER_B, scopes=SCOPES)
    body = api.client.get("/review/pending").json()
    assert body["items"] == [] and body["counts"] == {"all": 0, "lifecycle": 0, "asset": 0, "manual_part": 0, "fault_code": 0}
    for x in (seeded.asset, seeded.manual):
        assert api.client.get(f"/review/{x.id}").status_code == 404
        assert api.client.post(f"/review/{x.id}/confirm").status_code == 404
        assert api.client.post(f"/review/{x.id}/reject", json={"reason": "no"}).status_code == 404
    assert api.assets.calls == [] and api.cat.parts == {}


FAULT_QUOTE = "E-104   Servo overcurrent   Check motor cable and drive fuse"


def _add_fault(ex, tenant, *, code="E-104", page=12, quote=FAULT_QUOTE, origin="rule"):
    p = {"machine_id": str(uuid4()), "origin": origin, "code": code, "code_key": code, "meaning": "Servo overcurrent",
         "causes": ["motor cable"], "remedy": "Check motor cable and drive fuse", "page": page, "line": 3,
         "line_end": 3}
    ev = [Evidence(uuid4(), "text_span", {"document_id": str(uuid4()), "page": page, "line": 3}, quote)] if quote else []
    return ex._put(tenant, "manual_pdf", "fault_code", p, ev)


def test_fault_code_proposals_are_listed_and_confirmed_through_the_fault_code_store(api, monkeypatch):
    x = _add_fault(api.ex, TENANT_A)
    bad = _add_fault(api.ex, TENANT_A, quote=None)
    page = api.client.get("/review/pending", params={"kind": "fault_code"}).json()
    assert page["counts"]["fault_code"] == 2
    item = next(i for i in page["items"] if i["id"] == str(x.id))
    assert item["kind"] == "fault_code" and item["origin"] == "rule"
    assert item["label"] == "Read from fault table · needs review" and item["verified"] is True
    calls = []

    def fake_confirm(s, extraction_id, reviewer):
        calls.append(extraction_id)
        api.ex.confirm(s, extraction_id, reviewer)
        return SimpleNamespace(id=uuid4())

    monkeypatch.setattr(store, "fault_codes", SimpleNamespace(confirm=fake_confirm))
    r = api.client.post(f"/review/{x.id}/confirm")
    assert r.status_code == 200, r.text
    assert r.json()["kind"] == "fault_code" and r.json()["item"]["status"] == "confirmed" and calls == [x.id]
    r = api.client.post(f"/review/{bad.id}/confirm")
    assert r.status_code == 409 and calls == [x.id]  # no quoted line: can only be rejected
