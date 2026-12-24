"""Collector fleet routes (brief 302): who may do what, what a check-in answers, and what the API refuses.

The store is a small stand-in that keeps the real pure rules (config allow-list, release choice, promotion); the SQL,
RLS and audit trail are covered by packages/store/tests/test_collector_fleet_db.py and tests/e2e/test_collector_fleet.py.
"""
from __future__ import annotations

import json
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from store import collector_fleet as real

from api.core.auth import AuthConfig, Authenticator, InMemoryKeyStore, Principal, get_authenticator
from api.core.errors import ErrorMiddleware, install_error_handlers
from api.core.permissions import get_permission_resolver
from api.routes import collector_fleet as routes

TENANT, OTHER = uuid.uuid4(), uuid.uuid4()
NOW = datetime(2026, 1, 5, 10, 0, tzinfo=timezone.utc)

STAFF = Principal("service", str(uuid.uuid4()), str(TENANT), frozenset({"admin"}))
ADMIN = Principal("user", str(uuid.uuid4()), str(TENANT), frozenset({"plant:read", "plant:write"}))
TECH = Principal("user", str(uuid.uuid4()), str(TENANT), frozenset({"plant:read", "plant:write"}))
KEY = Principal("service", str(uuid.uuid4()), str(TENANT), frozenset({"ingest:write", "plant:read"}))


class FakeStore:
    validate_document = staticmethod(real.validate_document)
    offered_to = staticmethod(real.offered_to)
    may_download = staticmethod(real.may_download)
    choose_release = staticmethod(real.choose_release)
    promotion_blockers = staticmethod(real.promotion_blockers)

    def __init__(self):
        self.collectors: dict = {}
        self.configs: dict = {}
        self.releases: list = []
        self.bundles: dict = {}
        self.wanted: dict = {}
        self.staff_sessions: list[bool] = []

    def add(self, tenant=TENANT, site="Sample line", **over):
        cid = uuid.uuid4()
        base = dict(id=cid, tenant_id=tenant, tenant_name="Sample Plant", site=site, version="1.0.0", ring="stable",
                    applied_config_version=0, latest_config_version=0, config_error=None, update_status=None,
                    update_version=None, update_detail=None, failed_versions=[], last_checkin_at=NOW)
        self.collectors[cid] = real.Collector(**{**base, **over})
        return cid

    def _set(self, cid, **kw):
        from dataclasses import replace
        self.collectors[cid] = replace(self.collectors[cid], **kw)

    def get_collector(self, s, cid):
        c = self.collectors.get(cid)
        if c is None or (s is not None and c.tenant_id != s):
            from store import StoreNotFound
            raise StoreNotFound("collector not found")
        return c

    def list_collectors(self, s, cursor=None, limit=None):
        from store import Page
        return Page(items=[c for c in self.collectors.values() if s is None or c.tenant_id == s], next_cursor=None)

    def all_collectors(self, s):
        return [c for c in self.collectors.values() if c.ring == "canary"]

    def check_in(self, s, *, site, version, config_version, config_error, update):
        found = next((c for c in self.collectors.values() if c.site == site and c.tenant_id == s), None)
        cid = found.id if found else self.add(tenant=s, site=site)
        rolled = update and update["status"] == "rolled_back"
        self._set(cid, version=version, applied_config_version=config_version, config_error=config_error,
                  update_status=(update or {}).get("status"),
                  failed_versions=[update["version"]] if rolled else self.collectors[cid].failed_versions)
        return self.collectors[cid]

    def pending_config(self, s, c):
        got = self.configs.get(c.id, [])
        return got[-1] if got and got[-1].version > c.applied_config_version else None

    def pending_diagnostics(self, s, c):
        return self.wanted.get(c.id)

    def list_configs(self, s, cid):
        self.get_collector(s, cid)
        return list(reversed(self.configs.get(cid, [])))

    def publish_config(self, s, cid, document, *, note="", user_id=None, reverted_from=None):
        self.get_collector(s, cid)
        doc = real.validate_document(document)
        got = self.configs.setdefault(cid, [])
        v = real.ConfigVersion(len(got) + 1, doc, note, reverted_from, user_id, NOW)
        got.append(v)
        self._set(cid, latest_config_version=v.version)
        return v

    def revert_config(self, s, cid, version, *, user_id=None):
        return self.publish_config(s, cid, self.configs[cid][version - 1].document, user_id=user_id,
                                   reverted_from=version)

    def request_diagnostics(self, s, cid, *, now, user_id=None):
        self.get_collector(s, cid)
        self.wanted.setdefault(cid, uuid.uuid4())

    def list_diagnostics(self, s, cid, *, now):
        return [real.Diagnostics(rid, now, now if rid in self.bundles else None, now + timedelta(days=30))
                for c, rid in self.wanted.items() if c == cid]

    def save_diagnostics(self, s, rid, bundle, *, now):
        self.bundles[rid] = bundle

    def get_bundle(self, s, cid, rid, *, now):
        self.get_collector(s, cid)
        return self.bundles[rid]

    def set_ring(self, s, cid, ring, user_id):
        self._set(cid, ring=ring)

    def list_releases(self, s):
        return self.releases

    def publish_release(self, s, manifest, signature):
        self.releases.append(real.Release(json.loads(manifest)["version"], manifest, signature, "canary", NOW))

    def get_release(self, s, version):
        found = next((r for r in self.releases if r.version == version), None)
        if found is None:
            from store import StoreNotFound
            raise StoreNotFound("release not found")
        return found

    def find_collector(self, s, site):
        return next((c for c in self.collectors.values() if c.site == site and c.tenant_id == s), None)

    def tenant_collectors(self, s):
        return [c for c in self.collectors.values() if c.tenant_id == s]

    def _release(self, version, **kw):
        from dataclasses import replace
        self.releases = [replace(r, **kw) if r.version == version else r for r in self.releases]

    def set_paused(self, s, version, paused):
        self.get_release(s, version)
        self._release(version, paused=paused)

    def set_file_progress(self, s, version, *, parts, ready):
        self._release(version, file_parts=parts, file_ready=ready)

    def set_updates_paused(self, s, cid, paused, user_id):
        self.get_collector(s, cid)
        self._set(cid, updates_paused=paused)

    def set_stage(self, s, version, stage):
        from dataclasses import replace
        if stage == "all" and real.promotion_blockers(self.all_collectors(s), version):
            from store import StoreInvalidTransition
            raise StoreInvalidTransition("not ready")
        self.releases = [replace(r, stage=stage) if r.version == version else r for r in self.releases]


class Resolver:
    def allowed(self, principal, action):
        return principal.user_id == ADMIN.user_id


@pytest.fixture
def api():
    return make_api()


def make_api(*more_routers):
    store = FakeStore()
    who = {"p": STAFF}
    app = FastAPI()
    install_error_handlers(app)
    app.add_middleware(ErrorMiddleware)
    app.include_router(routes.router)
    for r in more_routers:
        app.include_router(r)

    @contextmanager
    def session(principal, *, staff):
        store.staff_sessions.append(staff)
        yield None if staff else uuid.UUID(principal.tenant_id)      # the "session" is what it may see

    authn = Authenticator(AuthConfig(app_env="prod"), InMemoryKeyStore())
    authn.authenticate = lambda request: who["p"]                     # the real scope checks, a chosen caller
    app.dependency_overrides[get_authenticator] = lambda: authn
    app.dependency_overrides[routes.get_session_factory] = lambda: session
    app.dependency_overrides[routes.get_fleet_store] = lambda: store
    app.dependency_overrides[routes.get_now] = lambda: NOW
    app.dependency_overrides[get_permission_resolver] = Resolver

    def as_(p):
        who["p"] = p
        return client

    client = TestClient(app, raise_server_exceptions=False)
    return store, as_


def checkin(client, **over):
    return client.post("/collector/fleet/checkin", json={"site": "Sample line", "version": "1.0.0", **over})


def release(version):
    return {"manifest": json.dumps({"version": version, "url": "https://api.example.test/x", "sha256": "0" * 64,
                                    "size": 1}), "signature": "sample"}


def test_who_may_see_and_change_the_fleet(api):
    store, as_ = api
    mine, theirs = store.add(), store.add(tenant=OTHER, site="Elsewhere")
    staff = as_(STAFF).get("/collector-fleet").json()
    assert staff["staff"] is True and {c["site"] for c in staff["items"]} == {"Sample line", "Elsewhere"}
    admin = as_(ADMIN).get("/collector-fleet").json()
    assert admin["staff"] is False and [c["id"] for c in admin["items"]] == [str(mine)]
    assert as_(ADMIN).get(f"/collector-fleet/{theirs}").status_code == 404
    for p in (TECH, KEY):
        assert as_(p).get("/collector-fleet").status_code == 403
        assert as_(p).put(f"/collector-fleet/{mine}/config", json={"document": {}}).status_code == 403
        assert as_(p).post(f"/collector-fleet/{mine}/diagnostics").status_code == 403
    for method, path, body in (("get", "/collector-fleet/releases", None),
                               ("post", "/collector-fleet/releases", release("1.1.0")),
                               ("put", f"/collector-fleet/{mine}/ring", {"ring": "canary"})):
        r = getattr(as_(ADMIN), method)(path, **({"json": body} if body else {}))
        assert r.status_code == 403, path                             # releases and rings are Racklore staff's


def test_config_is_versioned_pulled_on_checkin_and_revertible(api):
    store, as_ = api
    cid = checkin(as_(KEY)).json()["collector_id"]
    one = {"read": {"period_ms": 500}}
    assert as_(ADMIN).put(f"/collector-fleet/{cid}/config", json={"document": one}).status_code == 200
    as_(ADMIN).put(f"/collector-fleet/{cid}/config", json={"document": {"read": {"period_ms": 900}}})
    got = checkin(as_(KEY)).json()["config"]
    assert got["version"] == 2 and got["document"]["read"]["period_ms"] == 900
    assert checkin(as_(KEY), config_version=2).json()["config"] is None
    r = as_(ADMIN).post(f"/collector-fleet/{cid}/config/1/revert").json()
    assert r["configs"][0]["version"] == 3 and r["configs"][0]["reverted_from"] == 1
    assert r["collector"]["pending_config"] is True
    assert checkin(as_(KEY), config_version=2).json()["config"]["document"]["read"]["period_ms"] == 500


def test_a_setting_that_could_write_is_refused(api):
    store, as_ = api
    cid = store.add()
    for bad in ({"write": {}}, {"read": {"allow_write": 1}}, {"signals": {"c": [{"address": "a", "value": 1}]}}):
        r = as_(ADMIN).put(f"/collector-fleet/{cid}/config", json={"document": bad})
        assert r.status_code == 422, r.text


def test_releases_reach_canaries_first_and_a_rollback_stops_the_offer(api):
    store, as_ = api
    canary = checkin(as_(KEY), site="Canary").json()["collector_id"]
    checkin(as_(KEY), site="Other line")
    as_(STAFF).put(f"/collector-fleet/{canary}/ring", json={"ring": "canary"})
    assert as_(STAFF).post("/collector-fleet/releases", json=release("1.1.0")).status_code == 201
    assert checkin(as_(KEY), site="Canary").json()["release"]["signature"] == "sample"
    assert checkin(as_(KEY), site="Other line").json()["release"] is None
    assert as_(STAFF).post("/collector-fleet/releases/1.1.0/promote").status_code == 409
    listed = as_(STAFF).get("/collector-fleet/releases").json()["items"][0]
    assert listed["blockers"] == ["no canary site is running it yet"]
    back = checkin(as_(KEY), site="Canary", update={"status": "rolled_back", "version": "1.1.0"}).json()
    assert back["release"] is None
    store.add(site="Second canary", ring="canary", version="1.2.0")
    as_(STAFF).post("/collector-fleet/releases", json=release("1.2.0"))
    assert as_(STAFF).post("/collector-fleet/releases/1.2.0/promote").status_code == 200
    assert checkin(as_(KEY), site="Other line").json()["release"] is not None
    assert as_(STAFF).post("/collector-fleet/releases/1.2.0/halt").status_code == 200
    assert checkin(as_(KEY), site="Other line").json()["release"] is None


def test_diagnostics_are_asked_for_uploaded_redacted_and_read(api):
    store, as_ = api
    cid = checkin(as_(KEY)).json()["collector_id"]
    d = as_(ADMIN).post(f"/collector-fleet/{cid}/diagnostics")
    assert d.status_code == 201
    rid = checkin(as_(KEY)).json()["diagnostics_id"]
    assert rid == d.json()["diagnostics"][0]["id"]
    bundle = {"logs": {"a": ["lost 10.0.0.9", "password=hunter2"]}, "clock_offset_s": 1.0}
    assert as_(KEY).post(f"/collector/fleet/diagnostics/{rid}", json={"bundle": bundle}).status_code == 204
    got = as_(ADMIN).get(f"/collector-fleet/{cid}/diagnostics/{rid}").json()["bundle"]
    assert "10.0.0.9" not in json.dumps(got) and "hunter2" not in json.dumps(got) and got["clock_offset_s"] == 1.0
    big = {"bundle": {"x": "y" * (1024 * 1024 + 10)}}
    assert as_(KEY).post(f"/collector/fleet/diagnostics/{rid}", json=big).status_code == 413
    assert as_(ADMIN).post("/collector/fleet/checkin", json={"site": "s", "version": "1"}).status_code == 403
