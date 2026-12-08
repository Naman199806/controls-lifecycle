"""Partner sync job (brief 114) over the real store and Postgres (RLS on), fake partner servers, no network.

Set STORE_TEST_DATABASE_URL to a throwaway database (see packages/store/tests/conftest.py).
"""
from __future__ import annotations

import importlib.util
import logging
import os
import uuid
from pathlib import Path

import pytest
from sqlalchemy import text

URL = os.environ.get("STORE_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="STORE_TEST_DATABASE_URL not set")

ROOT = Path(__file__).resolve().parents[3]
PFIX = ROOT / "packages" / "parser" / "tests" / "fixtures"
V1 = (PFIX / "plc_change_v1.L5X").read_bytes()
V2 = (PFIX / "plc_change_v2.L5X").read_bytes()


def _store_conftest():
    spec = importlib.util.spec_from_file_location("store_conftest", ROOT / "packages" / "store" / "tests" / "conftest.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def engine():
    import store

    c = _store_conftest()
    eng = store.make_engine(c._psycopg_url(URL))
    with eng.begin() as conn:
        raw = conn.connection.driver_connection
        if raw.execute("select to_regclass('public.partner_connection')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute(c.SUPABASE_SHIM)
                for f in sorted(c.MIGRATIONS.glob("0*_*.sql")):
                    raw.execute(f.read_text(encoding="utf-8"))
            else:
                raw.execute((c.MIGRATIONS / "0046_partner_links.sql").read_text(encoding="utf-8"))
            raw.execute(c.GRANTS)
    yield eng
    eng.dispose()


class MemDocs:
    def __init__(self):
        self.blobs: dict[tuple[str, str], bytes] = {}

    def put(self, ref, tenant, data):
        self.blobs[(str(tenant), ref)] = data

    def get(self, ref, tenant):
        return self.blobs[(str(tenant), ref)]


@pytest.fixture
def tenant(engine):
    uid = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        tid = conn.execute(text("insert into tenant (name) values ('Partner Co') returning id")).scalar_one()
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                     {"t": tid, "u": uid})
    return tid, uid


def _session(engine, tenant):
    import store
    return store.tenant_session(engine, *tenant)


def _machine(engine, tenant, name):
    from store import lines, machines, plants

    with _session(engine, tenant) as s:
        ln = lines.create(s, plants.create(s, f"P {uuid.uuid4().hex[:5]}").id, "Line 1")
        return machines.create(s, ln.id, name).id


def _connect(engine, tenant, partner, **scope):
    from store import partner_links as pl

    with _session(engine, tenant) as s:
        return pl.connect(s, partner, secret_ref=f"env:PARTNER_{partner.upper()}_T", account_label="acme", scope=scope)[0]


def test_copia_sync_proposes_then_new_revision_becomes_a_plc_change(engine, tenant, caplog):
    from integrations.copia import FAKE_BASE_URL, FakeCopiaServer
    from store import partner_links as pl
    from store import plc_versions as pv
    from worker.tasks.partner_sync import sync_partner

    server = FakeCopiaServer(org="acme")
    dev = server.add_device("North", "Filler 3 PLC")
    server.add_repo("tools")
    mid = _machine(engine, tenant, "Filler 3")
    conn = _connect(engine, tenant, "copia", org="acme", base_url=FAKE_BASE_URL)
    env = {"PARTNER_COPIA_T": server.token}
    docs = MemDocs()
    run = lambda: sync_partner(engine, *tenant, conn.id, copia_transport=server, documents=docs, environ=env,  # noqa: E731
                               sleep=lambda _s: None)

    caplog.set_level(logging.DEBUG)
    first = run()
    assert first["objects"] == 3 and first["proposed"] == 2 and first["revisions"] == 0      # nothing confirmed yet
    with _session(engine, tenant) as s:
        props = pl.list_links(s, conn.id, statuses=["proposed"]).items
        assert {p.partner_ref for p in props} == {f"device:North/{dev.id}", "repo:filler-3-plc"}   # device + its repo
        [prop] = [p for p in props if p.object_kind == "device"]
        assert prop.partner_ref == f"device:North/{dev.id}" and prop.machine_id == mid
        pl.confirm_link(s, prop.id)                                       # a person confirms

    server.backup(dev, V1, message="Baseline from Copia", author="Dana Ortiz")
    second = run()
    assert (second["revisions"], second["versions"], second["changes"]) == (1, 1, 0)
    server.backup(dev, V2, message="Raise jam timer to 4 s", author="Sam Lee")
    third = run()
    assert (third["revisions"], third["versions"], third["changes"]) == (1, 1, 1)
    assert run()["revisions"] == 0                                       # nothing new: idempotent

    with _session(engine, tenant) as s:
        versions = pv.list_versions(s, mid).items
        assert [v.source for v in versions] == ["sync", "sync"]
        assert versions[0].note.startswith("Copia ") and "Sam Lee: Raise jam timer to 4 s" in versions[0].note
        [change] = pv.list_changes(s, [mid])
        assert change.to_version_id == versions[0].id and change.summary["counts"]
        rev = pl.revision_for_version(s, versions[0].id)
        assert (rev.author, rev.message, rev.plc_change_id) == ("Sam Lee", "Raise jam timer to 4 s", change.id)
        assert rev.url.startswith(FAKE_BASE_URL) and rev.url.endswith(rev.revision)
        c = pl.get(s, conn.id)
        assert c.status == "ok" and c.counts["versions"] == 0
    assert {r.method for r in server.sent} == {"GET"}                    # never wrote to Copia
    assert server.token not in caplog.text and server.token not in repr(third)


def test_copia_backup_without_l5x_is_recorded_not_parsed(engine, tenant):
    from integrations.copia import FAKE_BASE_URL, FakeCopiaServer
    from store import partner_links as pl
    from worker.tasks.partner_sync import sync_partner

    server = FakeCopiaServer(org="acme")
    dev = server.add_device("North", "Capper 2")
    mid = _machine(engine, tenant, "Capper 2")
    conn = _connect(engine, tenant, "copia", org="acme", base_url=FAKE_BASE_URL)
    env = {"PARTNER_COPIA_T": server.token}
    sync_partner(engine, *tenant, conn.id, copia_transport=server, documents=MemDocs(), environ=env)
    with _session(engine, tenant) as s:
        pl.confirm_link(s, next(x for x in pl.list_links(s, conn.id, statuses=["proposed"]).items
                                if x.object_kind == "device").id)
    server.backup(dev, b"not xml", message="Broken export", author="X", filename="Capper.L5X")
    out = sync_partner(engine, *tenant, conn.id, copia_transport=server, documents=MemDocs(), environ=env)
    assert out["parse_failed"] == 1 and out["versions"] == 0
    with _session(engine, tenant) as s:
        [rev] = pl.list_revisions(s, machine_id=mid).items
        assert rev.status == "parse_failed" and rev.plc_version_id is None and "PARSER_L5X_INVALID" in rev.detail


def test_copia_auth_failure_is_recorded_and_permanent(engine, tenant):
    from integrations.copia import FAKE_BASE_URL, FakeCopiaServer
    from store import partner_links as pl
    from worker.jobs import PermanentJobError
    from worker.tasks.partner_sync import sync_partner

    server = FakeCopiaServer(org="acme")
    conn = _connect(engine, tenant, "copia", org="acme", base_url=FAKE_BASE_URL)
    with pytest.raises(PermanentJobError) as e:
        sync_partner(engine, *tenant, conn.id, copia_transport=server, documents=MemDocs(),
                     environ={"PARTNER_COPIA_T": "wrong-token"})
    assert e.value.code == "PARTNER_COPIA_AUTH" and "wrong-token" not in str(e.value)
    with _session(engine, tenant) as s:
        c = pl.get(s, conn.id)
        assert c.status == "error" and c.last_error_code == "PARTNER_COPIA_AUTH"
    with pytest.raises(PermanentJobError) as e:                        # host secret missing
        sync_partner(engine, *tenant, conn.id, copia_transport=server, documents=MemDocs(), environ={})
    assert e.value.code == "STORE_INVALID_INPUT"


def test_copia_outage_is_retryable(engine, tenant):
    from integrations.copia import FAKE_BASE_URL, FakeCopiaServer
    from jobqueue.errors import RetryableJobError
    from worker.tasks.partner_sync import sync_partner

    server = FakeCopiaServer(org="acme")
    server.fail = [503] * 20
    conn = _connect(engine, tenant, "copia", org="acme", base_url=FAKE_BASE_URL)
    with pytest.raises(RetryableJobError):
        sync_partner(engine, *tenant, conn.id, copia_transport=server, documents=MemDocs(),
                     environ={"PARTNER_COPIA_T": server.token}, sleep=lambda _s: None)


def _item(engine, tenant, part, mfr):
    with _session(engine, tenant) as s:
        room = s.conn.execute(text("insert into storeroom (tenant_id, name) values (:t, 'Main') returning id"),
                              {"t": s.tenant_id}).scalar_one()
        return s.conn.execute(text("insert into storeroom_item (tenant_id, storeroom_id, raw_part_number, manufacturer) "
                                   "values (:t, :r, :p, :m) returning id"),
                              {"t": s.tenant_id, "r": room, "p": part, "m": mfr}).scalar_one()


def test_sparetech_sync_links_parts_sends_conflicts_to_review_and_is_incremental(engine, tenant):
    from integrations.sparetech import FAKE_CREDENTIALS, FakeSparetechServer
    from store import partner_links as pl
    from worker.tasks.partner_sync import sync_partner

    server = FakeSparetechServer()
    server.add_intent("creation", {"MANU": "Siemens", "ART_NUM": "6ES7 214-1AG40-0XB0", "DESC": "S7-1200 CPU"})
    server.add_intent("change", {"MANU": "Siemens", "ART_NUM": "6ES7214-1AG40-0XB0", "DESC": "S7-1200 CPU",
                                 "LIFECYCLE": "Phase-out announced"}, plant="1000")
    server.add_intent("extension", {"MANU": "Allen-Bradley", "ART_NUM": "1756-EN2T"})
    ok = _item(engine, tenant, "6ES7214-1AG40-0XB0", "SIEMENS AG")
    clash = _item(engine, tenant, "1756-EN2T", "Rockwell Automation")
    conn = _connect(engine, tenant, "sparetech", environment="sandbox", field_map={"lifecycle": "LIFECYCLE"})
    env = {"PARTNER_SPARETECH_T": FAKE_CREDENTIALS}
    out = sync_partner(engine, *tenant, conn.id, sparetech_transport=server, environ=env)
    assert (out["records"], out["linked"], out["needs_review"]) == (2, 1, 1)
    with _session(engine, tenant) as s:
        [fact] = pl.facts_for_item(s, ok)
        assert fact.attributes["lifecycle"] == "Phase-out announced"
        assert fact.attributes["citation"].startswith("SPARETECH Sync API, change intent")
        assert pl.facts_for_item(s, clash) == []
        [review] = pl.list_links(s, conn.id, statuses=["needs_review"]).items
        assert "manufacturer differs" in review.match_reason
        row = s.conn.execute(text("select manufacturer from storeroom_item where id = :i"), {"i": clash}).scalar_one()
        assert row == "Rockwell Automation"                             # never overwritten
        cursor = pl.get(s, conn.id).cursor["created_since"]
    assert cursor == server.intents["change"][0]["createdAt"][:10] or cursor >= "2026-12-01"
    again = sync_partner(engine, *tenant, conn.id, sparetech_transport=server, environ=env)
    gets = [r for r in server.sent if r.method == "GET" and "intents" in r.url]
    assert gets[-1].params.get("created.gt") == cursor and again["needs_review"] + again["linked"] <= 2
    assert all(r.method == "GET" for r in server.sent if "oauth" not in r.url)
    assert server.tokens_issued == 2                                    # one token per sync


def test_daily_run_continues_past_failures(engine, tenant):
    from integrations.copia import FAKE_BASE_URL, FakeCopiaServer
    from integrations.sparetech import FAKE_CREDENTIALS, FakeSparetechServer
    from store import partner_links as pl
    from worker.tasks.partner_sync import daily_run

    c = _connect(engine, tenant, "copia", org="acme", base_url=FAKE_BASE_URL)
    st = _connect(engine, tenant, "sparetech", environment="sandbox")
    targets = [pl.SyncTarget(tenant[0], tenant[1], c.id, "copia"), pl.SyncTarget(tenant[0], tenant[1], st.id, "sparetech")]
    out = daily_run(engine, targets=targets, copia_transport=FakeCopiaServer(org="acme", token="other"),
                    sparetech_transport=FakeSparetechServer(), documents=MemDocs(),
                    environ={"PARTNER_COPIA_T": "nope", "PARTNER_SPARETECH_T": FAKE_CREDENTIALS})
    assert out == {"synced": 1, "failed": 1}
