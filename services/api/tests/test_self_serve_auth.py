"""Brief 325: a person who signed up themselves has no company claim in their token. They must still be able to use
the company they made (first day, step 2: create the plant), and nobody may get into a company they are not in.
The company comes from ``tenant_member``; ``X-Tenant-ID`` only picks between the caller's own."""
from __future__ import annotations

from uuid import uuid4

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from tenants_harness import SECRET, jwt_for

from api.core.auth import PLANT_SCOPES, AuthConfig, Authenticator, InMemoryKeyStore, get_authenticator, require
from api.core.errors import install_error_handlers

ME, OTHER = str(uuid4()), str(uuid4())
MINE, SECOND, THEIRS = str(uuid4()), str(uuid4()), str(uuid4())


def client(members: dict[str, list[str]], role: str = "owner", **kw):
    app = FastAPI()
    install_error_handlers(app)

    @app.get("/plant")
    def plant(p=Depends(require("plant:write"))):
        return {"tenant": p.tenant_id, "user": p.user_id}

    @app.get("/look")
    def look(p=Depends(require("plant:read"))):
        return {"scopes": sorted(p.scopes)}

    @app.get("/platform")
    def platform(p=Depends(require("admin"))):
        return {}

    authn = Authenticator(AuthConfig(app_env="prod", jwt_secret=SECRET), InMemoryKeyStore(),
                          memberships=lambda uid: dict.fromkeys(members.get(uid, []), role), **kw)
    app.dependency_overrides[get_authenticator] = lambda: authn
    return TestClient(app)


def get(c, user=ME, path="/plant", tenant=None, header=None):
    h = {"Authorization": f"Bearer {jwt_for(user, tenant)}"}
    if header:
        h["X-Tenant-ID"] = header
    return c.get(path, headers=h)


def test_the_company_i_made_is_mine_without_a_claim_in_my_token():
    c = client({ME: [MINE]})
    assert get(c, header=MINE).json() == {"tenant": MINE, "user": ME}
    assert get(c).json()["tenant"] == MINE          # the first page load, before the web app knows which company


def test_the_header_cannot_reach_a_company_i_am_not_in():
    c = client({ME: [MINE], OTHER: [THEIRS]})
    for header in (THEIRS, "not-a-uuid"):
        assert get(c, header=header).status_code == 401


def test_two_companies_need_the_header():
    c = client({ME: [MINE, SECOND]})
    assert get(c).status_code == 401
    assert get(c, header=SECOND).json()["tenant"] == SECOND


def test_nobody_without_a_company():
    assert get(client({}), header=MINE).status_code == 401


def test_the_claim_still_wins_and_keeps_its_own_scopes():
    c = client({ME: [MINE]})
    assert get(c, tenant=THEIRS, header=MINE).status_code == 403      # a claim with no scopes grants none, as before


def test_a_member_gets_plant_scopes_and_never_platform_admin():
    assert "admin" not in PLANT_SCOPES and not any(s.startswith("oem:") for s in PLANT_SCOPES)
    assert get(client({ME: [MINE]}), path="/platform", header=MINE).status_code == 403


def test_a_view_only_person_can_look_and_change_nothing():
    for role in ("viewer", "a role added later"):
        c = client({ME: [MINE]}, role=role)
        seen = get(c, path="/look", header=MINE)
        assert seen.status_code == 200 and all(s.endswith(":read") for s in seen.json()["scopes"])
        assert get(c, header=MINE).status_code == 403          # plant:write
    for role in ("owner", "admin", "member"):
        assert get(client({ME: [MINE]}, role=role), header=MINE).status_code == 200


def test_a_removed_or_deprovisioned_person_is_still_refused():
    c = client({ME: [MINE]}, active_members=lambda tenant, user: False)
    assert get(c, header=MINE).status_code == 401


def test_company_routes_still_see_no_claim():
    """/tenants/active keeps saying the company came from the header, not the token."""
    from api.routes import tenants as routes
    from tenants_harness import FakeTenantRepo

    repo = FakeTenantRepo()
    tid = str(repo.create("Sample Juice Co.", ME).id)
    app = FastAPI()
    install_error_handlers(app)
    app.include_router(routes.router)
    authn = Authenticator(AuthConfig(app_env="prod", jwt_secret=SECRET), InMemoryKeyStore(),
                          memberships=lambda uid: {tid: "owner"})
    app.dependency_overrides[get_authenticator] = lambda: authn
    app.dependency_overrides[routes.get_tenant_repo] = lambda: repo
    r = TestClient(app).get("/tenants/active", headers={"Authorization": f"Bearer {jwt_for(ME)}", "X-Tenant-ID": tid})
    assert r.json() == {"tenant_id": tid, "role": "owner", "source": "header"}
