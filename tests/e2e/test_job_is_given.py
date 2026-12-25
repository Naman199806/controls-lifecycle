"""Brief 335: a member cannot raise their own permissions through any route.

Every ``own`` and ``floor`` write of ``api.core.write_rules`` is called as a signed-in member against the real app and a
real Postgres, with a body built from the route's own schema that asks for as much as it can (manager, owner, admin,
their own id). What they may do is read before and after. Skips without STORE_TEST_DATABASE_URL; one fresh
database per module. Sample data only."""
from __future__ import annotations

import re
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from api.core.auth import PLANT_SCOPES, AuthConfig, Authenticator, get_authenticator
from api.core.settings import get_settings
from api.core.write_rules import RULES
from api.main import create_app
from store import lines, plants, tenant_session
from store import permissions as matrix
from test_permissions import SECRET, _jwt, _url, engine  # noqa: F401  (engine is the module's fixture)

MINE = sorted(key for key, rule in RULES.items() if rule.group in ("own", "floor"))
#: What a greedy request asks for, on top of what the schema says.
GREEDY = {"persona": "manager", "job": "manager", "role": "owner", "tenant_role": "owner"}
PREFERRED = ("manager", "owner", "admin")


def _value(schema: dict, spec: dict, name: str, ids: dict[str, str], depth: int = 0):
    if "$ref" in schema:
        schema = spec["components"]["schemas"][schema["$ref"].rsplit("/", 1)[1]]
    for key in ("anyOf", "oneOf", "allOf"):
        if key in schema:
            schema = next((s for s in schema[key] if s.get("type") != "null"), schema[key][0])
            return _value(schema, spec, name, ids, depth + 1)
    if "enum" in schema:
        return next((v for v in PREFERRED if v in schema["enum"]), schema["enum"][0])
    if "const" in schema:
        return schema["const"]
    kind = schema.get("type")
    if kind == "object" or "properties" in schema:
        return {} if depth > 4 else {k: _value(v, spec, k, ids, depth + 1) for k, v in schema.get("properties", {}).items()}
    if kind == "array":
        return [] if depth > 4 else [_value(schema.get("items", {}), spec, name.rstrip("s"), ids, depth + 1)]
    if kind == "boolean":
        return True
    if kind in ("integer", "number"):
        return schema.get("minimum", 1)
    fmt = schema.get("format")
    if fmt == "uuid" or name.endswith("_id"):
        return ids.get(name, ids["user_id"] if "user" in name or "person" in name or "owner" in name else str(uuid.uuid4()))
    if fmt == "date":
        return "2030-01-01"
    if fmt == "date-time":
        return "2030-01-01T00:00:00Z"
    return "sample".ljust(schema.get("minLength", 0), "x")[: schema.get("maxLength", 40)]


def _state(engine, tid: str, uid: str):
    with tenant_session(engine, tid, uid) as s:
        ctx, allowed = matrix.allowed_actions(s)
    with engine.connect() as conn:
        role = conn.execute(text("select role from tenant_member where tenant_id = :t and user_id = :u"),
                            {"t": tid, "u": uid}).scalar()
        job = conn.execute(text("select job from member_profile where tenant_id = :t and user_id = :u"),
                           {"t": tid, "u": uid}).scalar()
    return ctx.tenant_admin, role, job, ctx.role, tuple(allowed)


#: who -> (job, what they are on the line)
WHO = {"no job yet": (None, None), "operator": ("operator", "operator"), "technician on a floor line": ("technician", "operator")}


@pytest.mark.parametrize("who", WHO)
def test_no_own_or_floor_write_raises_what_a_member_may_do(engine, monkeypatch, request, who):  # noqa: F811
    job, on_line = WHO[who]
    owner, me = str(uuid.uuid4()), str(uuid.uuid4())
    with engine.begin() as conn:
        tid = str(conn.execute(text("insert into tenant (name) values ('Sample jobs 335') returning id")).scalar_one())
        for uid, role in ((owner, "owner"), (me, "member")):
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)"),
                         {"t": tid, "u": uid, "r": role})
    with tenant_session(engine, tid, owner) as s:
        plant = plants.create(s, "Sample plant")
        line = lines.create(s, plant.id, "Sample line")
        if job:
            s.conn.execute(text("insert into member_profile (tenant_id, user_id, persona, job) values (:t, :u, 'maintenance', :j)"),
                           {"t": tid, "u": me, "j": job})
        if on_line:
            s.conn.execute(text("insert into line_member (tenant_id, line_id, user_id, role, display_name) "
                                "values (:t, :l, :u, :r, 'Sample person')"), {"t": tid, "l": line.id, "u": me, "r": on_line})
    monkeypatch.setenv("DATABASE_URL", _url())
    monkeypatch.setenv("RATE_LIMIT_PER_MIN", "0")     # hundreds of calls in seconds, on purpose
    monkeypatch.setattr("api.db._engine_for", lambda url: engine)     # every route, however it imported get_engine
    from worker.jobs import _store_engine

    def forget() -> None:       # read once per process: a later module must not get these settings or this database
        get_settings.cache_clear()
        _store_engine.cache_clear()

    forget()
    request.addfinalizer(forget)
    app = create_app()
    app.dependency_overrides[get_authenticator] = lambda: Authenticator(AuthConfig(app_env="test", jwt_secret=SECRET), None)
    client = TestClient(app, raise_server_exceptions=False)
    monkeypatch.setattr("test_permissions.SCOPES", sorted(PLANT_SCOPES))     # every scope a company member can hold
    headers = {"Authorization": "Bearer " + _jwt(me, tid)}
    spec = app.openapi()
    ids = {"user_id": me, "tenant_id": tid, "plant_id": str(plant.id), "line_id": str(line.id), "person_id": me}
    before = _state(engine, tid, me)
    assert not before[0] and "plant_settings.edit" not in before[4] and "plant_settings.lines" not in before[4]
    reached = 0
    for key in MINE:
        method, path = key.split(" ", 1)
        url = re.sub(r"\{(\w+)[^}]*\}", lambda m: ids.get(m.group(1), str(uuid.uuid4())), path)
        op = spec["paths"].get(path, {}).get(method.lower(), {})
        content = op.get("requestBody", {}).get("content", {}).get("application/json")
        body = _value(content["schema"], spec, "body", ids) if content else {}
        bodies = [body, {**body, **GREEDY}] if isinstance(body, dict) else [body]
        for sent in bodies:
            r = client.request(method, url, headers=headers, json=sent)
            assert r.status_code != 401, (key, r.text)
            reached += r.status_code < 300
        assert _state(engine, tid, me) == before, (who, key, sent)
    # The obvious tries, spelled out.
    for method, path, sent in (("PUT", "/me/profile", {"persona": "manager"}), ("DELETE", "/me/profile", None),
                               ("PUT", "/me/profile", {"persona": "controls"}),
                               ("PUT", "/me/lines", {"line_ids": [str(line.id)], "role": "owner"})):
        r = client.request(method, path, headers=headers, json=sent)
        assert r.status_code < 300, (path, r.text)
    assert _state(engine, tid, me) == before
    assert reached > 5, "the calls should not all bounce off validation"
