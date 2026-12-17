"""Org chart drag-to-move (brief 247): the move preview, the 10-minute undo and dotted lines to people, lines and projects.
Reads run on the in-memory sample org; the pure rules are called directly. Writes on a real database: tests/e2e/test_org_chart.py."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from api.routes import org as routes
from store.errors import StoreInvalidInput
from store.org_fake import FakeOrg
from v3_harness import make_client, principal

NOW = datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)


@pytest.fixture
def api(monkeypatch):
    org = FakeOrg()

    @contextmanager
    def open_(p):
        yield SimpleNamespace(user_id=p.user_id), org

    monkeypatch.setattr(routes, "_open", open_)
    client, who = make_client(routes.router)
    who.current = principal(user="u-dana.ortiz")
    return SimpleNamespace(client=client, who=who, org=org)


def pid(api, slug):
    return api.org.position_of(f"u-{slug}").id


def test_the_preview_lists_who_moves_and_the_new_chain(api):
    body = api.client.get(f"/org/positions/{pid(api, 'sup.filler')}/move-preview", params={"to": pid(api, "sup.pack")}).json()
    assert body["ok"] is True
    assert body["sentence"] == "Taylor Moss and 2 reports move from Chris Boyd to Casey Lund."
    assert {m["name"] for m in body["moving"]} == {"Taylor Moss", "Alex Gray", "Jamie Fox"}
    assert [c["name"] for c in body["chain"]][-1] == "Casey Lund" and body["chain"][0]["name"] == "Dana Ortiz"


def test_a_drop_on_the_own_branch_is_refused_with_the_cycle_rule(api):
    me, under = pid(api, "prod.akron"), pid(api, "op.one")
    body = api.client.get(f"/org/positions/{me}/move-preview", params={"to": under}).json()
    assert body["ok"] is False and "loop" in body["reason"]
    assert api.client.get(f"/org/positions/{me}/move-preview", params={"to": me}).json()["ok"] is False


def test_preview_to_the_top_and_unknown_seats(api):
    assert api.client.get(f"/org/positions/{pid(api, 'ci.lead')}/move-preview").json()["to"] == "the top"
    assert api.client.get("/org/positions/nope/move-preview").status_code == 404


def entry(action="org.position_moved", minutes=2, frm="a", to="b"):
    return SimpleNamespace(action=action, at=NOW - timedelta(minutes=minutes), target_id="p1", detail={"from": frm, "to": to})


def test_undo_goes_back_to_where_the_move_started():
    assert routes.undo_target([entry()], "p1", "b", NOW) == "a"


def test_undo_to_the_top_is_a_real_target():
    assert routes.undo_target([entry(frm=None)], "p1", "b", NOW) is None


@pytest.mark.parametrize("entries,current", [
    ([entry(minutes=11)], "b"),                              # older than ten minutes
    ([], "b"),                                               # nothing to undo
    ([entry(action="org.position_move_undone")], "b"),       # the last thing was already an undo
    ([entry()], "c"),                                        # moved again since, by hand
])
def test_undo_is_refused_when_it_is_late_done_already_or_stale(entries, current):
    with pytest.raises(StoreInvalidInput):
        routes.undo_target(entries, "p1", current, NOW)


def test_undo_uses_the_newest_move_only():
    newest, older = entry(frm="b", to="c", minutes=1), entry(frm="a", to="b", minutes=5)
    assert routes.undo_target([newest, older], "p1", "c", NOW) == "b"


def test_a_dotted_line_to_a_person_a_line_and_a_project_is_added_once():
    cur = [("line", "line-a1")]
    out = routes.dotted_after(cur, add=("area", "position:p2"))
    assert out == [("line", "line-a1"), ("area", "position:p2")]
    assert routes.dotted_after(out, add=("area", "position:p2")) == out
    assert routes.dotted_after(out, add=("project", "proj-1"))[-1] == ("project", "proj-1")


def test_a_dotted_line_is_removed_by_kind_and_target():
    cur = [("line", "line-a1"), ("area", "position:p2")]
    assert routes.dotted_after(cur, remove=("area", "position:p2")) == [("line", "line-a1")]
    assert routes.dotted_after(cur, remove=("area", "position:zzz")) == cur


def test_a_dotted_line_to_oneself_or_an_unknown_seat_is_refused(api):
    me = pid(api, "tech.one")
    with pytest.raises(StoreInvalidInput):
        routes.check_dotted_target(api.org, me, "area", f"position:{me}")
    with pytest.raises(StoreInvalidInput):
        routes.check_dotted_target(api.org, me, "area", "position:not-a-seat")
    routes.check_dotted_target(api.org, me, "area", f"position:{pid(api, 'sup.filler')}")
    routes.check_dotted_target(api.org, me, "line", "line-a1")


def test_the_dotted_label_of_a_person_is_their_name(api):
    seat = pid(api, "lee.park")
    labels = routes._labels({"plants": [], "lines": [], "machines": [], "projects": [], "teams": []}, api.org)
    assert routes.dotted_label(api.org, f"position:{seat}", labels) == "Lee Park"
    assert routes.dotted_label(api.org, "line-a1", {"line-a1": "Filler line 1"}) == "Filler line 1"


def test_the_new_writes_are_admin_only():
    from api.core.permissions import permission_actions
    wanted = {"/org/positions/{position_id}/move/undo", "/org/positions/{position_id}/dotted-lines/add",
              "/org/positions/{position_id}/dotted-lines/remove", "/org/positions/{position_id}/move-preview"}
    seen = {r.path: r for r in routes.router.routes if r.path in wanted}
    assert set(seen) == wanted
    assert all(permission_actions(r.dependant) == {"permissions.edit"} for r in seen.values())
