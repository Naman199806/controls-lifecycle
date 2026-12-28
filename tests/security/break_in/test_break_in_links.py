"""Links and sign-in against the running platform (brief 370, item 5): guessing, reuse after revoke, a role taken away
while signed in, a session after a person is removed, and what a collector key can reach. Weekly."""
from __future__ import annotations

import secrets
import uuid

import psycopg
import pytest

import bi_world
from bi_world import MARK, Person


def _made(response):
    assert response.status_code in (200, 201), f"{response.status_code} {response.text[:300]}"
    return response.json()


def _outcome(response) -> tuple:
    body = response.json() if response.headers.get("content-type", "").startswith("application/json") else {}
    error = body.get("error", {}) if isinstance(body, dict) else {}
    return response.status_code, error.get("code"), error.get("message")


@pytest.fixture(scope="module")
def owner(rig):
    with rig.client(rig.token(rig.world.b)) as c:   # holds "admin": making API keys asks for it
        yield c


def _member(rig, label: str, role: str) -> Person:
    """A new person in company B with a tenant role and no job."""
    user = str(uuid.uuid5(bi_world.NS, label))
    with psycopg.connect(rig.dsn, autocommit=True) as conn:
        conn.execute("insert into auth.users (id) values (%s) on conflict do nothing", (user,))
        conn.execute("insert into tenant_member (tenant_id, user_id, role) values (%s, %s, %s) "
                     "on conflict (tenant_id, user_id) do update set role = excluded.role",
                     (rig.world.b.tenant_id, user, role))
    return Person(user, rig.world.b.tenant_id, rig.world.b.scopes)


@pytest.mark.parametrize("path", ["/public/board/{}", "/public/guest/{}", "/public/it-review/{}", "/public/loi/{}",
                                  "/public/case-study-approvals/{}", "/public/ticket-files/{}", "/floor/resolve/{}"])
def test_a_guessed_link_gets_one_refusal_and_nothing_else(rig, path):
    guesses = ["a" * 43, secrets.token_urlsafe(32), "../" * 3 + "x", "%00", "0" * 200]
    with rig.client() as c:
        got = [c.get(path.format(g)) for g in guesses[:2]]
        odd = [c.get(path.format(g)) for g in guesses[2:]]
    assert {r.status_code for r in got} <= {401, 403, 404, 410, 422}, [(r.status_code, r.text[:200]) for r in got]
    assert _outcome(got[0]) == _outcome(got[1])
    for r in got + odd:
        assert r.status_code < 500 and MARK not in r.text, (r.status_code, r.text[:200])


def test_a_revoked_board_link_stops_working(rig, owner):
    plant = rig.world.ids_b["plant_id"]
    link = _made(owner.post(f"/plants/{plant}/access-links", json={"kind": "board", "your_name": "Sample Owner", "label": "sample screen"}))
    with rig.client() as c:
        assert c.get(f"/public/board/{link['token']}").status_code == 200
        unknown = c.get(f"/public/board/{link['token'][:-4]}zzzz")
        assert owner.delete(f"/access-links/{link['id']}").status_code == 204
        after = c.get(f"/public/board/{link['token']}")
    assert after.status_code == 404 and _outcome(after) == _outcome(unknown)


def test_a_board_link_is_not_a_guest_link(rig, owner):
    link = _made(owner.post(f"/plants/{rig.world.ids_b['plant_id']}/access-links", json={"kind": "board", "your_name": "Sample Owner"}))
    with rig.client() as c:
        assert c.get(f"/public/guest/{link['token']}").status_code == 404


def test_a_revoked_panel_token_stops_working_and_never_covers_another_line(rig, owner):
    line = rig.world.ids_b["line_id"]
    made = _made(owner.post("/embed/tokens", json={"scope": "line", "target_id": line}))
    headers = {"X-Embed-Token": made["token"]}
    with rig.client() as c:
        assert c.get(f"/embed/line/{line}", headers=headers).status_code == 200
        assert c.get(f"/embed/line/{rig.world.ids_a['line_id']}", headers=headers).status_code == 403
        assert c.get("/plants", headers=headers).status_code == 401
        _made(owner.post(f"/embed/tokens/{made['id']}/revoke"))
        assert c.get(f"/embed/line/{line}", headers=headers).status_code in (401, 403)


def test_a_role_taken_away_applies_to_the_session_already_open(rig):
    admin = _member(rig, "demoted-admin", "admin")
    with rig.client(rig.token(admin)) as c:
        assert c.put("/settings/ai", json={"ai_off": False}).status_code != 403
        with psycopg.connect(rig.dsn, autocommit=True) as conn:
            conn.execute("update tenant_member set role = 'member' where tenant_id = %s and user_id = %s",
                         (admin.tenant_id, admin.user_id))
        assert c.put("/settings/ai", json={"ai_off": False}).status_code == 403


def test_a_removed_person_loses_the_session_already_open(rig, owner):
    leaver = _member(rig, "leaver", "member")
    with rig.client(rig.token(leaver)) as c:
        assert c.get("/plants").status_code == 200
        assert owner.delete(f"/tenants/{leaver.tenant_id}/members/{leaver.user_id}").status_code == 204
        after = c.get("/plants")
    assert after.status_code == 401, after.text[:200]


def test_a_person_cannot_pick_another_company_with_a_header(rig):
    with rig.client({**rig.token(rig.world.a), "X-Tenant-ID": rig.world.b.tenant_id}) as c:
        r = c.get("/plants")
    assert MARK not in r.text, r.text[:200]


@pytest.mark.parametrize("forged", ["none_alg", "other_secret", "no_signature"])
def test_a_forged_sign_in_is_refused(rig, forged):
    import base64
    import json

    from fake_auth import sign_hs256

    token = rig.token(rig.world.b)["Authorization"].split()[1]
    head, body, sig = token.split(".")
    none = base64.urlsafe_b64encode(json.dumps({"alg": "none"}).encode()).decode().rstrip("=")
    claims = json.loads(base64.urlsafe_b64decode(body + "=="))
    bad = {"none_alg": f"{none}.{body}.", "other_secret": sign_hs256(claims, "x" * 64),
           "no_signature": f"{head}.{body}."}[forged]
    with rig.client({"Authorization": f"Bearer {bad}"}) as c:
        assert c.get("/plants").status_code == 401


@pytest.mark.xfail(strict=True, reason="open, medium: a collector key is not tied to its own connections or line")
def test_a_collector_key_is_tied_to_its_own_connections(rig, owner):
    """A key made for one collector should be refused on a connection that is not that collector's."""
    plant = rig.world.ids_b["plant_id"]
    other_line = _made(owner.post(f"/plants/{plant}/lines", json={"name": "Sample line two"}))
    other = _made(owner.post("/connections", json={"line_id": other_line["id"], "kind": "opcua",
                                                   "endpoint_label": "Sample other server"}))
    key = _made(owner.post("/api-keys", json={"name": "sample line one collector",
                                              "scopes": ["ingest:write", "jobs:read"]}))["key"]
    with rig.client({"X-API-Key": key}) as c:
        r = c.post(f"/connections/{other['id']}/collector/health", json={"status": "up", "buffered": 0})
    assert r.status_code in (403, 404)


def test_a_ticket_cannot_name_another_companys_line_plant_or_file(rig, owner):
    """Company A, with company B's ids: not found, and nothing is stored."""
    a, b = rig.world.ids_a, rig.world.ids_b
    who = {"name": "Sample A", "user_id": rig.world.a.user_id}
    with rig.client(rig.token(rig.world.a)) as c:
        base = f"/plants/{a['plant_id']}/tickets"
        ticket = {"title": "Sample ticket", "your_name": "Sample A", "owner": who}
        for extra in ({"line_id": b["line_id"]}, {"machine_id": b["machine_id"]}):
            assert c.post(base, json={**ticket, **extra}).status_code == 404
        mine = a["ticket_id"]
        assert c.patch(f"/tickets/{mine}", json={"your_name": "Sample A", "line_id": b["line_id"]}).status_code == 404
        assert c.post(f"/tickets/{mine}/comments", json={"your_name": "Sample A",
                                                              "attachment_ids": [str(uuid.uuid4())]}).status_code == 404
        batch = {"your_name": "Sample A", "ticket_ids": [mine], "action": "priority", "priority": "high"}
        assert c.post(f"/plants/{b['plant_id']}/ticket-batches", json=batch).status_code == 404
        link = {"kind": "board", "your_name": "Sample A"}
        assert c.post(f"/plants/{b['plant_id']}/access-links", json=link).status_code == 404


def test_a_board_link_given_a_ticket_is_still_a_board_link(rig, owner):
    r = owner.post(f"/plants/{rig.world.ids_b['plant_id']}/access-links",
                   json={"kind": "board", "your_name": "Sample Owner", "ticket_id": str(uuid.uuid4())})
    assert r.status_code == 201, r.text[:200]
