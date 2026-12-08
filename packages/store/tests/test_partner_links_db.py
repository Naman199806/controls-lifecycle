"""store.partner_links against a real Postgres with RLS (brief 114). Skipped without a database."""
from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timezone

import pytest
from sqlalchemy import text

from store import documents, lines, machines, plants
from store import partner_links as pl
from store import plc_versions as pv
from store.errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound

VAULT_SHIM = """
create schema if not exists vault;
create table if not exists vault.secrets (id uuid primary key default gen_random_uuid(), name text unique,
  description text, secret text not null);
create or replace view vault.decrypted_secrets as select id, name, secret as decrypted_secret from vault.secrets;
create or replace function vault.create_secret(new_secret text, new_name text, new_description text)
  returns uuid language sql as $$
  insert into vault.secrets (secret, name, description) values (new_secret, new_name, new_description) returning id
$$;
grant usage on schema vault to service_role;
grant all on all tables in schema vault to service_role;
grant execute on all functions in schema vault to service_role;
"""


def _tenant(engine, name):
    from store import tenant_session

    uid = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        tid = conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": name}).scalar_one()
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                     {"t": tid, "u": uid})
    opener = lambda: tenant_session(engine, tid, uid)  # noqa: E731
    opener.tenant_id, opener.user_id = tid, uid
    return opener


@pytest.fixture
def a(engine):
    return _tenant(engine, "Partner A")


@pytest.fixture
def b(engine):
    return _tenant(engine, "Partner B")


@pytest.fixture
def vault(engine):
    with engine.begin() as conn:
        conn.connection.driver_connection.execute(VAULT_SHIM)
    yield
    with engine.begin() as conn:
        conn.execute(text("drop schema vault cascade"))


def machine(s, name="Filler 3"):
    ln = lines.create(s, plants.create(s, f"Plant {uuid.uuid4().hex[:6]}").id, "Line 1")
    return machines.create(s, ln.id, name)


def store_item(s, part, mfr=None, plant_id=None):
    room = s.conn.execute(text("insert into storeroom (tenant_id, plant_id, name) values (:t, :p, 'Main') returning id"),
                          {"t": s.tenant_id, "p": plant_id}).scalar_one()
    return s.conn.execute(text("insert into storeroom_item (tenant_id, storeroom_id, raw_part_number, manufacturer, quantity) "
                               "values (:t, :r, :pn, :m, 2) returning id"),
                          {"t": s.tenant_id, "r": room, "pn": part, "m": mfr}).scalar_one()


def copia(s, **kw):
    conn, _ = pl.connect(s, "copia", secret_ref="env:PARTNER_COPIA_ACME", account_label="acme",
                         scope={"org": "acme", "base_url": "https://app.copia.io", **kw})
    return conn


def sparetech(s, **scope):
    conn, _ = pl.connect(s, "sparetech", secret_ref="env:PARTNER_SPARETECH_ACME", account_label="Acme SPARETECH",
                         scope={"environment": "sandbox", **scope})
    return conn


# ---- connections ----------------------------------------------------------------------------------

def test_connect_keeps_a_reference_never_the_token(a, svc):
    with a() as s:
        c = copia(s)
        assert (c.partner, c.status, c.secret_source, c.secret_env) == ("copia", "connected", "env", "PARTNER_COPIA_ACME")
        assert c.id.version == 7 and c.connected_by == a.user_id and c.scope == {"org": "acme", "base_url": "https://app.copia.io"}
        again, replaced = pl.connect(s, "copia", secret_ref="env:PARTNER_COPIA_OTHER", account_label="acme")
        assert again.id == c.id and replaced == "env:PARTNER_COPIA_ACME"
    with svc() as v:
        assert pl.resolve_secret(v, "env:PARTNER_COPIA_OTHER", {"PARTNER_COPIA_OTHER": "tok"}) == "tok"
        with pytest.raises(StoreInvalidInput):
            pl.resolve_secret(v, "env:PARTNER_COPIA_OTHER", {})


@pytest.mark.parametrize("ref", ["env:DATABASE_URL", "env:CMMS_MAINTAINX", "env:partner_x", "token-value", "vault:nope"])
def test_only_partner_host_secrets_or_vault(a, ref):
    with a() as s, pytest.raises(StoreInvalidInput):
        pl.connect(s, "copia", secret_ref=ref, account_label="acme")


def test_scope_and_partner_are_checked(a):
    with a() as s:
        with pytest.raises(StoreInvalidInput):
            pl.connect(s, "github", secret_ref="env:PARTNER_X", account_label="x")
        with pytest.raises(StoreInvalidInput):
            pl.connect(s, "copia", secret_ref="env:PARTNER_X", account_label="x", scope={"field_map": {}})
        with pytest.raises(StoreInvalidInput):
            pl.connect(s, "copia", secret_ref="env:PARTNER_X", account_label="  ")
        with pytest.raises(StoreNotFound):
            sparetech(s, plant_id=str(uuid.uuid4()))


def test_vault_round_trip(a, svc, vault):
    with svc() as v:
        assert pl.vault_available(v)
        ref = pl.put_secret(v, a.tenant_id, "sparetech", "cid:secret")
        assert ref.startswith("vault:")
        assert pl.resolve_secret(v, ref, {}) == "cid:secret"
    with a() as s:
        c, _ = pl.connect(s, "sparetech", secret_ref=ref, account_label="x")
        assert c.secret_source == "vault"
        off, held = pl.disconnect(s, c.id)
        assert off.status == "disconnected" and off.secret_ref is None and held == ref
    with svc() as v:
        pl.drop_secret(v, ref)
        assert v.conn.execute(text("select count(*) from vault.secrets")).scalar_one() == 0


def test_sync_state_machine_and_due(a, svc):
    with a() as s:
        c = copia(s)
        pl.begin_sync(s, c.id)
        with pytest.raises(StoreInvalidTransition):
            pl.begin_sync(s, c.id)
        done = pl.finish_sync(s, c.id, cursor={"x": "1"}, counts={"revisions": 2})
        assert (done.status, done.counts, done.cursor) == ("ok", {"revisions": 2}, {"x": "1"})
        failed = pl.fail_sync(s, c.id, "PARTNER_COPIA_AUTH", "refused " * 200)
        assert failed.status == "error" and len(failed.last_error) == 500
    with svc() as v:
        assert any(t.connection_id == c.id and t.user_id == a.user_id for t in pl.due(v))
    with a() as s:
        pl.disconnect(s, c.id)
        with pytest.raises(StoreInvalidTransition):
            pl.begin_sync(s, c.id)
    with svc() as v:
        assert all(t.connection_id != c.id for t in pl.due(v))


# ---- Copia objects and revisions ------------------------------------------------------------------

def test_objects_proposed_then_a_person_decides_and_syncs_never_undo_it(a):
    with a() as s:
        c = copia(s)
        m1, m2 = machine(s, "Filler 3"), machine(s, "Capper 2")
        got = pl.upsert_objects(s, c.id, [
            pl.ObjectIn("device", "device:North/501", "Filler 3 PLC", {"type": "rockwell_plc"}, m1.id, 0.8, "contains"),
            pl.ObjectIn("repo", "repo:misc", "misc")])
        assert got == {"objects": 2, "proposed": 1}
        review = pl.list_links(s, c.id, statuses=["proposed"]).items
        assert [(x.partner_ref, x.machine_id, x.match_score) for x in review] == [("device:North/501", m1.id, 0.8)]
        assert pl.review_count(s, c.id) == 1
        unmatched = pl.list_links(s, c.id, statuses=["unmatched"]).items[0]
        with pytest.raises(StoreInvalidInput):
            pl.confirm_link(s, unmatched.id)                    # must pick a machine
        picked = pl.confirm_link(s, unmatched.id, machine_id=m2.id)
        assert (picked.status, picked.machine_id, picked.decided_by) == ("confirmed", m2.id, a.user_id)
        rejected = pl.reject_link(s, review[0].id)
        # the next sync proposes again; decisions stay
        pl.upsert_objects(s, c.id, [
            pl.ObjectIn("device", "device:North/501", "Filler 3 PLC v2", {}, m1.id, 0.8, "contains"),
            pl.ObjectIn("repo", "repo:misc", "misc", {}, m1.id, 1.0, "same")])
        assert pl.get_link(s, rejected.id).status == "rejected"
        assert pl.get_link(s, rejected.id).partner_name == "Filler 3 PLC v2"
        assert pl.get_link(s, picked.id).machine_id == m2.id
        assert [x.id for x in pl.confirmed_links(s, c.id)] == [picked.id]


def test_revisions_are_idempotent_and_point_at_plc_versions(a):
    with a() as s:
        c = copia(s)
        m = machine(s)
        pl.upsert_objects(s, c.id, [pl.ObjectIn("device", "device:N/1", "Filler", {}, m.id, 1.0, "same")])
        link = pl.confirm_link(s, pl.list_links(s, c.id).items[0].id)
        d = documents.create(s, "l5x", "F.L5X", hashlib.sha256(b"v1").hexdigest(), 2, f"t/{uuid.uuid4().hex}")
        v = pv.record_version(s, m.id, sha256=d.sha256, document_id=d.id, source="sync").version
        at = datetime(2026, 12, 4, 8, 5, tzinfo=timezone.utc)
        rev, created = pl.record_revision(s, link.id, revision="3f2a", status="imported", message="Raise jam timer",
                                          author="Dana Ortiz", committed_at=at, url="https://app.copia.io/a/c/3f2a",
                                          job_run_id="9001", plc_version_id=v.id)
        assert created and rev.machine_id == m.id
        again, created2 = pl.record_revision(s, link.id, revision="3f2a", status="imported")
        assert not created2 and again.id == rev.id
        unsafe, _ = pl.record_revision(s, link.id, revision="9z", status="no_program", url="javascript:alert(1)")
        assert unsafe.url is None
        assert pl.revision_for_version(s, v.id).url == "https://app.copia.io/a/c/3f2a"
        assert [r.revision for r in pl.list_revisions(s, machine_id=m.id).items] == ["3f2a", "9z"]
        pl.set_last_revision(s, link.id, "3f2a", at)
        assert pl.get_link(s, link.id).last_revision == "3f2a"


# ---- SPARETECH parts ------------------------------------------------------------------------------

def facts(mfr="Siemens", pn="6ES7214-1AG40-0XB0", lifecycle="Phase-out announced"):
    return {"manufacturer": mfr, "part_number": pn, "catalog_number": "6ES7214-1AG40-0XB0", "lifecycle": lifecycle,
            "citation": "SPARETECH Sync API, change intent 904136 (2026-12-04)", "source_url": "https://docs.sparetech.io/v1/"}


def test_matches_link_or_wait_for_review_and_never_touch_our_part(a):
    with a() as s:
        c = sparetech(s)
        ok = store_item(s, "6ES7 214-1AG40-0XB0", "Siemens")
        clash = store_item(s, "6ES7214-1AG40-0XB0", "Rockwell Automation")
        got = pl.apply_matches(s, c.id, [
            pl.PartMatchIn("6ES7214-1AG40-0XB0|siemens", "SIMATIC", ok, "linked", (), facts()),
            pl.PartMatchIn("6ES7214-1AG40-0XB0|siemens", "SIMATIC", clash, "needs_review",
                           ("manufacturer differs",), facts())])
        assert got["linked"] == 1 and got["needs_review"] == 1
        row = s.conn.execute(text("select raw_part_number, manufacturer from storeroom_item where id = :i"), {"i": clash}).one()
        assert tuple(row) == ("6ES7214-1AG40-0XB0", "Rockwell Automation")          # untouched
        [fact] = pl.facts_for_item(s, ok)
        assert fact.attributes["lifecycle"] == "Phase-out announced" and "904136" in fact.attributes["citation"]
        assert pl.facts_for_item(s, clash) == []                                     # conflict: not a fact yet
        assert {f.storeroom_item_id for f in pl.facts_for_catalog(s, "6es7214-1ag40-0xb0")} == {ok}
        review = pl.list_links(s, c.id, statuses=["needs_review"]).items
        assert len(review) == 1 and "manufacturer differs" in review[0].match_reason
        confirmed = pl.confirm_link(s, review[0].id)
        assert confirmed.status == "confirmed" and len(pl.facts_for_item(s, clash)) == 1
        with pytest.raises(StoreInvalidInput):
            pl.confirm_link(s, review[0].id, machine_id=machine(s).id)


def test_resync_keeps_decisions_and_sends_changed_confirmations_back(a):
    with a() as s:
        c = sparetech(s)
        item = store_item(s, "1756-EN2T", "Rockwell Automation")
        m = pl.PartMatchIn("1756-EN2T|x", "EN2T", item, "needs_review", ("two records",), facts("Rockwell Automation", "1756-EN2T"))
        pl.apply_matches(s, c.id, [m])
        link = pl.list_links(s, c.id).items[0]
        pl.confirm_link(s, link.id)
        same = pl.apply_matches(s, c.id, [m])
        assert same["unchanged"] == 1 and pl.get_link(s, link.id).status == "confirmed"
        moved = pl.apply_matches(s, c.id, [pl.PartMatchIn("1756-EN2T|x", "EN2T", item, "linked", (),
                                                          facts("Allen-Bradley", "1756-EN2T"))])
        assert moved["back_to_review"] == 1
        back = pl.get_link(s, link.id)
        assert back.status == "needs_review" and "since a person confirmed" in back.match_reason
        pl.reject_link(s, link.id)
        pl.apply_matches(s, c.id, [m])
        assert pl.get_link(s, link.id).status == "rejected"


def test_storeroom_items_by_plant(a):
    with a() as s:
        p = plants.create(s, f"Scoped {uuid.uuid4().hex[:5]}")
        inside = store_item(s, "1756-L61/B", plant_id=p.id)
        store_item(s, "1756-L61/B")
        got = pl.storeroom_items(s, plant_id=p.id)
        assert [i.id for i in got] == [inside]
        assert len(pl.storeroom_items(s)) >= 2


def test_wrong_partner_for_objects_or_parts(a):
    with a() as s:
        c, st = copia(s), sparetech(s)
        with pytest.raises(StoreInvalidInput):
            pl.apply_matches(s, c.id, [])
        with pytest.raises(StoreInvalidInput):
            pl.upsert_objects(s, st.id, [])


# ---- RLS -----------------------------------------------------------------------------------------

def test_rls_isolates_every_partner_table(a, b):
    with a() as s:
        c = copia(s)
        m = machine(s)
        pl.upsert_objects(s, c.id, [pl.ObjectIn("device", "device:N/1", "Filler", {}, m.id, 1.0, "same")])
        link = pl.confirm_link(s, pl.list_links(s, c.id).items[0].id)
        pl.record_revision(s, link.id, revision="r1", status="no_program")
        st = sparetech(s)
        pl.apply_matches(s, st.id, [pl.PartMatchIn("X|y", "X", store_item(s, "X-1"), "linked", (), {})])
    with b() as s:
        assert pl.list_connections(s) == []
        assert pl.get_by_partner(s, "copia") is None
        with pytest.raises(StoreNotFound):
            pl.get(s, c.id)
        with pytest.raises(StoreNotFound):
            pl.get_link(s, link.id)
        with pytest.raises(StoreNotFound):
            pl.confirm_link(s, link.id)
        for table in ("partner_connection", "partner_object_link", "partner_revision"):
            assert s.conn.execute(text(f"select count(*) from {table}")).scalar_one() == 0
        # B cannot write rows into A's tenant either
        with pytest.raises(Exception):
            s.conn.execute(text("insert into partner_connection (id, tenant_id, partner, account_label, secret_ref) "
                                "values (:i, :t, 'copia', 'x', 'env:PARTNER_X')"), {"i": uuid.uuid4(), "t": a.tenant_id})
    with b() as s:
        mine = copia(s)
        with pytest.raises(StoreNotFound):
            pl.upsert_objects(s, mine.id, [pl.ObjectIn("device", "d", "d", {}, m.id)])   # A's machine


def test_constraints_back_the_rules(engine, a):
    with a() as s:
        c = copia(s)
        with pytest.raises(Exception):
            s.conn.execute(text("insert into partner_object_link (id, tenant_id, connection_id, partner, object_kind, "
                                "partner_ref, status) values (:i, :t, :c, 'copia', 'device', 'x', 'confirmed')"),
                           {"i": uuid.uuid4(), "t": s.tenant_id, "c": c.id})
