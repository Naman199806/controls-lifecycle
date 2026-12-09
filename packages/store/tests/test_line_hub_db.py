"""Line Hub store (brief 121) against a real Postgres with RLS. Skipped without a DB. Synthetic data only."""
from __future__ import annotations

import uuid
from datetime import date

import pytest
from sqlalchemy import text

from store import library, lines, machines, plants, tenant_session
from store import line_hub as hub
from store.errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound

GUIDE = "1. Check the starwheel for a jammed cap.\n2. Clear it.\n3. Reset E21 on the HMI."
GUIDE_V2 = "1. Check the starwheel for a jammed cap.\n2. Clear it with the hook tool.\n3. Reset E21 on the HMI."


@pytest.fixture
def people(engine, tenants):
    """Tenant A's owner plus three more members: a backup, a maintenance tech, and an admin."""
    t = tenants[0]
    out = {"owner": t.user_id}
    with engine.begin() as conn:
        for name, role in (("backup", "member"), ("tech", "member"), ("admin", "admin"), ("eng", "member")):
            uid = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)"),
                         {"t": t.tenant_id, "u": uid, "r": role})
            out[name] = uid
    return {k: (lambda u=u: tenant_session(engine, t.tenant_id, u)) for k, u in out.items()}, out


def a_line(s):
    tag = uuid.uuid4().hex[:6]
    p = plants.create(s, f"Hub plant {tag}")
    ln = lines.create(s, p.id, f"Capper line {tag}")
    m = machines.create(s, ln.id, "Capper 1")
    return ln, m


def stewards(s, line_id, ids, **owner_kw):
    return hub.set_stewards(s, line_id, [
        hub.StewardIn(user_id=ids["owner"], role="owner", display_name="Olga Owner", **owner_kw),
        hub.StewardIn(user_id=ids["backup"], role="backup", display_name="Ben Backup"),
    ])


def draft(s, line_id, machine_id=None, *, title="Capper jam E21", body=GUIDE, **kw):
    return hub.create_item(s, hub.WorkItemIn(kind="troubleshooting", title=title, body=body, line_id=line_id,
                                             machine_id=machine_id, **kw))


def open_cr(s, line_id, items, **kw):
    return hub.open_change_request(s, line_id, item_ids=[i.id for i in items], title=kw.pop("title", "E21 guide"),
                                   reason=kw.pop("reason", "Techs keep asking how to clear E21"),
                                   author_name=kw.pop("author_name", "Erin Engineer"), **kw)


# ---- stewards -----------------------------------------------------------------------------------

def test_stewards_one_owner_and_away_dates(people):
    as_, ids = people
    with as_["owner"]() as s:
        ln, _ = a_line(s)
        got = stewards(s, ln.id, ids)
        assert [(x.role, x.display_name) for x in got] == [("owner", "Olga Owner"), ("backup", "Ben Backup")]
        with pytest.raises(StoreInvalidInput):
            hub.set_stewards(s, ln.id, [hub.StewardIn(ids["owner"], "owner", "A"),
                                        hub.StewardIn(ids["backup"], "owner", "B")])
        with pytest.raises(StoreInvalidInput):
            hub.set_stewards(s, ln.id, [hub.StewardIn(uuid.uuid4(), "owner", "Not a member")])
        away = hub.set_away(s, ln.id, ids["owner"], date(2026, 12, 7), date(2026, 12, 20))
        assert (away.away_from, away.away_until) == (date(2026, 12, 7), date(2026, 12, 20))
        with pytest.raises(StoreInvalidInput):
            hub.set_away(s, ln.id, ids["owner"], date(2026, 12, 9), date(2026, 12, 1))
        assert hub.set_away(s, ln.id, ids["owner"], None, None).away_until is None
        with pytest.raises(StoreNotFound):
            hub.set_away(s, ln.id, ids["tech"], date(2026, 12, 9), None)
        assert [x.line_id for x in hub.stewardships(s, ids["backup"])] == [ln.id]


# ---- workspace and RLS -----------------------------------------------------------------------------

def test_a_private_item_is_invisible_to_others_and_shared_is_visible_to_named_people(people):
    as_, ids = people
    with as_["eng"]() as s:
        ln, m = a_line(s)
        mine = draft(s, ln.id, m.id)
        shared = draft(s, ln.id, title="Retrofit notes", visibility="shared", shared_with=[ids["backup"]])
        proj = hub.create_project(s, hub.ProjectIn(title="2027 capper retrofit", line_id=ln.id, horizon="long"))
        moved = hub.update_item(s, shared.id, project_id=proj.id, body="Servo sizing: see drawing 4410")
        assert moved.project_id == proj.id and moved.body.startswith("Servo")
        assert {i.id for i in hub.list_items(s).items} == {mine.id, shared.id}
    with as_["admin"]() as s:                       # an admin does not read drafts either
        with pytest.raises(StoreNotFound):
            hub.get_item(s, mine.id)
        assert hub.list_items(s).items == []
        assert hub.list_projects(s) == []
    with as_["backup"]() as s:
        assert [i.id for i in hub.list_items(s).items] == [shared.id]
        assert hub.get_item(s, shared.id).title == "Retrofit notes"
        with pytest.raises(StoreNotFound):          # shared to read, not to edit
            hub.update_item(s, shared.id, title="Mine now")
        with pytest.raises(StoreNotFound):
            hub.get_item(s, mine.id)
    with as_["eng"]() as s:
        with pytest.raises(StoreInvalidInput):
            hub.share_item(s, mine.id, "shared", [])
        hub.share_item(s, shared.id, "private", [])
    with as_["backup"]() as s:
        assert hub.list_items(s).items == []


def test_another_tenant_sees_nothing(people, b):
    as_, ids = people
    with as_["owner"]() as s:
        ln, _ = a_line(s)
        stewards(s, ln.id, ids)
        it = draft(s, ln.id, visibility="shared", shared_with=[ids["backup"]])
        cr = open_cr(s, ln.id, [it], reviewers=[ids["backup"]])
    with b() as s:
        assert hub.list_stewards(s, ln.id) == []
        with pytest.raises(StoreNotFound):
            hub.get_change_request(s, cr.id)
        with pytest.raises(StoreNotFound):
            hub.get_item(s, it.id)


def test_validation(people):
    as_, ids = people
    with as_["eng"]() as s:
        ln, m = a_line(s)
        with pytest.raises(StoreInvalidInput):
            hub.create_item(s, hub.WorkItemIn(kind="poem", title="x", body="y", line_id=ln.id))
        with pytest.raises(StoreInvalidInput):
            hub.create_item(s, hub.WorkItemIn(kind="note", title=" ", body="y"))
        with pytest.raises(StoreInvalidInput):
            hub.create_item(s, hub.WorkItemIn(kind="note", title="x"))           # no body and no file
        with pytest.raises(StoreNotFound):
            hub.create_item(s, hub.WorkItemIn(kind="note", title="x", body="y", line_id=uuid.uuid4()))
        other, _ = a_line(s)
        with pytest.raises(StoreInvalidInput):
            hub.create_item(s, hub.WorkItemIn(kind="note", title="x", body="y", line_id=other.id, machine_id=m.id))
        note = hub.create_item(s, hub.WorkItemIn(kind="note", title="Scratch", body="no line"))
        assert note.line_id is None and note.visibility == "private"


# ---- publish: change request -> review -> merge into line main ----------------------------------------

def test_publish_review_merge_becomes_a_library_revision(people):
    as_, ids = people
    with as_["owner"]() as s:
        ln, m = a_line(s)
        stewards(s, ln.id, ids)
    with as_["eng"]() as s:
        it = draft(s, ln.id, m.id)
        cr = open_cr(s, ln.id, [it], reviewers=[ids["owner"], ids["backup"]],
                     routing={"primary": str(ids["owner"]), "rule": "REVIEW-ROUTE-1"})
        assert cr.status == "open" and cr.source == "workspace" and len(cr.items) == 1
        ci = cr.items[0]
        assert ci.before_body is None and ci.library_item_id is None
        assert cr.diff_summary == {"items": 1, "new": 1, "added": 3, "removed": 0}
        assert [d["op"] for d in ci.diff] == ["+", "+", "+"]
        assert hub.get_item(s, it.id).status == "in_review"
        with pytest.raises(StoreInvalidTransition):                 # one open request per item
            open_cr(s, ln.id, [it])
        with pytest.raises(StoreInvalidTransition):                 # nobody approves their own change
            hub.add_review(s, cr.id, "approve", reviewer_name="Erin Engineer")
    with as_["tech"]() as s:                                         # every member reads the request
        assert hub.get_change_request(s, cr.id).items[0].body == GUIDE
        with pytest.raises(StoreInvalidTransition):                  # not approved yet
            hub.merge(s, cr.id)
    with as_["backup"]() as s:
        r = hub.add_review(s, cr.id, "approve", reviewer_name="Ben Backup", covering_for="Olga Owner",
                           comment="Matches what we did on night shift")
        assert (r.status, r.approver_name, r.covering_for) == ("approved", "Ben Backup", "Olga Owner")
        merged = hub.merge(s, cr.id)
        assert merged.status == "merged" and merged.merged_at is not None
        lib_id = merged.items[0].library_item_id
        rev = library.get_revision(s, merged.items[0].revision_id)
        assert rev.status == "released" and rev.approver_name == "Ben Backup"
        assert rev.change_note == "Techs keep asking how to clear E21" and rev.body["text"] == GUIDE
        item = library.get_item(s, lib_id)
        assert item.kind == "maintenance" and "hub:troubleshooting" in item.tags and item.machine_id == m.id
    with as_["tech"]() as s:                                          # line main: every member reads it
        main = hub.line_main(s, ln.id).items
        assert [(x.title, x.kind, x.body, x.label) for x in main] == [("Capper jam E21", "troubleshooting", GUIDE, "A")]
        assert main[0].approver_name == "Ben Backup"
        act = hub.activity(s, ln.id)
        assert [(a.title, a.author_name, a.approver_name, a.covering_for) for a in act] == [
            ("E21 guide", "Erin Engineer", "Ben Backup", "Olga Owner")]
        detail = hub.main_item(s, lib_id)
        assert [h.label for h in detail.history] == ["A"]
    with as_["eng"]() as s:
        w = hub.get_item(s, it.id)
        assert (w.status, w.library_item_id) == ("published", lib_id)
        # edit again: the second publish is a new revision of the same main item, with a readable diff
        hub.update_item(s, it.id, body=GUIDE_V2)
        assert hub.get_item(s, it.id).status == "draft"
        cr2 = open_cr(s, ln.id, [it], title="Hook tool", reason="The hook tool is faster")
        d = cr2.items[0]
        assert d.library_item_id == lib_id and d.before_body == GUIDE
        assert [x for x in d.diff if x["op"] != " "] == [{"op": "-", "text": "2. Clear it."},
                                                          {"op": "+", "text": "2. Clear it with the hook tool."}]
        assert cr2.diff_summary == {"items": 1, "new": 0, "added": 1, "removed": 1}
    with as_["owner"]() as s:
        hub.add_review(s, cr2.id, "approve", reviewer_name="Olga Owner")
        hub.merge(s, cr2.id)
        main = hub.line_main(s, ln.id).items
        assert [(x.label, x.body) for x in main] == [("B", GUIDE_V2)]
        assert [h.label for h in hub.main_item(s, lib_id).history] == ["B", "A"]


def test_request_changes_resubmit_and_close(people):
    as_, ids = people
    with as_["owner"]() as s:
        ln, _ = a_line(s)
        stewards(s, ln.id, ids)
    with as_["eng"]() as s:
        it = draft(s, ln.id)
        cr = open_cr(s, ln.id, [it])
    with as_["owner"]() as s:
        r = hub.add_review(s, cr.id, "request_changes", reviewer_name="Olga Owner", comment="Add the torque value")
        assert r.status == "changes_requested" and r.reviews[-1].comment == "Add the torque value"
        with pytest.raises(StoreInvalidTransition):
            hub.merge(s, cr.id)
        with pytest.raises(StoreInvalidTransition):            # only the author resubmits
            hub.resubmit(s, cr.id)
    with as_["eng"]() as s:
        assert hub.get_item(s, it.id).status == "draft"         # back in the workspace to edit
        hub.update_item(s, it.id, body=GUIDE + "\n4. Torque the chuck to 2.5 Nm.")
        again = hub.resubmit(s, cr.id, routing={"rule": "REVIEW-ROUTE-1"}, reviewers=[ids["owner"]])
        assert again.status == "open" and "2.5 Nm" in again.items[0].body
        assert hub.get_item(s, it.id).status == "in_review"
        closed = hub.close(s, cr.id, "Superseded by the OEM bulletin")
        assert closed.status == "closed" and hub.get_item(s, it.id).status == "draft"
        with pytest.raises(StoreInvalidTransition):
            hub.close(s, cr.id, "again")


def test_items_must_be_mine_and_on_the_line(people):
    as_, ids = people
    with as_["owner"]() as s:
        ln, _ = a_line(s)
        other, _ = a_line(s)
        shared = draft(s, ln.id, visibility="shared", shared_with=[ids["eng"]])
    with as_["eng"]() as s:
        with pytest.raises(StoreInvalidInput):                   # can read it, can't publish someone else's draft
            open_cr(s, ln.id, [shared])
        wrong_line = draft(s, other.id)
        with pytest.raises(StoreInvalidInput):
            open_cr(s, ln.id, [wrong_line])
        with pytest.raises(StoreInvalidInput):
            hub.open_change_request(s, ln.id, item_ids=[], title="x", reason="y", author_name="E")
        free = hub.create_item(s, hub.WorkItemIn(kind="note", title="Loose note", body="cam timing 12 deg"))
        cr = open_cr(s, ln.id, [free])                          # a note with no line joins the line it is published to
        assert hub.get_item(s, free.id).line_id == ln.id and cr.items[0].kind == "note"


def test_floor_suggestion_and_branch_from_main(people):
    as_, ids = people
    with as_["owner"]() as s:
        ln, m = a_line(s)
        stewards(s, ln.id, ids)
        it = draft(s, ln.id, m.id)
        cr = open_cr(s, ln.id, [it])
    with as_["backup"]() as s:
        hub.add_review(s, cr.id, "approve", reviewer_name="Ben Backup")
        lib_id = hub.merge(s, cr.id).items[0].library_item_id
    with as_["tech"]() as s:
        sug = hub.suggest_edit(s, lib_id, body=GUIDE + "\n4. If E21 repeats, check the jam photo-eye.",
                               reason="Happened twice on nights", author_name="Tom Tech")
        assert sug.source == "floor_suggestion" and sug.items[0].workspace_item_id is None
        assert sug.items[0].before_body == GUIDE and sug.diff_summary["added"] == 1
        mine = hub.branch_from_main(s, lib_id)
        assert (mine.body, mine.library_item_id, mine.status, mine.line_id) == (GUIDE, lib_id, "draft", ln.id)
    with as_["owner"]() as s:
        hub.add_review(s, sug.id, "approve", reviewer_name="Olga Owner")
        hub.merge(s, sug.id)
        assert hub.line_main(s, ln.id).items[0].body.endswith("photo-eye.")


# ---- search and answers -----------------------------------------------------------------------------

def test_search_and_answer_sources_never_use_someone_elses_draft(people):
    as_, ids = people
    with as_["owner"]() as s:
        ln, m = a_line(s)
        stewards(s, ln.id, ids)
        it = draft(s, ln.id, m.id)
        cr = open_cr(s, ln.id, [it])
    with as_["backup"]() as s:
        hub.add_review(s, cr.id, "approve", reviewer_name="Ben Backup")
        hub.merge(s, cr.id)
    with as_["eng"]() as s:
        draft(s, ln.id, title="E21 starwheel shim idea", body="Try a 0.5 mm shim under the starwheel",
              visibility="shared", shared_with=[ids["tech"]])
        src = hub.answer_sources(s, ln.id, q="starwheel")
        assert [(x.label, x.title) for x in src] == [("line main", "Capper jam E21"),
                                                      ("draft", "E21 starwheel shim idea")]
        found = hub.search(s, "starwheel", line_id=ln.id)
        assert [x.title for x in found.main] == ["Capper jam E21"]
        assert [x.title for x in found.workspace] == ["E21 starwheel shim idea"]
    with as_["tech"]() as s:                                     # shared with the tech, but the tech doesn't own it
        src = hub.answer_sources(s, ln.id, q="starwheel")
        assert [x.label for x in src] == ["line main"]
        assert hub.search(s, "starwheel", line_id=ln.id).workspace == []   # search covers your own workspace


# ---- handover ----------------------------------------------------------------------------------------

def test_handover_moves_everything_and_removal_is_blocked_until_then(people, engine, svc, tenants):
    as_, ids = people
    with as_["owner"]() as s:
        ln, m = a_line(s)
        hub.set_stewards(s, ln.id, [hub.StewardIn(ids["owner"], "owner", "Olga Owner"),
                                    hub.StewardIn(ids["backup"], "backup", "Ben Backup"),
                                    hub.StewardIn(ids["eng"], "reviewer", "Erin Engineer")])
    with as_["eng"]() as s:
        d1 = draft(s, ln.id, m.id)
        d2 = draft(s, ln.id, title="PM note: cam follower", visibility="shared", shared_with=[ids["backup"]])
        proj = hub.create_project(s, hub.ProjectIn(title="Capper retrofit", line_id=ln.id))
        cr = open_cr(s, ln.id, [d1])
    # removing the engineer is blocked while they own line work
    with pytest.raises(Exception, match="LINE_HUB_HANDOVER_REQUIRED"):
        with svc() as s:
            s.conn.execute(text("delete from tenant_member where tenant_id = :t and user_id = :u"),
                           {"t": tenants[0].tenant_id, "u": ids["eng"]})
    with as_["eng"]() as s:                                       # not an admin
        with pytest.raises(hub.LineHubForbidden):
            hub.owned_by(s, ids["eng"])
    with as_["admin"]() as s:
        owned = hub.owned_by(s, ids["eng"])
        assert {(o.kind, o.title) for o in owned} >= {("workspace_item", "Capper jam E21"),
                                                     ("workspace_item", "PM note: cam follower"),
                                                     ("workspace_project", "Capper retrofit"),
                                                     ("change_request", "E21 guide"), ("stewardship", "reviewer")}
        with pytest.raises(StoreInvalidInput):
            hub.handover(s, ids["eng"], uuid.uuid4(), to_name="Nobody")
        h = hub.handover(s, ids["eng"], ids["backup"], to_name="Ben Backup")
        assert h.to_user == ids["backup"] and not h.skipped
        assert set(h.items_moved["workspace_items"]) == {str(d1.id), str(d2.id)}
        assert h.items_moved["change_requests"] == [str(cr.id)]
        assert hub.owned_by(s, ids["eng"]) == []
        assert [x.from_user for x in hub.list_handovers(s)] == [ids["eng"]]
    with as_["backup"]() as s:
        got = {i.id: i for i in hub.list_items(s).items}
        assert set(got) >= {d1.id, d2.id} and got[d2.id].visibility == "private"   # no longer shared with themselves
        assert hub.get_change_request(s, cr.id).author_id == ids["backup"]
        assert [p.id for p in hub.list_projects(s)] == [proj.id]
        assert {(x.user_id, x.role) for x in hub.list_stewards(s, ln.id)} == {(ids["owner"], "owner"),
                                                                             (ids["backup"], "backup")}
    with svc() as s:                                              # now the member can be removed
        s.conn.execute(text("delete from tenant_member where tenant_id = :t and user_id = :u"),
                       {"t": tenants[0].tenant_id, "u": ids["eng"]})


def test_an_owner_leaving_makes_the_backup_owner_and_skip_needs_a_reason(people, svc, tenants):
    as_, ids = people
    with as_["owner"]() as s:
        ln, _ = a_line(s)
        stewards(s, ln.id, ids)
    with as_["admin"]() as s:
        hub.handover(s, ids["owner"], ids["backup"], to_name="Ben Backup")
        assert [(x.user_id, x.role) for x in hub.list_stewards(s, ln.id)] == [(ids["backup"], "owner")]
        hub.set_stewards(s, ln.id, [hub.StewardIn(ids["backup"], "owner", "Ben Backup"),
                                    hub.StewardIn(ids["tech"], "backup", "Tom Tech")])
        with pytest.raises(StoreInvalidInput):
            hub.skip_handover(s, ids["tech"], reason=" ")
        sk = hub.skip_handover(s, ids["tech"], reason="Contractor; nothing of value in the workspace")
        assert sk.skipped and sk.to_user is None
    with svc() as s:                                             # skipped by an admin with a reason: removal allowed
        s.conn.execute(text("delete from tenant_member where tenant_id = :t and user_id = :u"),
                       {"t": tenants[0].tenant_id, "u": ids["tech"]})


# ---- one-time move of existing content into the flow -----------------------------------------------------

def test_suggestions_and_personal_notes_move_into_the_workspace_once(people):
    as_, ids = people
    with as_["owner"]() as s:
        ln, m = a_line(s)
        library.add_suggestions(s, [library.SuggestionIn(machine_id=m.id, section="known_issues",
                                                         text="E21 follows a cap feeder starve",
                                                         cites=[{"kind": "incident", "id": "i1"}], source_key="inc:i1")])
        res = hub.adopt_suggestions(s, ln.id)
        assert res.created == 1 and res.skipped == 0
        again = hub.adopt_suggestions(s, ln.id)
        assert again.created == 0 and again.skipped == 1
        items = hub.list_items(s, line_id=ln.id).items
        assert [(i.kind, i.source, i.machine_id, i.visibility) for i in items] == [
            ("machine_knowledge", "knowledge_suggestion", m.id, "private")]
        notes = [hub.PersonalNoteIn(key="phone:1", title="Night shift tip", body="Warm the glue gun 10 min first",
                                    line_id=ln.id)]
        assert hub.import_personal_notes(s, notes).created == 1
        assert hub.import_personal_notes(s, notes).created == 0
        with pytest.raises(StoreInvalidInput):
            hub.import_personal_notes(s, [hub.PersonalNoteIn(key="", title="x", body="y")])
    with as_["eng"]() as s:                                     # someone else's notes stay theirs
        assert hub.list_items(s, line_id=ln.id).items == []
