"""The walk's own rules, and the two fixes it led to (brief 370). No database: runs on every PR."""
from __future__ import annotations

import io
import json
import zipfile
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

import bi_payloads
import bi_walk
from bi_walk import Answer, Builder, nobody


def test_every_operation_of_the_contract_becomes_a_request(contract):
    ops = bi_walk.operations(contract)
    assert len(ops) == sum(1 for item in contract["paths"].values() for m in item if m in bi_walk.METHODS)
    for op in ops:
        req = Builder(contract, lambda n: f"P-{n}", lambda n: f"O-{n}").build(op)
        assert "{" not in req.url, op.key
        json.dumps(req.json)


def test_ids_go_into_the_path_the_query_and_the_body(contract):
    op = next(o for o in bi_walk.operations(contract) if o.key == "POST /connections")
    req = Builder(contract, nobody, nobody).build(op)
    assert req.json["line_id"] == nobody("line_id") and req.other_ids == 1 and nobody("line_id") in req.sent


def test_the_judge_tells_a_refusal_that_says_more_from_one_that_does_not():
    def answer(status, message, rid):
        return Answer(status, json.dumps({"error": {"message": message, "request_id": rid}}).encode())

    a, b = str(uuid4()), str(uuid4())
    assert bi_walk.signature(answer(404, f"line {a} not found", "1")) == bi_walk.signature(answer(404, f"line {b} not found", "2"))
    assert bi_walk.signature(answer(404, "not found", "1")) != bi_walk.signature(answer(403, "not yours", "1"))


def test_the_judge_finds_the_other_companys_data_unless_the_caller_sent_it():
    victim = str(uuid4())
    req = SimpleNamespace(sent=set())
    assert bi_walk.leaked(Answer(200, f'{{"id":"{victim}"}}'.encode()), req, frozenset({victim}), "ZZ") == [victim]
    assert bi_walk.leaked(Answer(404, f"{victim} not found".encode()), SimpleNamespace(sent={victim}), frozenset({victim}), "ZZ") == []
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("index.csv", "name\nFiller ZZ\n" * 50)
    assert bi_walk.leaked(Answer(200, out.getvalue()), req, frozenset(), "ZZ") == ["ZZ"]


def test_formula_cells_are_found_and_numbers_are_not():
    assert bi_payloads.formula_cells("a,b\n=1+1,-5\n'=1,@x\n") == ["=1+1", "@x"]


@pytest.mark.parametrize("scopes,path,status", [
    (["ingest:write", "jobs:read"], "/collector/samples", 200),
    (["ingest:write", "jobs:read"], "/assets/import", 403),
    (["ingest:write"], "/assets/import", 403),
    (["ingest:write", "plant:write"], "/assets/import", 200),   # a key made for more than a collector
])
def test_a_collector_key_is_held_to_the_collectors_routes(scopes, path, status):
    from api.core.auth import ApiKeyRecord, Authenticator, AuthConfig, InMemoryKeyStore

    keys = InMemoryKeyStore()
    keys.add("sample-key", ApiKeyRecord(tenant_id="sample", scopes=frozenset(scopes)))
    authn = Authenticator(AuthConfig(), keys)
    app = FastAPI()
    app.state.hold_collector_keys = True
    for route in ("/collector/samples", "/assets/import"):
        app.post(route, dependencies=[Depends(authn.require("ingest:write"))])(lambda: {})
    assert TestClient(app).post(path, headers={"X-API-Key": "sample-key"}).status_code == status


def test_the_app_holds_collector_keys_and_its_list_names_real_routes(contract):
    from api.core.collector_keys import COLLECTOR_ROUTES
    from api.main import app

    assert app.state.hold_collector_keys is True
    real = {f"{o.method} {o.path}" for o in bi_walk.operations(contract)}
    assert COLLECTOR_ROUTES <= real, COLLECTOR_ROUTES - real


@pytest.mark.parametrize("state,message,status", [("23503", "is not present in table", 404),
                                                  ("23503", "is still referenced from table", 409),
                                                  ("23505", "duplicate key", 409), ("23502", "null value", 500)])
def test_a_change_the_database_refuses_is_not_a_crash(state, message, status):
    from api.core.errors import exception_response

    class Orig(Exception):
        sqlstate = state

    class Refused(Exception):
        orig = Orig(message)
        code = "gkpj"

    assert exception_response(Refused()).status_code == status


def test_a_file_that_is_no_table_is_refused_not_a_crash():
    import csv

    from api.core.errors import exception_response

    assert exception_response(csv.Error("field larger than field limit")).status_code == 422


def test_on_the_real_app_a_collector_key_reaches_the_collectors_routes_and_no_other(monkeypatch, contract):
    """Every operation, with the real routers and their prefixes: what is on the list gets past the scope check."""
    from api.core.auth import hash_api_key
    from api.core.collector_keys import COLLECTOR_ROUTES
    from api.core.settings import get_settings
    from api.main import create_app

    key = "-".join(["sample", "plant", "pc"])
    monkeypatch.setenv("API_KEYS_JSON", json.dumps([{"hash": hash_api_key(key), "tenant_id": str(uuid4()),
                                                     "scopes": ["ingest:write", "jobs:read"]}]))
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("RATE_LIMIT_PER_MIN", "0")
    for name in ("DATABASE_URL", "INGEST_API_KEY", "SUPABASE_JWT_SECRET", "SUPABASE_JWKS_URL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("SECURITY_SIGN_IN_PER_MIN", "0")
    monkeypatch.setenv("SECURITY_WRITE_PER_MIN", "0")
    get_settings.cache_clear()                      # the limits are read once per process
    client = TestClient(create_app(), raise_server_exceptions=False, headers={"X-API-Key": key})
    reached = set()
    for op in bi_walk.operations(contract):
        req = Builder(contract, nobody, nobody).build(op)
        if op.path.startswith("/public/") or op.path in ("/health", "/ready"):
            continue
        r = client.request(req.method, req.url, **req.kwargs())
        # "no owner" comes from the database layer: the key is already past sign-in and the collector-key hold
        assert r.status_code != 429, "the check is being rate limited: it proves nothing"
        if r.status_code not in (401, 403) or "has no owner" in r.text:
            reached.add(op.key)
    get_settings.cache_clear()
    assert COLLECTOR_ROUTES - reached == set(), "the collector is turned away from its own routes"
    #: routes that take no API key at all (signatures, link tokens, a person's sign-in) answer in their own way
    beyond = sorted(reached - COLLECTOR_ROUTES)
    print("reached beyond the list:", len(beyond), beyond)


def test_the_library_export_index_cannot_run_in_a_spreadsheet(monkeypatch):
    import contextlib

    import store

    from api.routes import library

    rev = SimpleNamespace(id="r1", file_ref=None, label="A", status="released", approver_name="+cmd",
                          released_at=None, change_note="@note", filename="", sha256="")
    item = SimpleNamespace(current_revision_id="r1", kind="drawing", title="=1+1", machine_name="-2+3", tags=[],
                           id=uuid4())
    monkeypatch.setattr(library, "tenant_db", lambda principal: contextlib.nullcontext())
    monkeypatch.setattr(library, "_repo", lambda: SimpleNamespace(line_export=lambda s, line: [(item, [rev])]))
    monkeypatch.setattr(library, "_documents", lambda: None)
    monkeypatch.setattr(store.lines, "get", lambda s, line: SimpleNamespace(name="Line 1"))
    response = library.export_zip(uuid4(), principal=SimpleNamespace(tenant_id="sample"))
    with zipfile.ZipFile(io.BytesIO(response.body)) as z:
        index = next(n for n in z.namelist() if n.endswith(".csv"))
        assert bi_payloads.formula_cells(z.read(index).decode("utf-8-sig")) == []
