"""E2E (brief 263): search finds the answer, and only what the caller may see. Over the real API on real Postgres with
row-level security (skips without STORE_TEST_DATABASE_URL; one fresh database per module).

A person finds SOPs, tickets and colleagues they may see, and a part answer card (stock, where used, cited alternates).
They never get: another company's rows, a restricted ticket they cannot open, a colleague outside their org branch, or a
successor link that has no source.
"""
from __future__ import annotations

import os
import sys
import uuid
from pathlib import Path

import pytest
from sqlalchemy import text

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "services" / "api" / "tests"))


def _url() -> str:
    url = os.environ.get("STORE_TEST_DATABASE_URL")
    if not url:
        pytest.skip("STORE_TEST_DATABASE_URL not set")
    for prefix in ("postgresql+psycopg2://", "postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


@pytest.fixture(scope="module")
def engine():
    from store import make_engine

    eng = make_engine(_url())
    with eng.begin() as conn:
        raw = conn.connection.driver_connection
        if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
            raw.execute((REPO / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
            for f in sorted((REPO / "db" / "migrations").glob("0*_*.sql")):
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((REPO / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


@pytest.fixture()
def world(engine, monkeypatch):
    from contextlib import contextmanager

    from store import tenant_session
    from test_permissions_routes import auth, make_app

    from api.routes import search_index as routes

    k = ("ta", "tb", "boss", "me", "mate", "other", "p1", "p2", "pb", "l1", "l2", "lb", "m1", "mb", "t_open", "t_secret", "t_other",
         "sop_a", "sop_b", "pos_boss", "pos_me", "pos_mate", "pos_other", "stock_a", "stock_b")
    ids = {x: str(uuid.uuid4()) for x in k}
    with engine.begin() as c:
        x = lambda sql, **p: c.execute(text(sql), p)  # noqa: E731
        for t in ("ta", "tb"):
            x("insert into tenant (id, name) values (:t, :n)", t=ids[t], n=f"Search {t}")
        for u, t, role in (("boss", "ta", "admin"), ("me", "ta", "member"), ("mate", "ta", "member"), ("other", "tb", "member")):
            x("insert into auth.users (id) values (:u)", u=ids[u])
            x("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)", t=ids[t], u=ids[u], r=role)
        for p, t, n in (("p1", "ta", "Akron"), ("p2", "ta", "Dayton"), ("pb", "tb", "Other Co plant")):
            x("insert into plant (id, tenant_id, name) values (:i, :t, :n)", i=ids[p], t=ids[t], n=n)
        for l, p, t, n in (("l1", "p1", "ta", "Filler line"), ("l2", "p2", "ta", "Dayton line"), ("lb", "pb", "tb", "Rival line")):
            x("insert into line (id, tenant_id, plant_id, name) values (:i, :t, :p, :n)", i=ids[l], t=ids[t], p=ids[p], n=n)
        for m, l, t, n in (("m1", "l1", "ta", "Cap press"), ("mb", "lb", "tb", "Rival press")):
            x("insert into machine (id, tenant_id, line_id, name) values (:i, :t, :l, :n)", i=ids[m], t=ids[t], l=ids[l], n=n)
        # SOPs: one ours, one another company's.
        for s, l, t, title in (("sop_a", "l1", "ta", "Changing the capper belt"), ("sop_b", "lb", "tb", "Rival capper belt secret")):
            x("insert into sop (id, tenant_id, line_id, kind, title) values (:i, :t, :l, 'sop', :ti)", i=ids[s], t=ids[t], l=ids[l], ti=title)
        # Tickets: an open one, a restricted one owned by the boss, and another company's.
        for tid, pl, t, owner, title, restricted, n in (
                ("t_open", "p1", "ta", "mate", "Capper belt slipping", False, 1001), ("t_secret", "p1", "ta", "boss", "Capper layoff plan", True, 1002),
                ("t_other", "pb", "tb", "other", "Rival capper jam", False, 1001)):
            x("insert into ticket (id, tenant_id, plant_id, number, title, owner_id, owner_name, created_by_name, restricted) "
              "values (:i, :t, :p, :n, :ti, :o, 'Owner', 'Owner', :r)", i=ids[tid], t=ids[t], p=ids[pl], n=n, ti=title, o=ids[owner], r=restricted)
        # People: the boss sees all; "me" only themself; "mate" is outside my branch.
        for u, t, name in (("boss", "ta", "Brenda Boss"), ("me", "ta", "Mia Me"), ("mate", "ta", "Marcus Mate"), ("other", "tb", "Olga Other")):
            x("insert into org_person (tenant_id, id, name, joined) values (:t, :u, :n, true)", t=ids[t], u=ids[u], n=name)
        for pos, u, t, title in (("pos_boss", "boss", "ta", "Plant manager"), ("pos_me", "me", "ta", "Controls tech"),
                                 ("pos_mate", "mate", "ta", "Maintenance planner"), ("pos_other", "other", "tb", "Rival manager")):
            x("insert into org_position (id, tenant_id, person_id, title, level) values (:i, :t, :u, :ti, 'individual')",
              i=ids[pos], t=ids[t], u=ids[u], ti=title)
        # A part: used on a machine, in stock at two plants, with one cited and one uncited successor.
        x("insert into machine_part (id, tenant_id, machine_id, raw_catalog_number, catalog_number, qty_installed, critical) "
          "values (:i, :t, :m, '1756-ENBT', '1756-ENBT', 2, true)", i=str(uuid.uuid4()), t=ids["ta"], m=ids["m1"])
        for sid, pl, t, qty in (("stock_a", "p1", "ta", 3), ("stock_b", "pb", "tb", 99)):
            x("insert into spare_stock (id, tenant_id, plant_id, raw_catalog_number, catalog_number, on_hand, min_qty, bin) "
              "values (:i, :t, :p, '1756-ENBT', '1756-ENBT', :q, 1, 'A-01')", i=ids[sid], t=ids[t], p=ids[pl], q=qty)
        x("insert into manufacturer (id, name) values (:i, :n) on conflict (name) do nothing", i=str(uuid.uuid4()), n="Rockwell Automation")
        man = c.execute(text("select id from manufacturer where name = 'Rockwell Automation'")).scalar_one()
        # The catalog is shared by every company, so it is seeded once per database.
        for cat in ("1756-ENBT", "1756-EN4TR", "1756-EN3TR"):
            x("insert into catalog_part (manufacturer_id, catalog_number) select :m, :c where not exists "
              "(select 1 from catalog_part where manufacturer_id = :m and catalog_number = :c)", m=man, c=cat)
        part = lambda cat: c.execute(text("select id from catalog_part where manufacturer_id = :m and catalog_number = :c"), {"m": man, "c": cat}).scalar_one()  # noqa: E731
        for to, kind, src in (("1756-EN4TR", "needs_program_change", "https://example.test/lifecycle/1756-enbt"), ("1756-EN3TR", "drop_in", None)):
            x("insert into successor_link (from_part_id, to_part_id, kind, source_url) values (:f, :t, :k, :u) on conflict do nothing",
              f=part("1756-ENBT"), t=part(to), k=kind, u=src)

    @contextmanager
    def db(principal):
        with tenant_session(engine, principal.tenant_id, principal.user_id) as s:
            yield s

    monkeypatch.setattr(routes, "tenant_db", db)
    from fastapi.testclient import TestClient

    client = TestClient(make_app(routes.router), raise_server_exceptions=False)
    headers = {u: auth(ids[u], ids["tb" if u == "other" else "ta"]) for u in ("boss", "me", "mate", "other")}
    return client, headers, ids


def _labels(r) -> set[str]:
    assert r.status_code == 200, r.text
    return {i["label"] for i in r.json()["items"]}


def test_a_person_finds_their_sops_and_tickets_but_no_other_company(world):
    c, h, ids = world
    got = _labels(c.get("/search/docs", headers=h["me"]))
    assert {"Changing the capper belt", "Capper belt slipping"} <= got
    assert not {"Rival capper belt secret", "Rival capper jam"} & got
    assert "Changing the capper belt" not in _labels(c.get("/search/docs", headers=h["other"]))


def test_a_restricted_ticket_is_found_only_by_people_who_can_open_it(world):
    c, h, ids = world
    assert "Capper layoff plan" not in _labels(c.get("/search/docs", headers=h["me"]))
    assert "Capper layoff plan" not in _labels(c.get("/search/docs", headers=h["mate"]))
    assert "Capper layoff plan" in _labels(c.get("/search/docs", headers=h["boss"]))


def test_people_are_cut_to_the_org_branch_and_carry_only_name_and_role(world):
    c, h, ids = world
    mine = c.get("/search/docs", headers=h["me"]).json()["items"]
    people = {i["label"]: i for i in mine if i["kind"] == "person"}
    assert set(people) == {"Mia Me"}, "a colleague outside my branch, and another company's people, are not found"
    assert people["Mia Me"]["sublabel"] == "Controls tech"
    assert set(people["Mia Me"]) == {"kind", "label", "href", "sublabel", "keywords", "plant_id"}, "no email, phone or user id fields"
    boss = {i["label"] for i in c.get("/search/docs", headers=h["boss"]).json()["items"] if i["kind"] == "person"}
    assert boss == {"Brenda Boss", "Mia Me", "Marcus Mate"}, "an admin sees the whole company, never another company"


def test_the_part_card_shows_stock_where_used_and_only_cited_alternates(world):
    c, h, ids = world
    r = c.get("/search/part", params={"catalog_number": "1756 enbt"}, headers=h["me"])
    assert r.status_code == 200, r.text
    card = r.json()
    assert card["catalog_number"] == "1756ENBT", "the same part however it is typed"
    assert [(s["plant"], s["on_hand"]) for s in card["stock"]] == [("Akron", 3)], "another company's stock (99) is not shown"
    assert [(u["machine"], u["qty"], u["critical"]) for u in card["used"]] == [("Cap press", 2, True)]
    assert [(a["catalog_number"], a["kind"]) for a in card["alternates"]] == [("1756-EN4TR", "needs_program_change")]
    assert card["alternates"][0]["source_url"].startswith("https://")


def test_another_company_sees_none_of_the_part_card(world):
    c, h, ids = world
    card = c.get("/search/part", params={"catalog_number": "1756-ENBT"}, headers=h["other"]).json()
    assert [s["on_hand"] for s in card["stock"]] == [99] and card["used"] == []


