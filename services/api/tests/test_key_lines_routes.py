"""A plant PC key opens its own lines (brief 371), with fakes: no database. tests/e2e/test_key_lines.py runs it on one."""
from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api import key_lines
from api.core import people
from api.core.auth import AuthConfig, Authenticator, Principal, get_authenticator
from api.core.collector_keys import allowed
from api.core.errors import install_error_handlers
from api.routes import api_keys as routes
from api.routes import jobs
from store import api_keys
from store.errors import StoreNotFound

TENANT, USER = str(uuid4()), str(uuid4())
MINE, OTHER = uuid4(), uuid4()


def tied(*lines):
    return SimpleNamespace(line_ids=frozenset(str(x) for x in lines), key_id=str(uuid4()))


class Connections:
    def __init__(self, line_id):
        self.line_id = line_id

    def get(self, s, connection_id):
        return SimpleNamespace(line_id=self.line_id)


def test_a_connection_of_another_line_is_not_found():
    cid = uuid4()
    key_lines.connection(Connections(MINE), None, tied(MINE), cid)
    key_lines.connection(Connections(OTHER), None, SimpleNamespace(), cid)       # a key with no list
    with pytest.raises(StoreNotFound) as refused:
        key_lines.connection(Connections(OTHER), None, tied(MINE), cid)
    assert str(refused.value.message) == f"connection {cid} not found"


def test_a_machine_of_another_line_is_not_found_and_sends_are_noted(monkeypatch):
    from store import machines

    noted = []
    monkeypatch.setattr(machines, "get", lambda s, machine_id: SimpleNamespace(line_id=MINE))
    monkeypatch.setattr(api_keys, "note_sent", lambda s, key, line: noted.append((key, line)))
    mid = uuid4()
    mine = tied(MINE)
    key_lines.machine(None, mine, mid)
    key_lines.sent_for_machine(None, mine, mid)
    key_lines.sent_for_connection(Connections(OTHER), None, mine, uuid4())
    key_lines.sent_for_machine(None, SimpleNamespace(), mid)                      # an env key has no id to note
    assert noted == [(UUID(mine.key_id), MINE), (UUID(mine.key_id), OTHER)]
    with pytest.raises(StoreNotFound):
        key_lines.machine(None, tied(OTHER), mid)
    assert key_lines.site(None, SimpleNamespace(), "sample-pc")
    monkeypatch.setattr(api_keys, "may_use_site", lambda s, key, lines, name: name == "sample-pc")
    assert key_lines.site(None, mine, "sample-pc") and not key_lines.site(None, mine, "sample-other")


def test_a_tied_key_cannot_read_a_file():
    assert allowed("POST", "/ingest/file") and not allowed("POST", "/ingest/file", tied=True)
    assert allowed("POST", "/jobs/ingest", tied=True)


def test_only_a_member_can_be_named_and_who_is_already_there_stays(monkeypatch):
    member, outsider = str(uuid4()), str(uuid4())
    monkeypatch.setattr(people, "members_among", lambda s, ids: ids & {member})
    people.require_members(None, [member, None])
    people.require_members(None, [outsider], keep=[outsider])
    with pytest.raises(StoreNotFound):
        people.require_members(None, [member, outsider])


class Repo:
    def __init__(self):
        self.rows, self.sent = {}, {}

    def create(self, tenant_id, user_id, name, scopes, line_ids=None):
        key = api_keys.generate_key()
        row = api_keys.ApiKey(id=uuid4(), tenant_id=UUID(tenant_id), name=name, prefix=key[:8], scopes=tuple(scopes),
                              created_by=UUID(user_id), created_at=datetime.now(timezone.utc),
                              line_ids=None if line_ids is None else tuple(line_ids))
        self.rows[row.id] = row
        return row, key

    def get(self, tenant_id, user_id, key_id):
        return self.rows[key_id]

    def set_lines(self, tenant_id, user_id, key_id, line_ids):
        from dataclasses import replace

        if OTHER in line_ids:
            raise StoreNotFound("Line not found", details={"table": "line"})
        self.rows[key_id] = replace(self.rows[key_id], line_ids=tuple(line_ids))
        return self.rows[key_id]

    def sent_lines(self, tenant_id, user_id, key_ids):
        return {k: self.sent[k] for k in key_ids if k in self.sent}

    def list(self, tenant_id, user_id, cursor, limit):
        return SimpleNamespace(items=list(self.rows.values()), next_cursor=None)


class Owner(Authenticator):
    def __init__(self):
        super().__init__(AuthConfig(), None)

    def authenticate(self, request):
        return Principal("user", USER, TENANT, frozenset({"admin"}))


@pytest.fixture
def web():
    app = FastAPI()
    install_error_handlers(app)
    app.include_router(routes.router)
    repo = Repo()
    app.dependency_overrides[get_authenticator] = lambda: Owner()
    app.dependency_overrides[routes.get_api_key_repo] = lambda: repo
    return SimpleNamespace(client=TestClient(app), repo=repo)


def test_a_collector_key_is_made_with_its_lines(web):
    scopes = ["ingest:write", "jobs:read"]
    assert web.client.post("/api-keys", json={"name": "pc", "scopes": scopes}).status_code == 422
    assert web.client.post("/api-keys", json={"name": "bi", "scopes": ["read"],
                                              "line_ids": [str(MINE)]}).status_code == 422
    made = web.client.post("/api-keys", json={"name": "pc", "scopes": scopes, "line_ids": [str(MINE)]})
    assert made.status_code == 201
    record = made.json()["record"]
    assert record["collector"] and record["line_ids"] == [str(MINE)] and not record["opens_every_line"]


def test_an_old_key_is_marked_and_tied(web):
    old, _ = web.repo.create(TENANT, USER, "old pc", ["ingest:write"])
    script, _ = web.repo.create(TENANT, USER, "script", ["read"])
    web.repo.sent[old.id] = (MINE,)
    items = {k["name"]: k for k in web.client.get("/api-keys").json()["items"]}
    assert items["old pc"]["opens_every_line"] and items["old pc"]["sent_line_ids"] == [str(MINE)]
    assert not items["script"]["opens_every_line"] and not items["script"]["collector"]
    tie = web.client.patch(f"/api-keys/{old.id}", json={"line_ids": [str(MINE)]})
    assert tie.status_code == 200 and tie.json()["line_ids"] == [str(MINE)]
    assert web.client.patch(f"/api-keys/{script.id}", json={"line_ids": [str(MINE)]}).status_code == 422
    assert web.client.patch(f"/api-keys/{old.id}", json={"line_ids": []}).status_code == 422
    gone = web.client.patch(f"/api-keys/{old.id}", json={"line_ids": [str(OTHER)]})
    assert gone.status_code == 404 and gone.json()["detail"] == "Line not found"


def test_a_tied_key_reads_only_its_own_jobs(monkeypatch):
    from jobqueue import set_dispatcher
    from jobqueue.status import MemoryJobStore, set_store

    set_store(MemoryJobStore())
    set_dispatcher(lambda *a, **k: None)
    sent = {}
    monkeypatch.setattr(jobs, "_note_job", lambda p, job_id: sent.__setitem__(job_id, p.key_id))
    monkeypatch.setattr(jobs, "_sent_by", lambda p, job_id: sent.get(job_id) == p.key_id)
    monkeypatch.setattr(jobs, "_store_document", lambda data, filename, tenant: "sample-ref")
    who = {}

    class Key(Authenticator):
        def authenticate(self, request):
            return who["now"]

    app = FastAPI()
    install_error_handlers(app)
    app.include_router(jobs.router)
    app.dependency_overrides[get_authenticator] = lambda: Key(AuthConfig(), None)
    client = TestClient(app)
    first, second = (Principal("service", USER, TENANT, frozenset({"ingest:write", "jobs:read"}), key_id=str(uuid4()),
                               line_ids=frozenset({str(MINE)})) for _ in range(2))
    ids = []
    for key in (first, second):
        who["now"] = key
        r = client.post("/jobs/ingest", files={"file": ("sample.csv", b"a\n")}, headers={"Idempotency-Key": "same"})
        ids.append(r.json()["job_id"])
    assert ids[0] != ids[1]                       # the same file from another key is that key's own job
    assert client.get(f"/jobs/{ids[1]}").status_code == 200
    assert client.get(f"/jobs/{ids[0]}").status_code == 404
    set_dispatcher(None)
