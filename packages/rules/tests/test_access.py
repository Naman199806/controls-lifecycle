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
    for key in ("home", "me", "tickets", "work-orders", "my-work", "alerts", "goals", "review"):
        assert A.access_for(key, v) == "open", key
    # Brief 246: shared plant facts are read-only for departments that don't work in them.
    for key in ("lines", "machines", "book", "reports", "weekly-review", "my-line"):
        assert A.access_for(key, v) in ("open", "read-only"), key


def test_setup_pages_follow_the_206_keys():
    pm, tech, ctrl = A.Viewer("plant_leadership", "manager"), A.Viewer("maintenance"), A.Viewer("controls")
    assert A.access_for("settings", pm) == "open"
    assert A.access_for("settings", tech) == "none"
    assert A.access_for("permissions", pm) == "read-only"      # permissions.edit is admin only
    assert A.access_for("audit", pm) == "none"                 # audit.read is admin only
    assert A.access_for("admin", pm) == "none"
    assert A.access_for("connect-data", ctrl) == "open"
    assert A.access_for("connect-data", tech) == "none"          # brief 246: controls only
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


# ---- brief 246: each department sees its own work ----------------------------------------------------------------------

@pytest.mark.parametrize("department", A.DEPARTMENTS)
def test_the_sidebar_is_the_agreed_row_and_every_page_in_it_is_open(department):
    rows = A.SIDEBAR[department]
    assert 6 <= len(rows) <= 9, department
    v = A.Viewer(department, "individual")
    for key, _label in rows:
        assert key in A.BY_KEY, key
        assert A.access_for(key, v) == "open", (department, key)
    assert len({k for k, _ in rows}) == len(rows)


@pytest.mark.parametrize("department", A.DEPARTMENTS)
@pytest.mark.parametrize("level", ["individual", "lead"])
def test_no_department_opens_more_than_30_pages(department, level):
    assert A.counts(department, level)[A.OPEN] <= 30


def test_the_sidebar_matches_docs_departments_md():
    docs = (A.WEB_MATRIX.parents[4] / "docs" / "departments.md").read_text(encoding="utf-8")
    table = docs.split("## What each department sees in the sidebar", 1)[1]
    want = {}
    for line in table.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) == 2 and cells[0] not in ("Department", "---"):
            want[cells[0]] = [x.strip() for x in cells[1].split(",")]
    names = {"plant_leadership": "Plant leadership", "production": "Production", "maintenance": "Maintenance and reliability",
             "quality": "Quality", "controls": "Controls and automation", "process_engineering": "Process engineering",
             "continuous_improvement": "Continuous improvement", "npi": "NPI / launch"}
    for d, rows in A.SIDEBAR.items():
        assert [l or A.BY_KEY[k].label for k, l in rows] == want[names[d]], d


def test_quality_does_not_see_specialist_tools_and_the_server_follows():
    q = A.Viewer("quality")
    for key in ("hmi", "what-changed", "spares", "sourcing", "cad", "migrate", "add-data", "connect-data", "roi", "use-cases"):
        assert A.access_for(key, q) == "none", key
    assert A.access_for("book", q) == "open" and A.access_for("machines", q) == "read-only"


def test_three_tiers_for_non_controls_and_non_leadership():
    for d in A.DEPARTMENTS:
        v = A.Viewer(d)
        if d != "controls":
            assert all(A.access_for(k, v) == "none" for k in ("hmi", "migrate", "add-data", "connect-data")), d
        if d not in ("plant_leadership", "continuous_improvement"):
            assert all(A.access_for(k, v) == "none" for k in ("roi", "use-cases")), d
    assert A.access_for("roi", A.Viewer("continuous_improvement")) == "open"


def test_every_row_has_a_one_line_why():
    assert all(p.why.strip() and "\n" not in p.why for p in A.PAGES)


def test_print_the_persona_audit_table(capsys):
    table = A.audit()
    with capsys.disabled():
        print("\n" + table)
    import os
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write("### Persona audit (brief 246)\n\n" + table + "\n")
    assert table.count("\n") == 2 + 2 * len(A.DEPARTMENTS) - 1
