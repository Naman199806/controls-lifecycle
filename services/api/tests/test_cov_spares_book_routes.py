"""Coverage for api.routes.spares_book over an in-memory store.spares_book (tenant-keyed). The SQL itself is covered by
packages/store/tests/test_spares_book_db.py."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace as N
from uuid import uuid4

import pytest
import store
import store.spares_book as sbk
from store.errors import StoreInvalidInput, StoreNotFound

from api.routes import spares_book as routes
from v3_harness import AsUser, FakeSession, TENANT_B, USER_B, principal
from cov267_api import make_client

NOW = datetime(2026, 12, 8, 14, 0, tzinfo=timezone.utc)
PLANT, LINE, MACHINE = uuid4(), uuid4(), uuid4()
TENANT_OF = {}


class Sess(FakeSession):
    @property
    def conn(self):
        class C:
            @contextmanager
            def begin_nested(self_inner):
                yield

        return C()


class Fake:
    def __init__(self):
        self.parts, self.stock, self.res, self.moves = {}, {}, {}, {}

    def _own(self, s, id_):
        if TENANT_OF.get(id_) != s.tenant_id:
            raise StoreNotFound("not found")

    def bom_list(self, s, machine_id):
        self._own(s, machine_id)
        return [p for p in self.parts.values() if p.machine_id == machine_id]

    def bom_add(self, s, machine_id, catalog_number, *, vendor="", description=None, qty_installed=1, critical=False,
                source="manual"):
        self._own(s, machine_id)
        if catalog_number.strip() == "" or catalog_number.upper() == "BAD":
            raise StoreInvalidInput("bad catalog number")
        base, _, series = catalog_number.partition("/")
        p = sbk.MachinePart(id=uuid4(), machine_id=machine_id, vendor=vendor, raw_catalog_number=catalog_number,
                            catalog_number=base, series=series or None, description=description,
                            qty_installed=int(qty_installed), critical=critical, source=source)
        self.parts[p.id] = p
        TENANT_OF[p.id] = s.tenant_id
        return p

    def bom_update(self, s, part_id, **fields):
        self._own(s, part_id)
        p = self.parts[part_id]
        self.parts[part_id] = sbk.MachinePart(**{**p.__dict__, **{k: v for k, v in fields.items() if v is not None}})
        return self.parts[part_id]

    def bom_remove(self, s, part_id):
        self._own(s, part_id)
        del self.parts[part_id]

    def where_used(self, s, catalog_number, *, plant_id=None):
        return [sbk.WhereUsed(p.machine_id, "Filler", LINE, "Line 4", PLANT, p.qty_installed, p.critical)
                for p in self.parts.values() if p.catalog_number == catalog_number.split("/")[0]
                and TENANT_OF[p.id] == s.tenant_id]

    def line_parts(self, s, line_id):
        self._own(s, line_id)
        return [sbk.LinePartRow(machine_id=p.machine_id, machine_name="Filler", criticality=5, vendor=p.vendor,
                                raw_catalog_number=p.raw_catalog_number, catalog_number=p.catalog_number, series=p.series,
                                qty_installed=p.qty_installed, critical=True, lifecycle_status="active",
                                lifecycle_source_url=None) for p in self.parts.values() if TENANT_OF[p.id] == s.tenant_id]

    def _stock(self, s, st_id):
        if TENANT_OF.get(st_id) != s.tenant_id:
            raise StoreNotFound("stock not found")
        return self.stock[st_id]

    def _reserved(self, st_id):
        return sum(r.qty for r in self.res.values() if r.stock_id == st_id and r.status == "reserved")

    def stock_list(self, s, plant_id):
        self._own(s, plant_id)
        return [self._with(st) for st in self.stock.values() if st.plant_id == plant_id]

    def _with(self, st):
        return sbk.Stock(**{**st.__dict__, "reserved": self._reserved(st.id)})

    def stock_set(self, s, plant_id, catalog_number, *, on_hand=None, min_qty=None, max_qty=None, set_max=False, bin=None,
                  unit_cost=None, lead_time_days=None, vendor=None, description=None):
        self._own(s, plant_id)
        if catalog_number.upper() == "BAD":
            raise StoreInvalidInput("bad catalog number")
        base, _, series = catalog_number.partition("/")
        for st in self.stock.values():
            if st.plant_id == plant_id and st.catalog_number == base and (st.series or "") == series:
                new = sbk.Stock(**{**st.__dict__, "on_hand": st.on_hand if on_hand is None else on_hand,
                                   "min_qty": st.min_qty if min_qty is None else min_qty,
                                   "max_qty": max_qty if set_max else st.max_qty, "bin": bin or st.bin})
                self.stock[st.id] = new
                return self._with(new)
        st = sbk.Stock(id=uuid4(), plant_id=plant_id, vendor=vendor or "", raw_catalog_number=catalog_number, catalog_number=base,
                       series=series or None, description=description, on_hand=on_hand or 0, reserved=0, min_qty=min_qty or 0,
                       max_qty=max_qty, bin=bin, unit_cost=unit_cost, lead_time_days=lead_time_days, updated_at=NOW)
        self.stock[st.id] = st
        TENANT_OF[st.id] = s.tenant_id
        return st

    def stock_import(self, s, plant_id, items):
        written, rejected = 0, []
        for it in items:
            if (it["catalog_number"] or "").upper() == "BAD":
                rejected.append({"row": it["row"], "reason": "bad catalog number"})
            else:
                self.stock_set(s, plant_id, it["catalog_number"], on_hand=int(it.get("on_hand") or 0),
                               min_qty=int(it.get("min_qty") or 0))
                written += 1
        return written, rejected

    def movements(self, s, stock_id):
        self._stock(s, stock_id)
        return [sbk.Movement(uuid4(), "count", 3, 3, None, "first count", NOW)]

    def reserve(self, s, stock_id, ref, qty):
        st = self._stock(s, stock_id)
        if qty > st.on_hand - self._reserved(stock_id):
            raise StoreInvalidInput("not enough available")
        r = sbk.Reservation(uuid4(), st.plant_id, stock_id, st.catalog_number, st.series, st.bin, ref, qty, "reserved", NOW, None)
        self.res[r.id] = r
        TENANT_OF[r.id] = s.tenant_id
        return r

    def release(self, s, rid):
        self._own(s, rid)
        r = self.res[rid]
        self.res[rid] = sbk.Reservation(**{**r.__dict__, "status": "released", "closed_at": NOW})
        return self.res[rid]

    def close_order(self, s, ref):
        out = []
        for rid, r in list(self.res.items()):
            if r.work_order_ref == ref and TENANT_OF[rid] == s.tenant_id and r.status == "reserved":
                self.res[rid] = sbk.Reservation(**{**r.__dict__, "status": "consumed", "closed_at": NOW})
                out.append(self.res[rid])
        return out

    def reservations_for_order(self, s, ref):
        return [r for rid, r in self.res.items() if r.work_order_ref == ref and TENANT_OF[rid] == s.tenant_id]

    def reservations_for_plant(self, s, plant_id, *, open_only=True):
        self._own(s, plant_id)
        return [r for r in self.res.values() if r.plant_id == plant_id and (not open_only or r.status == "reserved")]


@pytest.fixture
def env(monkeypatch):
    fake = Fake()
    TENANT_OF.clear()
    from v3_harness import TENANT_A
    TENANT_OF.update({PLANT: TENANT_A, LINE: TENANT_A, MACHINE: TENANT_A})
    for name in [n for n in dir(Fake) if not n.startswith("_") and hasattr(sbk, n)]:
        monkeypatch.setattr(sbk, name, getattr(fake, name))

    @contextmanager
    def ts(engine, t, u):
        yield Sess(tenant_id=t, user_id=u)

    monkeypatch.setattr(store, "tenant_session", ts)
    monkeypatch.setattr("api.db.get_engine", lambda: object())

    def get_plant(s, pid):
        fake._own(s, pid)
        return N(id=pid, name="Plant 2 / East!")

    def get_line(s, lid):
        fake._own(s, lid)
        return N(id=lid, name="Line 4", plant_id=PLANT)

    monkeypatch.setattr(store, "plants", N(get=get_plant))
    monkeypatch.setattr(store, "lines", N(get=get_line))
    c, who = make_client(routes.router)
    return c, who, fake


def csv_file(text, name="parts.csv"):
    return {"file": (name, text.encode(), "text/csv")}


def test_bom_crud(env):
    c, _, _ = env
    r = c.post(f"/machines/{MACHINE}/parts", json={"catalog_number": "1756-L61/B", "vendor": "Rockwell Automation",
                                                    "qty_installed": 2, "critical": True})
    assert r.status_code == 201, r.text
    pid = r.json()["id"]
    assert r.json()["series"] == "B" and r.json()["base_catalog_number"] == "1756-L61"
    assert [p["id"] for p in c.get(f"/machines/{MACHINE}/parts").json()] == [pid]
    assert c.patch(f"/machine-parts/{pid}", json={"qty_installed": 3, "critical": False}).json()["qty_installed"] == 3
    assert c.delete(f"/machine-parts/{pid}").status_code == 204
    assert c.get(f"/machines/{MACHINE}/parts").json() == []


def test_bom_errors(env):
    c, who, _ = env
    assert c.post(f"/machines/{MACHINE}/parts", json={"catalog_number": ""}).status_code == 422
    assert c.post(f"/machines/{MACHINE}/parts", json={"catalog_number": "X", "qty_installed": 0}).status_code == 422
    assert c.post(f"/machines/{MACHINE}/parts", json={"catalog_number": "X", "source": "weird"}).status_code == 422
    assert c.post(f"/machines/{MACHINE}/parts", json={"catalog_number": "BAD"}).status_code == 422
    assert c.post(f"/machines/{uuid4()}/parts", json={"catalog_number": "X"}).status_code == 404
    assert c.patch(f"/machine-parts/{uuid4()}", json={}).status_code == 404
    assert c.delete(f"/machine-parts/{uuid4()}").status_code == 404
    pid = c.post(f"/machines/{MACHINE}/parts", json={"catalog_number": "A1"}).json()["id"]
    who.current = principal(tenant=TENANT_B, user=USER_B)
    assert c.get(f"/machines/{MACHINE}/parts").status_code == 404
    assert c.patch(f"/machine-parts/{pid}", json={"critical": True}).status_code == 404
    assert c.delete(f"/machine-parts/{pid}").status_code == 404
    who.current = principal(scopes=frozenset({"plant:read"}))
    assert c.post(f"/machines/{MACHINE}/parts", json={"catalog_number": "A2"}).status_code == 403
    assert c.patch(f"/machine-parts/{pid}", json={}).status_code == 403
    assert c.delete(f"/machine-parts/{pid}").status_code == 403
    who.current = principal(scopes=frozenset({"ingest:write"}))
    assert c.get(f"/machines/{MACHINE}/parts").status_code == 403


def test_import_parts(env):
    c, _, _ = env
    body = "Part Number,Manufacturer,Qty,Critical\n1756-L61,Rockwell,2,yes\n,,,\nBAD,x,1,no\n1756-IB16,Rockwell,,\n"
    r = c.post(f"/machines/{MACHINE}/parts/import", files=csv_file(body))
    assert r.status_code == 200, r.text
    assert r.json()["written"] == 2 and r.json()["rejected"] == [{"row": 4, "reason": "bad catalog number"}]
    assert c.post(f"/machines/{MACHINE}/parts/import", files=csv_file("a", "parts.txt")).status_code == 415
    assert c.post(f"/machines/{MACHINE}/parts/import", files=csv_file("")).status_code == 422
    assert c.post(f"/machines/{MACHINE}/parts/import", files=csv_file("foo,bar\n1,2\n")).status_code == 422
    assert c.post(f"/machines/{uuid4()}/parts/import", files=csv_file("part\nA\n")).status_code == 404


def test_read_csv_limits():
    with pytest.raises(Exception) as e:
        routes._read_csv(b"x" * (routes.MAX_CSV_BYTES + 1), ("catalog_number",))
    assert e.value.status_code == 413
    many = "part\n" + "A\n" * (routes.MAX_CSV_ROWS + 1)
    with pytest.raises(Exception) as e:
        routes._read_csv(many.encode(), ("catalog_number",))
    assert e.value.status_code == 422
    rows = routes._read_csv(b"part,on_hand,min,unit_cost\nA,3\n", ("catalog_number", "on_hand", "min_qty", "unit_cost"))
    assert rows == [{"row": 2, "catalog_number": "A", "on_hand": "3", "min_qty": None, "unit_cost": None}]
    assert routes._yes(" Yes ") and not routes._yes(None) and routes._norm_header(" Part No. ") == "part_no"


def test_stock_set_list_import_and_movements(env):
    c, who, _ = env
    r = c.put(f"/plants/{PLANT}/spares/stock", json={"catalog_number": "1756-L61/B", "on_hand": 1, "min_qty": 2, "max_qty": 5,
                                                      "unit_cost": "12.50", "bin": "B1", "vendor": "Rockwell"})
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["catalog_number"] == "1756-L61/B" and b["low"] is True and b["reorder_qty"] == 4 and b["unit_cost"] == "12.50"
    sid = b["id"]
    again = c.put(f"/plants/{PLANT}/spares/stock", json={"catalog_number": "1756-L61/B", "clear_max": True, "on_hand": 9}).json()
    assert again["max_qty"] is None and again["on_hand"] == 9 and again["low"] is False
    assert len(c.get(f"/plants/{PLANT}/spares/stock").json()) == 1
    imp = c.post(f"/plants/{PLANT}/spares/stock/import", files=csv_file("part,on hand,min\nA1,5,1\nBAD,1,1\n"))
    assert imp.json()["written"] == 1 and imp.json()["rejected"][0]["row"] == 3
    assert c.post(f"/plants/{PLANT}/spares/stock/import", files=csv_file("a", "s.xlsx")).status_code == 415
    assert c.get(f"/spares/stock/{sid}/movements").json()[0]["kind"] == "count"
    assert c.put(f"/plants/{PLANT}/spares/stock", json={"catalog_number": "BAD"}).status_code == 422
    assert c.put(f"/plants/{PLANT}/spares/stock", json={"catalog_number": "A", "on_hand": -1}).status_code == 422
    assert c.put(f"/plants/{uuid4()}/spares/stock", json={"catalog_number": "A"}).status_code == 404
    assert c.get(f"/spares/stock/{uuid4()}/movements").status_code == 404
    who.current = principal(tenant=TENANT_B, user=USER_B)
    assert c.get(f"/plants/{PLANT}/spares/stock").status_code == 404
    assert c.get(f"/spares/stock/{sid}/movements").status_code == 404
    who.current = principal(scopes=frozenset({"plant:read"}))
    assert c.put(f"/plants/{PLANT}/spares/stock", json={"catalog_number": "A"}).status_code == 403
    assert c.post(f"/plants/{PLANT}/spares/stock/import", files=csv_file("part\nA\n")).status_code == 403


def test_where_used_coverage_low_stock_csv(env):
    c, who, _ = env
    c.post(f"/machines/{MACHINE}/parts", json={"catalog_number": "1756-L61/B", "vendor": "Rockwell", "critical": True})
    c.post(f"/machines/{MACHINE}/parts", json={"catalog_number": "1756-IB16", "vendor": "Rockwell", "critical": True})
    c.put(f"/plants/{PLANT}/spares/stock", json={"catalog_number": "1756-L61/B", "on_hand": 5, "min_qty": 2})
    c.put(f"/plants/{PLANT}/spares/stock", json={"catalog_number": "1756-IB16", "on_hand": 0, "min_qty": 3, "max_qty": 6})
    c.put(f"/plants/{PLANT}/spares/stock", json={"catalog_number": "AAA", "on_hand": 0, "min_qty": 1})
    wu = c.get(f"/plants/{PLANT}/spares/where-used", params={"catalog_number": "1756-L61"}).json()
    assert wu[0]["line_name"] == "Line 4"
    assert c.get(f"/plants/{PLANT}/spares/where-used").status_code == 422
    assert c.get(f"/plants/{uuid4()}/spares/where-used", params={"catalog_number": "X"}).status_code == 404
    cov = c.get(f"/lines/{LINE}/spares/coverage").json()
    assert cov["total"] == 2 and cov["covered"] == 1 and cov["gaps"][0]["catalog_number"] == "1756-IB16"
    low = c.get(f"/plants/{PLANT}/spares/low-stock").json()
    assert [x["catalog_number"] for x in low] == ["1756-IB16", "AAA"]
    r = c.get(f"/plants/{PLANT}/spares/low-stock.csv")
    assert r.status_code == 200 and r.headers["content-disposition"] == 'attachment; filename="low-stock-plant-2-east.csv"'
    assert "1756-IB16" in r.text
    assert c.get(f"/lines/{uuid4()}/spares/coverage").status_code == 404
    who.current = principal(tenant=TENANT_B, user=USER_B)
    assert c.get(f"/lines/{LINE}/spares/coverage").status_code == 404
    assert c.get(f"/plants/{PLANT}/spares/low-stock").status_code == 404
    assert c.get(f"/plants/{PLANT}/spares/low-stock.csv").status_code == 404
    who.current = principal(scopes=frozenset({"ingest:write"}))
    assert c.get(f"/lines/{LINE}/spares/coverage").status_code == 403


def test_reservations(env):
    c, who, _ = env
    sid = c.put(f"/plants/{PLANT}/spares/stock", json={"catalog_number": "A1", "on_hand": 3}).json()["id"]
    r = c.post(f"/spares/stock/{sid}/reserve", json={"work_order_ref": "WO-1", "qty": 2})
    assert r.status_code == 201, r.text
    rid = r.json()["id"]
    assert c.post(f"/spares/stock/{sid}/reserve", json={"work_order_ref": "WO-2", "qty": 5}).status_code == 422
    assert c.post(f"/spares/stock/{sid}/reserve", json={"work_order_ref": "WO-2", "qty": 0}).status_code == 422
    assert c.post(f"/spares/stock/{uuid4()}/reserve", json={"work_order_ref": "WO", "qty": 1}).status_code == 404
    assert [x["id"] for x in c.get("/work-orders/WO-1/spares").json()] == [rid]
    assert [x["id"] for x in c.get(f"/plants/{PLANT}/spares/reservations").json()] == [rid]
    who.current = principal(tenant=TENANT_B, user=USER_B)
    assert c.get("/work-orders/WO-1/spares").json() == []
    assert c.post(f"/spares/reservations/{rid}/release").status_code == 404
    assert c.post(f"/spares/stock/{sid}/reserve", json={"work_order_ref": "WO", "qty": 1}).status_code == 404
    assert c.post("/work-orders/WO-1/spares/close").json() == []
    who.current = principal()
    assert c.post(f"/spares/reservations/{rid}/release").json()["status"] == "released"
    assert c.get(f"/plants/{PLANT}/spares/reservations").json() == []
    assert len(c.get(f"/plants/{PLANT}/spares/reservations", params={"open_only": "false"}).json()) == 1
    c.post(f"/spares/stock/{sid}/reserve", json={"work_order_ref": "WO-3", "qty": 1})
    assert c.post("/work-orders/WO-3/spares/close").json()[0]["status"] == "consumed"
    who.current = principal(scopes=frozenset({"plant:read"}))
    assert c.post(f"/spares/stock/{sid}/reserve", json={"work_order_ref": "W", "qty": 1}).status_code == 403
    assert c.post(f"/spares/reservations/{rid}/release").status_code == 403
    assert c.post("/work-orders/WO-3/spares/close").status_code == 403
