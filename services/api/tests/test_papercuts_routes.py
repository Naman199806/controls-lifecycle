"""Brief 264: papercuts and my wins. Routes on in-memory stores; SQL and RLS run in packages/store/tests/test_papercuts_db.py."""
from __future__ import annotations

import base64

import pytest
import store
from papercuts_fake import FakePapercuts, FakeWins
from v3_harness import TENANT_B, USER_A, USER_B, install_fake_store, make_client, principal

from api.routes import papercuts as routes

READ = frozenset({"plant:read"})
PNG = "data:image/png;base64," + base64.b64encode(b"\x89PNG-test").decode()
CUT = {"text": "Saving a fix takes four clicks", "page": "/tickets", "role": "Controls engineer"}


@pytest.fixture
def env(monkeypatch):
    install_fake_store(monkeypatch)
    repo = FakePapercuts(admins=[USER_B])          # USER_B is the admin, USER_A the reporter
    wins = FakeWins({USER_A: (5, 2, 1, 1, [("Fix jam on L3", "/projects/p1", 120.0)]), USER_B: (9, 0, 0, 0, [])})
    monkeypatch.setattr(store, "papercuts", repo, raising=False)
    monkeypatch.setattr(store, "wins", wins, raising=False)
    client, who = make_client(routes.router)
    who.current = principal(user=USER_A, scopes=READ)
    return client, who, repo, wins


def as_user(who, user, tenant=None):
    who.current = principal(user=user, scopes=READ, **({"tenant": tenant} if tenant else {}))


def test_anyone_can_flag_one_line_with_page_role_and_screenshot(env):
    client, *_ = env
    r = client.post("/papercuts", json={**CUT, "screenshot": PNG})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["status"] == "new" and body["has_screenshot"] and body["mine"] and body["page"] == "/tickets"
    assert "screenshot" not in body                      # the image is its own request, never in a list


@pytest.mark.parametrize("bad", [
    {"text": "   "}, {"text": "x" * 501}, {"page": ""}, {"role": ""},
    {"screenshot": "data:text/html;base64,PGI+"}, {"screenshot": "javascript:alert(1)"},
])
def test_bad_input_is_refused(env, bad):
    client, *_ = env
    assert client.post("/papercuts", json={**CUT, **bad}).status_code in (400, 422)


def test_a_page_of_customer_data_never_keeps_a_screenshot(env):
    client, *_ = env
    r = client.post("/papercuts", json={**CUT, "page": "/customer-data/acme", "screenshot": PNG})
    assert r.status_code == 201 and r.json()["has_screenshot"] is False


def test_the_admin_list_is_for_admins_only(env):
    client, who, *_ = env
    client.post("/papercuts", json=CUT)
    assert client.get("/papercuts").status_code == 403
    as_user(who, USER_B)
    got = client.get("/papercuts").json()
    assert [i["text"] for i in got["items"]] == [CUT["text"]] and got["items"][0]["mine"] is False


def test_my_list_has_only_my_own(env):
    client, who, *_ = env
    client.post("/papercuts", json=CUT)
    as_user(who, USER_B)
    client.post("/papercuts", json={**CUT, "text": "Admin's own"})
    assert [i["text"] for i in client.get("/me/papercuts").json()["items"]] == ["Admin's own"]
    as_user(who, USER_A)
    assert [i["text"] for i in client.get("/me/papercuts").json()["items"]] == [CUT["text"]]


def test_a_reply_reaches_the_reporter_and_is_marked_read(env):
    client, who, *_ = env
    pid = client.post("/papercuts", json=CUT).json()["id"]
    as_user(who, USER_A)
    assert client.patch(f"/papercuts/{pid}", json={"reply": "Thanks"}).status_code == 403
    as_user(who, USER_B)
    r = client.patch(f"/papercuts/{pid}", json={"status": "planned", "reply": "We will fix this next sprint."})
    assert r.status_code == 200 and r.json()["status"] == "planned"
    as_user(who, USER_A)
    mine = client.get("/me/papercuts").json()
    assert mine["unread_replies"] == 1 and mine["items"][0]["reply"] == "We will fix this next sprint."
    assert client.post("/me/papercuts/seen").status_code == 204
    assert client.get("/me/papercuts").json()["unread_replies"] == 0


def test_an_empty_answer_is_refused(env):
    client, who, *_ = env
    pid = client.post("/papercuts", json=CUT).json()["id"]
    as_user(who, USER_B)
    assert client.patch(f"/papercuts/{pid}", json={}).status_code in (400, 422)
    assert client.patch(f"/papercuts/{pid}", json={"status": "nope"}).status_code == 422


def test_the_screenshot_is_for_its_reporter_and_admins(env):
    client, who, *_ = env
    pid = client.post("/papercuts", json={**CUT, "screenshot": PNG}).json()["id"]
    ok = client.get(f"/papercuts/{pid}/screenshot")
    assert ok.status_code == 200 and ok.headers["content-type"] == "image/png" and ok.content == b"\x89PNG-test"
    as_user(who, USER_B)
    assert client.get(f"/papercuts/{pid}/screenshot").status_code == 200
    other = "00000000-0000-0000-0000-00000000cccc"
    repo_user = other
    as_user(who, repo_user)
    assert client.get(f"/papercuts/{pid}/screenshot").status_code == 403


def test_another_company_sees_nothing(env):
    client, who, *_ = env
    client.post("/papercuts", json=CUT)
    as_user(who, USER_B, tenant=TENANT_B)
    assert client.get("/papercuts").json()["items"] == []


def test_the_admin_list_pages_with_a_cursor(env):
    client, who, *_ = env
    for i in range(3):
        client.post("/papercuts", json={**CUT, "text": f"cut {i}"})
    as_user(who, USER_B)
    first = client.get("/papercuts", params={"limit": 2}).json()
    assert [i["text"] for i in first["items"]] == ["cut 2", "cut 1"] and first["next_cursor"]
    rest = client.get("/papercuts", params={"limit": 2, "cursor": first["next_cursor"]}).json()
    assert [i["text"] for i in rest["items"]] == ["cut 0"] and rest["next_cursor"] is None
    assert client.get("/papercuts", params={"status": "fixed"}).json()["items"] == []


# ---- wins ------------------------------------------------------------------------------------------------

def test_wins_are_only_ever_the_callers_own(env):
    client, who, _, wins = env
    mine = client.get("/me/wins").json()
    assert {i["key"]: i["count"] for i in mine["items"]} == {"tickets": 3, "pm": 2, "rounds": 1, "fixes": 1}
    assert mine["recovered_minutes_per_month"] == 120.0 and mine["personal"] is True
    as_user(who, USER_B)
    theirs = client.get("/me/wins").json()
    assert {i["key"]: i["count"] for i in theirs["items"]}["tickets"] == 9
    assert wins.asked == [USER_A, USER_B]                 # each call was for its own caller, nobody else


def test_wins_has_no_way_to_name_another_person(env):
    client, *_ = env
    r = client.get("/me/wins", params={"user_id": USER_B, "person": USER_B})
    assert r.status_code == 200 and {i["key"]: i["count"] for i in r.json()["items"]}["tickets"] == 3
    assert client.get(f"/me/wins/{USER_B}").status_code == 404
    paths = {getattr(r_, "path", "") for r_ in routes.router.routes}
    assert not [p for p in paths if "wins" in p and "{" in p]


def test_wins_week_is_checked(env):
    client, *_ = env
    assert client.get("/me/wins", params={"week": "2026-W51"}).json()["week"] == "2026-W51"
    assert client.get("/me/wins", params={"week": "next-week"}).status_code in (400, 422)
    assert "recovered" in client.get("/me/wins").json()["explain"].lower() or "downtime" in client.get("/me/wins").json()["explain"].lower()
