"""Brief 386: `refused` on GET /access/me names the reads the routes would refuse, so no page part asks them. Each rule
here is the route's own; these tests hold the list to the routes. Synthetic ids only."""
from types import SimpleNamespace

import pytest

from api import access_reads
from api.main import app
from inventory_files import flat_routes
from store.access import Facts

PLANT, OTHER = "00000000-0000-0000-0000-00000000000a", "00000000-0000-0000-0000-00000000000b"
EVERY_PATH = set(access_reads.route_paths(app.routes))


def facts(*, admin=False, department="production", level="individual", org=True):
    return Facts("u", department, level, None, org, admin, False, False, ("u",))


def who(scopes=("plant:read",)):
    return SimpleNamespace(kind="user", user_id="u", has_scope=lambda s: s in scopes)


def views(**over):
    return {"plants": [PLANT, OTHER], "visible": set(), "company": False, "leads": set(), "home": PLANT, "closed": ["d-closed"], **over}


def refused(principal=None, f=None, v=None, paths=EVERY_PATH):
    return set(access_reads.refused_reads(principal or who(), f or facts(), [], paths, v or views()))


def test_a_plain_member_is_told_about_every_kind_of_read():
    got = refused()
    assert {"/partners", "/admin/pipeline/summary", "/api-keys", "/v1/webhooks", "/oem/me"} <= got     # scopes
    assert {"/tenant/exports", "/ai-usage", "/papercuts", "/plants/{plant_id}/access-links"} <= got   # owners and admins
    assert {"/company/overview", "/portfolio", "/connections", "/org/health"} <= got
    assert {f"/plants/{PLANT}/overview", f"/plants/{OTHER}/overview"} <= got
    assert {"/my-team/departments", f"/my-team/departments?plant_id={OTHER}", "/my-team/departments/d-closed"} <= got


def test_what_a_person_may_read_is_not_listed():
    got = refused(who(("plant:read", "admin", "oem:read")), facts(admin=True),
                  views(visible={PLANT}, company=True, leads={PLANT}))
    for path in ("/partners", "/admin/health", "/oem/me", "/tenant/exports", "/ai-usage", "/connections",
                 "/company/overview", "/portfolio", f"/plants/{PLANT}/overview", "/my-team/departments"):
        assert path not in got
    assert f"/plants/{OTHER}/overview" in got
    assert f"/my-team/departments?plant_id={OTHER}" in got


def test_another_departments_queue_is_listed_and_your_own_is_not():
    got = refused()
    assert "/departments/quality/work" in got and "/departments/production/work" not in got
    assert "/departments/quality/work" not in refused(f=facts(org=False))       # no chart: the route answers anyone


def test_a_route_that_is_not_switched_on_is_not_asked_for_and_is_once_it_is():
    assert "/lines/{line_id}/live-kpis" in refused(paths=EVERY_PATH - {"/lines/{line_id}/live-kpis"})
    assert "/lines/{line_id}/live-kpis" not in refused(paths=EVERY_PATH | {"/lines/{line_id}/live-kpis"})


@pytest.mark.parametrize("path", sorted({*access_reads.STAFF, *access_reads.ADMINS}))
def test_every_listed_read_is_a_real_route(path):
    assert path in EVERY_PATH


@pytest.mark.parametrize("path", access_reads.STAFF)
def test_staff_reads_are_the_routes_that_want_the_admin_scope(path):
    """The route's own dependency tree asks for `admin`; the list may not drift from it."""
    route = next(r for r in flat_routes(app.routes) if r.path == path and "GET" in r.methods)

    def scopes(d):
        for x in d.dependencies:
            cells = [c.cell_contents for c in (getattr(x.call, "__closure__", None) or ())]
            yield from (c for c in cells if isinstance(c, str))
            yield from scopes(x)

    assert "admin" in set(scopes(route.dependant))
