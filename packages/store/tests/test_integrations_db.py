"""CMMS integrations (brief 81) against a real Postgres with RLS. Skipped when no database."""
from __future__ import annotations

import uuid
from pathlib import Path

import pytest
from sqlalchemy import text

from parser.cmms import MaintainXClient, to_asset_result, to_work_order_result
from parser.cmms.testing import RecordedTransport
from store import assets, integrations, plants, work_orders
from store.errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound

FIX = Path(__file__).resolve().parents[2] / "parser" / "tests" / "cmms" / "fixtures"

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
    return _tenant(engine, "CMMS A")


@pytest.fixture
def b(engine):
    return _tenant(engine, "CMMS B")


@pytest.fixture
def vault(engine):
    with engine.begin() as conn:
        conn.connection.driver_connection.execute(VAULT_SHIM)
    yield
    with engine.begin() as conn:
        conn.execute(text("drop schema vault cascade"))


def test_connect_stores_a_reference_never_the_key(a, svc):
    with a() as s:
        i, replaced = integrations.connect(s, "maintainx", secret_ref="env:CMMS_MAINTAINX_ACME")
        assert (i.kind, i.status, i.secret_source, i.secret_env, replaced) == \
            ("maintainx", "connected", "env", "CMMS_MAINTAINX_ACME", None)
        assert i.id.version == 7 and i.connected_by == a.user_id
        row = s.conn.execute(text("select * from integration where id = :id"), {"id": i.id}).mappings().one()
        assert row["secret_ref"] == "env:CMMS_MAINTAINX_ACME"
    with svc() as v:
        assert integrations.resolve_secret(v, i.secret_ref, {"CMMS_MAINTAINX_ACME": "mx-key"}) == "mx-key"
        with pytest.raises(StoreInvalidInput):
            integrations.resolve_secret(v, i.secret_ref, {})


@pytest.mark.parametrize("ref", ["env:DATABASE_URL", "env:cmms_lower", "env:CMMS_", "plain-key-value",
                                 "vault:not-a-uuid", "env:CMMS_X;drop"])
def test_only_cmms_host_secrets_or_vault_refs_are_accepted(a, ref):
    with a() as s, pytest.raises(StoreInvalidInput):
        integrations.connect(s, "maintainx", secret_ref=ref)


def test_database_refuses_a_bad_reference_even_past_the_app(a):
    with pytest.raises(Exception), a() as s:
        s.conn.execute(text("insert into integration (tenant_id, kind, secret_ref) values (:t, 'fiix', 'env:PATH')"),
                       {"t": a.tenant_id})


def test_reconnect_replaces_and_resets_cursor(a):
    with a() as s:
        i, _ = integrations.connect(s, "fiix", secret_ref="env:CMMS_FIIX_A", config={"base_url": "https://a.macmms.com"})
        integrations.begin_sync(s, i.id)
        integrations.finish_sync(s, i.id, cursor={"work_orders": "2026-11-01T00:00:00+00:00"},
                                 counts=integrations.SyncCounts(assets_read=3))
        j, replaced = integrations.connect(s, "fiix", secret_ref="env:CMMS_FIIX_B",
                                           config={"base_url": "https://b.macmms.com"})
        assert j.id == i.id and replaced == "env:CMMS_FIIX_A" and j.cursor == {} and j.status == "connected"
        assert j.config == {"base_url": "https://b.macmms.com"}
        assert len(integrations.list_integrations(s)) == 1


def test_config_is_checked(a):
    with a() as s:
        with pytest.raises(StoreInvalidInput):
            integrations.connect(s, "fiix", secret_ref="env:CMMS_F", config={"api_key": "oops"})
        with pytest.raises(StoreInvalidInput):
            integrations.connect(s, "fiix", secret_ref="env:CMMS_F", config={"plant_id": "nope"})
        with pytest.raises(StoreNotFound):
            integrations.connect(s, "fiix", secret_ref="env:CMMS_F", config={"plant_id": str(uuid.uuid4())})
        with pytest.raises(StoreInvalidInput):
            integrations.connect(s, "maximo", secret_ref="env:CMMS_F")
        with pytest.raises(StoreInvalidInput):
            integrations.connect(s, "maintainx", secret_ref="env:CMMS_M", config={"organization_id": "acme"})
        m, _ = integrations.connect(s, "maintainx", secret_ref="env:CMMS_M", config={"organization_id": "4242"})
        assert m.config == {"organization_id": "4242"}      # non-secret: a multi-organization key's org


def test_rls_isolates_tenants(a, b):
    with a() as s:
        i, _ = integrations.connect(s, "maintainx", secret_ref="env:CMMS_MX_A")
    with b() as s:
        assert integrations.list_integrations(s) == []
        with pytest.raises(StoreNotFound):
            integrations.get(s, i.id)
        with pytest.raises(StoreNotFound):
            integrations.disconnect(s, i.id)
        mine, _ = integrations.connect(s, "maintainx", secret_ref="env:CMMS_MX_B")   # own row, same kind
        assert mine.id != i.id


def test_sync_lifecycle(a):
    with a() as s:
        i, _ = integrations.connect(s, "maintainx", secret_ref="env:CMMS_MX")
        assert integrations.begin_sync(s, i.id).status == "syncing"
        with pytest.raises(StoreInvalidTransition):
            integrations.begin_sync(s, i.id)                         # one sync at a time
        f = integrations.fail_sync(s, i.id, "PARSER_CMMS_AUTH", "maintainx refused the key (HTTP 401)")
        assert (f.status, f.last_error_code) == ("error", "PARSER_CMMS_AUTH")
        integrations.begin_sync(s, i.id)
        ok = integrations.finish_sync(s, i.id, cursor={"work_orders": "2026-11-27T06:00:00+00:00"},
                                      counts=integrations.SyncCounts(work_orders_imported=2, extra={"x": 1}))
        assert ok.status == "ok" and ok.last_error_code is None and ok.last_sync_at is not None
        assert ok.cursor == {"work_orders": "2026-11-27T06:00:00+00:00"}
        assert ok.counts["work_orders_imported"] == 2 and ok.counts["x"] == 1
        s.conn.execute(text("update integration set status = 'syncing', "
                            "last_sync_started_at = now() - interval '2 hours' where id = :id"), {"id": i.id})
        assert integrations.begin_sync(s, i.id).status == "syncing"      # a crashed sync stops blocking
        d, ref = integrations.disconnect(s, i.id)
        assert (d.status, d.secret_ref, ref) == ("disconnected", None, "env:CMMS_MX")
        with pytest.raises(StoreInvalidTransition):
            integrations.begin_sync(s, i.id)


def test_due_lists_connected_integrations_with_a_member(a, svc):
    with a() as s:
        i, _ = integrations.connect(s, "maintainx", secret_ref="env:CMMS_MX_DUE")
        gone, _ = integrations.connect(s, "fiix", secret_ref="env:CMMS_FX_DUE", config={"base_url": "https://x.macmms.com"})
        integrations.disconnect(s, gone.id)
    with svc() as v:
        mine = [t for t in integrations.due(v) if t.tenant_id == a.tenant_id]
    assert [(t.integration_id, t.kind, t.user_id) for t in mine] == [(i.id, "maintainx", a.user_id)]


def test_vault_unavailable_is_a_clear_error(svc):
    with svc() as v:
        assert not integrations.vault_available(v)
        with pytest.raises(StoreInvalidInput) as e:
            integrations.put_secret(v, uuid.uuid4(), "maintainx", "k")
        assert e.value.details["vault"] is False


def test_vault_round_trip(a, svc, vault):
    with svc() as v:
        ref = integrations.put_secret(v, a.tenant_id, "maintainx", "  mx-vault-key  ")
    assert ref.startswith("vault:")
    with a() as s:
        i, _ = integrations.connect(s, "maintainx", secret_ref=ref)
        assert i.secret_source == "vault" and i.secret_env is None
        # tenant users cannot read the vault
        with pytest.raises(Exception):
            s.conn.execute(text("select * from vault.decrypted_secrets"))
    with svc() as v:
        assert integrations.resolve_secret(v, ref, {}) == "mx-vault-key"
        integrations.drop_secret(v, ref)
        with pytest.raises(StoreInvalidInput):
            integrations.resolve_secret(v, ref, {})


def test_synced_records_use_the_file_import_tables_and_dedupe(a):
    snap = MaintainXClient("k", RecordedTransport(FIX / "maintainx_recorded.json")).snapshot()
    with a() as s:
        plant = plants.create(s, "Sync plant")
        saved = assets.save_import(s, "MaintainX sync", to_asset_result(snap), plant_id=plant.id)
        assert (saved.import_.format, saved.import_.machines_created, saved.import_.rejected_rows) == ("maintainx", 3, 1)
        wo = work_orders.save_import(s, "MaintainX sync", to_work_order_result(snap))
        assert (wo.format, wo.imported_rows, wo.rejected_rows, wo.matched_rows) == ("maintainx", 2, 2, 2)
        again = assets.save_import(s, "MaintainX sync", to_asset_result(snap), plant_id=plant.id)
        assert (again.import_.machines_created, again.import_.machines_updated) == (0, 3)
        work_orders.save_import(s, "MaintainX sync", to_work_order_result(snap))
        n = s.conn.execute(text("select count(*) from work_order where source_format = 'maintainx'")).scalar_one()
        assert n == 2
