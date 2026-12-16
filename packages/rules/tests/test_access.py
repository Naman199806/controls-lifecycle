"""Brief 230: role derivation, the page matrix, path mapping and the limits on widening."""
import pytest

from rules import access as A


def test_the_old_five_roles_are_aliases_of_department_and_level():
    assert A.viewer_for(persona="manager").department == "plant_leadership"
    assert A.viewer_for(persona="manager").level == "manager"
    assert A.viewer_for(persona="engineer") == A.viewer_for(persona="line-owner") == A.Viewer("production", "lead")
    for role in ("manager", "maintenance", "line-owner", "quality", "controls"):
        assert A.legacy_role(A.ALIASES[role][0]) == role


def test_the_position_wins_over_a_self_picked_persona_once_there_is_an_org_chart():
    v = A.viewer_for(department="quality", level="individual", persona="manager", org_configured=True)
    assert (v.department, v.level) == ("quality", "individual")
    unplaced = A.viewer_for(persona="manager", org_configured=True)
    assert unplaced.department is None and A.access_for("settings", unplaced) == "none"


def test_every_department_and_level_has_a_cell_and_every_row_a_why():
    rows = A.table()
    assert len({r["key"] for r in rows}) == len(rows) == len(A.PAGES)
    for r in rows:
        assert r["why"].strip()
        assert set(r["cells"]) == set(A.DEPARTMENTS)
        assert all(set(c) == set(A.LEVELS) and set(c.values()) <= {"none", "read-only", "open"} for c in r["cells"].values())


@pytest.mark.parametrize("department", A.DEPARTMENTS)
def test_everyone_opens_the_everyday_pages(department):
    v = A.Viewer(department, "individual")
    for key in ("home", "me", "tickets", "projects", "book", "machines", "my-line", "my-lines"):
        assert A.access_for(key, v) == "open", key


def test_setup_pages_follow_the_206_keys():
    pm, tech, ctrl = A.Viewer("plant_leadership", "manager"), A.Viewer("maintenance"), A.Viewer("controls")
    assert A.access_for("settings", pm) == "open"
    assert A.access_for("settings", tech) == "none"
    assert A.access_for("permissions", pm) == "read-only"      # permissions.edit is admin only
    assert A.access_for("audit", pm) == "none"                 # audit.read is admin only
    assert A.access_for("admin", pm) == "none"
    assert A.access_for("connect-data", ctrl) == "open"
    assert A.access_for("connect-data", tech) == "read-only"
    assert A.access_for("kpi-library", tech) == "read-only"
    admin = A.Viewer("maintenance", admin=True)
    assert all(A.access_for(p.key, admin) == "open" for p in A.PAGES)


def test_department_pages_open_to_their_chain_and_plant_leadership():
    q = A.Viewer("quality")
    assert A.may_open_department(q, "quality") == "open"
    assert A.may_open_department(q, "npi") == "none"
    assert A.may_open_department(A.Viewer("plant_leadership"), "npi") == "open"
    assert A.may_open_department(A.Viewer(), None) == "none"


def test_team_pages_need_someone_to_lead_and_one_pagers_the_229_switch():
    assert A.access_for("team", A.Viewer("maintenance")) == "none"
    assert A.access_for("team", A.Viewer("maintenance", has_reports=True)) == "open"
    assert A.access_for("team", A.Viewer("maintenance", "lead")) == "open"
    off = A.Viewer("maintenance", "manager", contribution_off=True)
    assert A.access_for("one-pagers", off) == "none"
    assert A.access_for("one-pagers", A.Viewer("maintenance", "manager")) == "open"


def test_an_unknown_page_key_is_closed():
    assert A.access_for("nonsense", A.Viewer("controls")) == "none"


def test_a_grant_widens_only_its_role():
    g = A.Grant("settings", "quality", "lead", "read-only")
    A.check_grant(g)
    assert A.access_for("settings", A.Viewer("quality", "lead"), [g]) == "read-only"
    assert A.access_for("settings", A.Viewer("quality", "individual"), [g]) == "none"
    assert A.access_for("settings", A.Viewer("npi", "lead"), [g]) == "none"


def test_a_grant_can_never_narrow():
    worse = A.Grant("settings", "plant_leadership", "manager", "read-only")
    assert A.access_for("settings", A.Viewer("plant_leadership", "manager"), [worse]) == "open"


@pytest.mark.parametrize("grant", [
    A.Grant("tickets", "quality", None, "read-only"),       # already open: would be a narrowing
    A.Grant("settings", "quality", None, "none"),
    A.Grant("admin", "controls", "manager", "open"),
    A.Grant("audit", "controls", None, "read-only"),
    A.Grant("permissions", "controls", None, "open"),
    A.Grant("org", "controls", None, "open"),
    A.Grant("people", "quality", None, "open"),             # people pages go through can_see
    A.Grant("one-pagers", "quality", None, "open"),         # and the 229 switch
    A.Grant("nonsense", "quality", None, "open"),
    A.Grant("settings", "hr", None, "open"),
    A.Grant("settings", "quality", "boss", "open"),
])
def test_what_a_plant_admin_cannot_widen(grant):
    with pytest.raises(A.CannotWiden):
        A.check_grant(grant)


@pytest.mark.parametrize("path,key", [
    ("/", "home"), ("/me", "me"), ("/me/scorecard", "my-scorecard"), ("/me/alerts", "my-alerts"),
    ("/tickets/abc", "tickets"), ("/tickets/board/tok", None), ("/settings", "settings"), ("/settings/team", "settings"),
    ("/settings/permissions", "permissions"), ("/settings/notifications", "my-settings"),
    ("/settings/kpis/oee", "kpi-library"), ("/settings/integrations/connections", "connect-data"),
    ("/team", "team"), ("/team/one-pagers", "one-pagers"), ("/team/u1", "team"), ("/people/u1/one-pager", "people"),
    ("/departments", "departments"), ("/departments/d1/work/idea", "department"), ("/floor/rounds", "rounds"),
    ("/floor/t/tok", None), ("/hmi", "hmi"), ("/hmi/m1", None), ("/lines", "lines"), ("/lines/new", "lines"),
    ("/lines/l1", "my-line"), ("/lines/l1/pm", "pm"), ("/lines/l1/data", "connect-data"), ("/lines/l1/book", "book"),
    ("/machines/m1/book", "book"), ("/machines/m1/pm", "machines"), ("/login", None), ("/admin/pilots/x", "admin"),
    ("/my-lines", "my-lines"), ("/plant/p1", "plant"),
])
def test_paths_map_to_the_most_specific_page(path, key):
    assert A.page_for_path(path) == key


def test_every_web_route_has_a_row_or_is_public():
    app = A.WEB_MATRIX.parents[2] / "app"
    missing = []
    for page in app.rglob("page.tsx"):
        route = "/" + "/".join(p for p in page.relative_to(app).parts[:-1] if not p.startswith("("))
        sample = "/".join("x1" if s.startswith("[") else s for s in route.split("/")) or "/"
        if A.page_for_path(sample) is None and not any(A._pattern(r)[0].match(sample) for r in A.PUBLIC_ROUTES):
            missing.append(route)
    assert not missing, f"routes with no page key: {sorted(missing)}"


def test_every_sidebar_page_key_has_a_row():
    import re

    nav = (A.WEB_MATRIX.parents[2] / "components" / "shell" / "nav-items.ts").read_text(encoding="utf-8")
    keys = set(re.findall(r'key: "([a-z0-9-]+)", href:', nav))
    assert keys and not keys - set(A.BY_KEY), sorted(keys - set(A.BY_KEY))


def test_the_web_copy_of_the_matrix_is_current():
    assert A.WEB_MATRIX.read_text(encoding="utf-8") == A.export(), "run: python -m rules.access"
