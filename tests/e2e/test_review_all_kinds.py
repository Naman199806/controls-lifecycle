"""E2E (brief 69): one review queue for every kind of proposal.

Lifecycle facts (web research), asset normalisations (asset register import) and manual part rows
(OEM manuals) wait in /review. A person filters by kind, sees each kind's evidence, and confirms through
that kind's deterministic path; reject works for all. Unverified or incomplete proposals cannot be
confirmed; tenants never see each other's queue.

Scenario 1 runs everywhere on the in-memory store fakes. Scenario 2 runs against real Postgres with RLS
(STORE_TEST_DATABASE_URL or a pgvector testcontainer) and skips without either.
"""
from __future__ import annotations

import sys
import uuid
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))

from test_review_flow import _tenant, engine  # noqa: E402,F401  (module-scoped real-Postgres fixture)

LIFE_URL = "https://vendor.example/lifecycle/1756-L73"
LIFE_QUOTE = "The 1756-L73 controller is discontinued as of 2023-01-01."
MANUAL_QUOTE = "2   1756-IB16   Digital input module 16 pt   2   Rockwell"
REGISTER = (b"ASSETNUM,DESCRIPTION,MANUFACTURER,MODELNUM,SERIALNUM,LOCATION,PARENT,PRIORITY,INSTALLDATE,"
            b"ASSETTYPE,SITEID\n"
            b"CMP-001,Air compressor 1,Atlas Copco,GA37,S1,UTIL-AIR,,4,2015-03-01,Compressor,BEDFORD\n"
            b"CMP-002,ATLAS GA37 COMP #2,,,S2,UTIL-AIR,,3,2016-05-12,,BEDFORD\n"
            b"CMP-003,SPARE COMP UNKNOWN,,,S3,UTIL-AIR,,3,2016-05-12,,BEDFORD\n")


def _ids(items):
    return {i["kind"]: i["id"] for i in items}


# --------------------------------------------------------------------------- scenario 1: in-memory


def test_unified_review_in_memory(monkeypatch):
    import store
    from test_review import SCOPES, FakeAssets, FakeCatalog, FakeExtractions, FakeService
    from v3_harness import TENANT_A, TENANT_B, USER_A, USER_B, install_fake_store, make_client, principal

    from api.routes import review

    install_fake_store(monkeypatch)
    ex, cat = FakeExtractions(), FakeCatalog()
    assets = FakeAssets(ex)
    monkeypatch.setattr(store, "extractions", ex)
    monkeypatch.setattr(store, "catalog", cat)
    monkeypatch.setattr(store, "assets", assets)

    @contextmanager
    def svc(engine):
        s = FakeService()
        yield s
        for kind, row in s.pending:
            (cat.lifecycle if kind == "lifecycle" else cat.links).append(row)

    monkeypatch.setattr(store, "service_session", svc)
    client, who = make_client(review.router)
    who.current = principal(scopes=SCOPES)

    life, asset, manual = ex.add(TENANT_A), ex.add_asset(TENANT_A), ex.add_manual(TENANT_A, manufacturer=None)
    bad_manual = ex.add_manual(TENANT_A, quote="3   a line that names another part")
    page = client.get("/review/pending").json()
    assert page["counts"] == {"all": 4, "lifecycle": 1, "asset": 1, "manual_part": 2, "fault_code": 0}
    assert {i["label"] for i in page["items"]} == {"AI suggestion · needs review"}
    assert [i["id"] for i in client.get("/review/pending", params={"kind": "asset"}).json()["items"]] == [
        str(asset.id)]

    # Each kind carries its own evidence: source quote + URL, register row text, manual page + line.
    items = {i["id"]: i for i in page["items"]}
    assert items[str(life.id)]["payload"]["source_url"]
    assert "ATLAS GA37" in items[str(asset.id)]["evidence"][0]["excerpt"]
    assert items[str(manual.id)]["evidence"][0]["locator"]["page"] == 2
    assert items[str(manual.id)]["missing_fields"] == ["manufacturer"]
    assert items[str(bad_manual.id)]["verified"] is False

    who.current = principal(tenant=TENANT_B, user=USER_B, scopes=SCOPES)
    assert client.get("/review/pending").json()["counts"]["all"] == 0
    assert client.post(f"/review/{asset.id}/confirm").status_code == 404

    who.current = principal(scopes=SCOPES)
    assert client.post(f"/review/{bad_manual.id}/confirm").status_code == 409
    assert client.post(f"/review/{manual.id}/confirm").status_code == 409            # no manufacturer named
    assert client.post(f"/review/{bad_manual.id}/reject", json={"reason": "quote is another part"}).status_code == 200
    for x, body in ((life, None), (asset, None), (manual, {"manufacturer": "Rockwell Automation"})):
        r = client.post(f"/review/{x.id}/confirm", json=body)
        assert r.status_code == 200, r.text
        assert r.json()["confirmed_by"] == USER_A and r.json()["item"]["reviewed_at"]
    assert [x.status for x in cat.lifecycle] == ["discontinued"]
    assert assets.machines[asset.payload["machine_id"]]["oem"] == "Atlas Copco"
    assert ("Rockwell Automation", "1756-IB16") in cat.parts
    assert client.get("/review/pending").json() == {
        "items": [], "next_cursor": None, "counts": {"all": 0, "lifecycle": 0, "asset": 0, "manual_part": 0, "fault_code": 0}}


# --------------------------------------------------------------------------- scenario 2: real Postgres


def _seed(engine, tenant, user):
    """Proposals of every kind, written by the same store functions the producers use."""
    import store.manual_parts  # noqa: F401
    from parser.assets import import_assets
    from store import EvidenceIn, assets, documents, extractions, tenant_session

    with tenant_session(engine, tenant, user) as s:
        saved = assets.save_import(s, "register.csv", import_assets(REGISTER))
        todo = {n.external_id: n for n in saved.needs_ai}
        assets.record_proposals(s, saved.import_.id, [
            assets.ProposalIn(machine_id=todo["CMP-002"].machine_id, external_id="CMP-002",
                              source_row=todo["CMP-002"].source_row, confidence=0.85, evidence=todo["CMP-002"].text,
                              payload={"manufacturer": "Atlas Copco", "model": "GA37", "category": "compressor",
                                       "confidence": 0.85, "notes": None, "warnings": []}),
            assets.ProposalIn(machine_id=todo["CMP-003"].machine_id, external_id="CMP-003",
                              source_row=todo["CMP-003"].source_row, confidence=0.3, evidence=todo["CMP-003"].text,
                              payload={"manufacturer": None, "model": None, "category": "compressor",
                                       "confidence": 0.3, "notes": None, "warnings": []}),
        ], model="fake-1", ai_status="done")
        machine_id = todo["CMP-002"].machine_id
        doc = documents.create(s, "manual", "ga37.pdf", uuid.uuid4().hex * 2, 1234, f"ref-{uuid.uuid4().hex}")
        manual = extractions.propose(
            s, source_kind="manual_pdf", target_table="machine_spare_part", source_document_id=doc.id,
            payload={"machine_id": str(machine_id), "origin": "rule", "part_number": "1756-IB16",
                     "catalog_number": "1756-IB16", "series": None, "description": "Digital input module",
                     "quantity": 2, "manufacturer": "Rockwell Automation", "page": 2, "line": 4},
            confidence=0.95, evidence=[EvidenceIn("text_span", {"document_id": str(doc.id), "page": 2, "line": 4},
                                                  MANUAL_QUOTE)])
        life = extractions.propose(
            s, source_kind="web_page", target_table="lifecycle_record",
            payload={"manufacturer": "Rockwell Automation", "catalog_number": "1756-L73", "status": "proposed",
                     "lifecycle_status": "discontinued", "successor_catalog_numbers": [], "source_url": LIFE_URL,
                     "supporting_quote": LIFE_QUOTE, "confidence": 0.9, "verified": True, "reasons": []},
            confidence=0.9, model="fake-1",
            evidence=[EvidenceIn("text_span", {"url": LIFE_URL}, LIFE_QUOTE), EvidenceIn("url", {"url": LIFE_URL})])
    return machine_id, manual.id, life.id


def test_unified_review_real_postgres(engine, monkeypatch):  # noqa: F811
    from sqlalchemy import text
    from test_review import SCOPES
    from v3_harness import make_client, principal

    from api.routes import review

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    (ta, ua), (tb, ub) = _tenant(engine, "Unified A"), _tenant(engine, "Unified B")
    machine_id, manual_id, life_id = _seed(engine, ta, ua)
    _seed(engine, tb, ub)
    client, who = make_client(review.router)
    who.current = principal(tenant=ta, user=ua, scopes=SCOPES)

    page = client.get("/review/pending").json()
    assert page["counts"] == {"all": 4, "lifecycle": 1, "asset": 2, "manual_part": 1, "fault_code": 0}
    assets_ = client.get("/review/pending", params={"kind": "asset", "limit": 1}).json()
    assert len(assets_["items"]) == 1 and assets_["next_cursor"]
    rest = client.get("/review/pending", params={"kind": "asset", "limit": 1, "cursor": assets_["next_cursor"]})
    assert [i["kind"] for i in rest.json()["items"]] == ["asset"] and rest.json()["next_cursor"] is None
    asset_items = {i["payload"]["external_id"]: i for i in assets_["items"] + rest.json()["items"]}
    good, incomplete = asset_items["CMP-002"], asset_items["CMP-003"]
    assert "ATLAS GA37 COMP #2" in good["evidence"][0]["excerpt"]
    assert incomplete["missing_fields"] == ["manufacturer"]
    assert client.get("/review/pending", params={"kind": "lifecycle",
                                                 "cursor": assets_["next_cursor"]}).status_code == 400

    # Tenant B sees only its own four proposals and cannot act on A's.
    who.current = principal(tenant=tb, user=ub, scopes=SCOPES)
    theirs = client.get("/review/pending").json()
    assert theirs["counts"]["all"] == 4 and not {i["id"] for i in theirs["items"]} & {i["id"] for i in page["items"]}
    assert client.post(f"/review/{good['id']}/confirm").status_code == 404

    who.current = principal(tenant=ta, user=ua, scopes=SCOPES)
    assert client.post(f"/review/{incomplete['id']}/confirm").status_code == 409
    assert client.post(f"/review/{incomplete['id']}/reject", json={"reason": "spare, not ours"}).status_code == 200
    for xid in (good["id"], manual_id, life_id):
        r = client.post(f"/review/{xid}/confirm")
        assert r.status_code == 200, r.text
    assert client.get("/review/pending").json()["counts"]["all"] == 0

    with engine.begin() as conn:
        m = conn.execute(text("select oem, model, category from machine where id = :i"), {"i": machine_id}).one()
        assert tuple(m) == ("Atlas Copco", "GA37", "compressor")
        got = {r.id: r for r in conn.execute(text(
            "select id, status, reviewed_by, reviewed_at, target_id from extraction where id = any(:ids)"),
            {"ids": [uuid.UUID(good["id"]), manual_id, life_id, uuid.UUID(incomplete["id"])]})}
        assert {r.status for r in got.values()} == {"confirmed", "rejected"}
        assert all(str(r.reviewed_by) == ua and r.reviewed_at for r in got.values())
        assert str(got[uuid.UUID(good["id"])].target_id) == str(machine_id)
        part = conn.execute(text("select m.name, cp.catalog_number from catalog_part cp join manufacturer m "
                                 "on m.id = cp.manufacturer_id where cp.id = :i"),
                            {"i": got[manual_id].target_id}).one()
        assert tuple(part) == ("Rockwell Automation", "1756-IB16")
        rec = conn.execute(text("select status, source_url from lifecycle_record where id = :i"),
                           {"i": got[life_id].target_id}).one()
        assert tuple(rec) == ("discontinued", LIFE_URL)
    # Tenant B's queue is untouched by A's decisions.
    who.current = principal(tenant=tb, user=ub, scopes=SCOPES)
    assert client.get("/review/pending").json()["counts"]["all"] == 4
