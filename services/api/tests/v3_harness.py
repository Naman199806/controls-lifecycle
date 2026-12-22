"""In-memory stand-in for the store repos, plus an app harness for the v3 routers.

The fake keeps rows per tenant so isolation is observable, uses offset cursors and
raises the real store errors. DB-backed tests (tests/test_v3_db.py) cover the real store.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any
from types import SimpleNamespace
from uuid import UUID, uuid4

import store
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.core.auth import Principal
from api.core.errors import ErrorMiddleware, install_error_handlers

TENANT_A = "00000000-0000-0000-0000-0000000000a1"
TENANT_B = "00000000-0000-0000-0000-0000000000b2"
USER_A = "00000000-0000-0000-0000-00000000aaaa"
USER_B = "00000000-0000-0000-0000-00000000bbbb"
ALL_SCOPES = frozenset({"plant:read", "plant:write", "ingest:write", "inventory:write"})


def principal(tenant=TENANT_A, user=USER_A, scopes=ALL_SCOPES) -> Principal:
    return Principal(kind="user", user_id=user, tenant_id=tenant, scopes=scopes)


@dataclass
class Row:
    id: UUID
    tenant: str
    data: dict[str, Any]

    def __getattr__(self, name):
        try:
            return self.__dict__["data"][name]
        except KeyError:
            raise AttributeError(name) from None


@dataclass
class FakeSession:
    tenant_id: str
    user_id: str


@dataclass
class FakeDB:
    tables: dict[str, list[Row]] = field(default_factory=dict)

    def insert(self, s, table, **data) -> Row:
        row = Row(id=uuid4(), tenant=s.tenant_id, data=data)
        self.tables.setdefault(table, []).append(row)
        return row

    def visible(self, s, table, **where) -> list[Row]:
        return [
            r for r in self.tables.get(table, [])
            if r.tenant == s.tenant_id and all(str(r.data.get(k)) == str(v) for k, v in where.items())
        ]

    def get(self, s, table, id_) -> Row:
        for r in self.visible(s, table):
            if str(r.id) == str(id_):
                return r
        raise store.StoreNotFound(f"{table} {id_} not found")

    @staticmethod
    def page(rows, cursor, limit):
        limit = limit or 50
        try:
            start = int(cursor) if cursor else 0
        except ValueError:
            raise store.StoreInvalidCursor("bad cursor") from None
        chunk = rows[start:start + limit]
        nxt = str(start + limit) if start + limit < len(rows) else None
        return store.Page(items=chunk, next_cursor=nxt)


class _Repo:
    def __init__(self, db: FakeDB):
        self.db = db


class Plants(_Repo):
    def create(self, s, name):
        return self.db.insert(s, "plant", name=name)

    def get(self, s, id_):
        return self.db.get(s, "plant", id_)

    def list(self, s, cursor=None, limit=None):
        return self.db.page(self.db.visible(s, "plant"), cursor, limit)


class Lines(_Repo):
    def create(self, s, plant_id, name):
        return self.db.insert(s, "line", plant_id=plant_id, name=name)

    def get(self, s, id_):
        return self.db.get(s, "line", id_)

    def list(self, s, plant_id=None, cursor=None, limit=None):
        where = {"plant_id": plant_id} if plant_id else {}
        return self.db.page(self.db.visible(s, "line", **where), cursor, limit)


def _opt(v):
    v = None if v is None else str(v).strip()
    return v or None


class Machines(_Repo):
    """Mirrors store.machines: category is a taxonomy key (default 'other'), oem/model trimmed text."""

    def create(self, s, line_id, name, *, criticality=None, downtime_cost_per_hour=None, category=None,
               oem=None, model=None):
        from store.machines import normalize_category
        cat = "other" if category is None else normalize_category(category)
        return self.db.insert(s, "machine", line_id=line_id, name=name, criticality=criticality,
                              downtime_cost_per_hour=downtime_cost_per_hour, category=cat, oem=_opt(oem),
                              model=_opt(model))

    def update(self, s, id_, **fields):
        from store.machines import normalize_category
        row = self.db.get(s, "machine", id_)
        if "category" in fields:
            fields["category"] = normalize_category(fields["category"])
        for k in ("oem", "model"):
            if k in fields:
                fields[k] = _opt(fields[k])
        row.data.update(fields)
        return row

    def get(self, s, id_):
        return self.db.get(s, "machine", id_)

    def list(self, s, line_id=None, cursor=None, limit=None):
        where = {"line_id": line_id} if line_id else {}
        return self.db.page(self.db.visible(s, "machine", **where), cursor, limit)


class Devices(_Repo):
    def upsert_from_ingest(self, s, machine_id, document_id, devices, *, source=None):
        out = []
        for d in devices:
            existing = [r for r in self.db.visible(s, "device", machine_id=machine_id)
                        if r.device.name == d.name]
            if existing:
                existing[0].data.update(device=d, source_document_id=document_id, source=source)
                out.append(existing[0])
            else:
                out.append(self.db.insert(s, "device", machine_id=machine_id, device=d, source=source,
                                          source_document_id=document_id))
        return out

    def get(self, s, id_):
        return self.db.get(s, "device", id_)

    def list_by_machine(self, s, machine_id, cursor=None, limit=None):
        return self.db.page(self.db.visible(s, "device", machine_id=machine_id), cursor, limit)


class Storeroom(_Repo):
    def create(self, s, name, plant_id=None):
        return self.db.insert(s, "storeroom", name=name, plant_id=plant_id)

    def get(self, s, id_):
        return self.db.get(s, "storeroom", id_)

    def replace_items(self, s, storeroom_id, items, *, document_id=None):
        rows = self.db.tables.setdefault("storeroom_item", [])
        rows[:] = [r for r in rows if not (r.tenant == s.tenant_id and str(r.storeroom_id) == str(storeroom_id))]
        for it in items:
            self.db.insert(s, "storeroom_item", storeroom_id=storeroom_id, item=it)
        return len(items)

    def list(self, s, storeroom_id, cursor=None, limit=None):
        return self.db.page(self.db.visible(s, "storeroom_item", storeroom_id=storeroom_id), cursor, limit)


def install_fake_store(monkeypatch) -> FakeDB:
    db = FakeDB()
    monkeypatch.setattr(store, "ai_switch", SimpleNamespace(is_off=lambda s, tenant_id: False), raising=False)  # brief 321
    monkeypatch.setattr(store, "plants", Plants(db))
    monkeypatch.setattr(store, "lines", Lines(db))
    monkeypatch.setattr(store, "machines", Machines(db))
    monkeypatch.setattr(store, "devices", Devices(db))
    monkeypatch.setattr(store, "storeroom", Storeroom(db))

    @contextmanager
    def fake_tenant_session(engine, tenant_id, user_id):
        yield FakeSession(tenant_id=tenant_id, user_id=user_id)

    monkeypatch.setattr(store, "tenant_session", fake_tenant_session)
    monkeypatch.setattr("api.db.get_engine", lambda: object())
    return db


class AsUser:
    """Mutable principal holder so one client can act as different tenants."""

    def __init__(self):
        self.current = principal()


def make_client(*routers) -> tuple[TestClient, AsUser]:
    """App with the given routers; every `principal` dependency resolves to AsUser.current."""
    app = FastAPI()
    install_error_handlers(app)
    app.add_middleware(ErrorMiddleware)
    who = AsUser()
    for r in routers:
        for route in r.routes:
            dependant = getattr(route, "dependant", None)
            for dep in getattr(dependant, "dependencies", []):
                if dep.name == "principal":
                    app.dependency_overrides[dep.call] = lambda: who.current
        app.include_router(r)
    return TestClient(app, raise_server_exceptions=False), who
