"""Engineering library and machine knowledge repository (brief 106) against a real Postgres with RLS.
Skipped without a database (see conftest)."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from store import library, lines, machines, plants
from store.errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound

SHA = "a" * 64


def setup(s, tag=None):
    tag = tag or uuid.uuid4().hex[:6]
    p = plants.create(s, f"Lib plant {tag}")
    ln = lines.create(s, p.id, f"Line {tag}")
    return ln, machines.create(s, ln.id, f"Press {tag}")


def rev(**kw):
    d = dict(file_ref=f"{uuid.uuid4().hex}.pdf", filename="manual.pdf", media_type="application/pdf",
             size_bytes=1234, sha256=SHA)
    d.update(kw)
    return library.RevisionIn(**d)


def test_item_revisions_release_and_supersede(a):
    with a() as s:
        ln, m = setup(s)
        it = library.create_item(s, library.ItemIn(line_id=ln.id, kind="maintenance", title=" Press PM manual ",
                                                   machine_id=m.id, tags=["pm", " PM ", "hydraulics"]))
        assert (it.scope, it.scope_id, it.title, it.tags, it.machine_name) == ("machine", m.id, "Press PM manual",
                                                                               ["pm", "hydraulics"], m.name)
        a_ = library.add_revision(s, it.id, rev())
        assert (a_.label, a_.status) == ("A", "draft")
        assert library.get_item(s, it.id).current_revision_id is None
        with pytest.raises(StoreInvalidInput):
            library.release_revision(s, a_.id, approver_name="  ")
        a_ = library.release_revision(s, a_.id, approver_name="Dana Lee")
        assert a_.status == "released" and a_.approver_name == "Dana Lee" and a_.released_by is not None
        with pytest.raises(StoreInvalidTransition):
            library.release_revision(s, a_.id, approver_name="Dana Lee")
        with pytest.raises(StoreInvalidInput):                       # later revisions need a change note
            library.add_revision(s, it.id, rev())
        b_ = library.add_revision(s, it.id, rev(change_note="New seal kit", filename="manual-b.pdf"))
        assert b_.label == "B"
        # a newer draft supersedes an unreleased draft, never the released one
        c_ = library.add_revision(s, it.id, rev(change_note="Typo fix"))
        assert library.get_revision(s, b_.id).status == "superseded"
        assert library.get_revision(s, a_.id).status == "released"
        library.release_revision(s, c_.id, approver_name="Sam Ortiz")
        revs = library.list_revisions(s, it.id)
        assert [(r.label, r.status) for r in revs] == [("A", "superseded"), ("B", "superseded"), ("C", "released")]
        got = library.get_item(s, it.id)
        assert got.current_revision_id == c_.id and got.current_label == "C" and got.revision_count == 3


def test_number_scheme_and_explicit_labels(a):
    with a() as s:
        ln, _ = setup(s)
        it = library.create_item(s, library.ItemIn(line_id=ln.id, kind="drawing", title="Guard", rev_scheme="number"))
        assert it.scope == "line" and it.scope_id == ln.id
        assert library.add_revision(s, it.id, rev()).label == "1.0"
        assert library.add_revision(s, it.id, rev(change_note="x")).label == "1.1"
        assert library.add_revision(s, it.id, rev(change_note="y", label="2.0")).label == "2.0"
        assert library.add_revision(s, it.id, rev(change_note="z")).label == "2.1"
        with pytest.raises(StoreInvalidInput):
            library.add_revision(s, it.id, rev(change_note="dup", label="2.0"))
        body = library.add_revision(s, it.id, library.RevisionIn(body={"text": "structured"}, change_note="b"))
        assert body.body == {"text": "structured"} and body.file_ref is None
        with pytest.raises(StoreInvalidInput):
            library.add_revision(s, it.id, library.RevisionIn(change_note="nothing"))


def test_list_filter_search_and_machine_view(a):
    with a() as s:
        ln, m = setup(s)
        other = machines.create(s, ln.id, "Other")
        mk = lambda kind, title, **kw: library.create_item(  # noqa: E731
            s, library.ItemIn(line_id=ln.id, kind=kind, title=title, **kw))
        d1 = mk("design", "Gripper finger", machine_id=m.id, tags=["gripper"])
        mk("fixture", "Weld nest", tags=["weld"])
        mk("maintenance", "Lube chart", machine_id=other.id)
        assert {i.title for i in library.list_items(s, ln.id).items} == {"Gripper finger", "Weld nest", "Lube chart"}
        assert {i.title for i in library.list_items(s, ln.id, kind=["design", "fixture"]).items} == {
            "Gripper finger", "Weld nest"}
        assert [i.title for i in library.list_items(s, ln.id, q="NEST").items] == ["Weld nest"]
        assert [i.title for i in library.list_items(s, ln.id, tag="gripper").items] == ["Gripper finger"]
        assert [i.id for i in library.list_for_machine(s, m.id)] == [d1.id]
        page = library.list_items(s, ln.id, limit=2)
        assert len(page.items) == 2 and page.next_cursor
        with pytest.raises(StoreInvalidInput):
            mk("nonsense", "x")
        foreign_line_machine = machines.create(s, setup(s)[0].id, "Elsewhere")
        with pytest.raises(StoreInvalidInput):
            mk("design", "x", machine_id=foreign_line_machine.id)
        cad = uuid.uuid4()
        linked = mk("design", "Bracket (CAD)", cad_part_id=cad)
        assert library.find_by_cad_part(s, cad).id == linked.id
        up = library.update_item(s, d1.id, title="Gripper finger v2", tags=["gripper", "robot"], kind="design")
        assert up.title == "Gripper finger v2" and up.tags == ["gripper", "robot"]


def test_line_export_lists_every_item_with_its_revisions(a):
    with a() as s:
        ln, m = setup(s)
        it = library.create_item(s, library.ItemIn(line_id=ln.id, kind="procedure", title="Changeover"))
        r1 = library.add_revision(s, it.id, rev())
        library.release_revision(s, r1.id, approver_name="Dana")
        library.add_revision(s, it.id, rev(change_note="draft"))
        library.create_item(s, library.ItemIn(line_id=ln.id, kind="other", title="Empty"))
        got = library.line_export(s, ln.id)
        assert [(i.title, [r.label for r in rs]) for i, rs in got] == [("Changeover", ["A", "B"]), ("Empty", [])]


def test_machine_knowledge_versions_conflict_and_restore(a):
    with a() as s:
        _, m = setup(s)
        k = library.knowledge(s, m.id)
        assert [n.section for n in k] == list(library.SECTIONS) and all(n.version == 0 for n in k)
        n1 = library.save_section(s, m.id, "known_issues", "- Cam wear causes jams", base_version=0, note="first")
        assert (n1.version, n1.edited_by is not None) == (1, True)
        with pytest.raises(StoreInvalidTransition):                     # someone saved in between
            library.save_section(s, m.id, "known_issues", "stale", base_version=0)
        library.save_section(s, m.id, "known_issues", "- Cam wear causes jams\n- Sensor drift", base_version=1)
        r = library.restore_section(s, m.id, "known_issues", 1)
        assert (r.version, r.body, r.restored_from) == (3, "- Cam wear causes jams", 1)
        assert [h.version for h in library.section_history(s, m.id, "known_issues")] == [3, 2, 1]
        with pytest.raises(StoreInvalidInput):
            library.save_section(s, m.id, "gossip", "x", base_version=0)
        with pytest.raises(StoreNotFound):
            library.restore_section(s, m.id, "known_issues", 9)


def test_suggestions_dedupe_accept_edit_reject(a):
    with a() as s:
        _, m = setup(s)
        cites = [{"kind": "incident", "id": str(uuid.uuid4()), "label": "Infeed jam"}]
        got = library.add_suggestions(s, [
            library.SuggestionIn(machine_id=m.id, section="known_issues", text="Cam wear causes infeed jams",
                                 cites=cites, source_key="incident:1", model="fake"),
            library.SuggestionIn(machine_id=m.id, section="settings", text="Set the cam gap to 0.2 mm",
                                 cites=cites, source_key="incident:2")])
        assert len(got) == 2
        again = library.add_suggestions(s, [library.SuggestionIn(machine_id=m.id, section="known_issues", text="dup",
                                                                 cites=cites, source_key="incident:1")])
        assert again == [] and library.known_source_keys(s, m.id) == {"incident:1", "incident:2"}
        sug, note = library.decide_suggestion(s, got[0].id, "accept", text="Cam wear causes infeed jams (fixed by "
                                                                            "replacing the cam follower)")
        assert sug.status == "accepted" and note is not None and note.version == 1
        assert note.body == "- Cam wear causes infeed jams (fixed by replacing the cam follower)"
        assert note.suggestion_id == sug.id
        with pytest.raises(StoreInvalidTransition):
            library.decide_suggestion(s, got[0].id, "reject")
        rej, none = library.decide_suggestion(s, got[1].id, "reject")
        assert rej.status == "rejected" and none is None
        assert library.list_suggestions(s, m.id) == []
        assert len(library.list_suggestions(s, m.id, status=None)) == 2


def test_knowledge_sources_reads_incidents_reports_and_work_orders(a, svc, tenants):
    t0 = datetime.now(timezone.utc) - timedelta(days=10)
    with a() as s:
        ln, m = setup(s)
        inc = uuid.uuid4()
        s.conn.execute(text("insert into incident (id, tenant_id, machine_id, line_id, title, status, severity, "
                            "started_at, resolved_at, fix_text) values (:i, :t, :m, :l, 'Infeed jams', 'resolved', 2, "
                            ":t0, :t1, 'Replaced the cam follower')"),
                       {"i": inc, "t": s.tenant_id, "m": m.id, "l": ln.id, "t0": t0, "t1": t0 + timedelta(hours=1)})
        s.conn.execute(text("insert into incident (id, tenant_id, machine_id, line_id, title, status, severity, "
                            "started_at) values (:i, :t, :m, :l, 'Still open', 'open', 2, :t0)"),
                       {"i": uuid.uuid4(), "t": s.tenant_id, "m": m.id, "l": ln.id, "t0": t0})
        s.conn.execute(text("insert into problem_report (id, tenant_id, incident_id, machine_id, line_id, kind, "
                            "status, title, root_cause, permanent_fixes, approved_at) values (:i, :t, :inc, :m, :l, "
                            "'8d', 'approved', '8D infeed', 'Cam follower worn past limit', '[\"PM every 500 h\"]', "
                            "now())"), {"i": uuid.uuid4(), "t": s.tenant_id, "inc": inc, "m": m.id, "l": ln.id})
        s.conn.execute(text("insert into work_order (tenant_id, machine_id, opened_on, description) values "
                            "(:t, :m, current_date, 'Replace cam follower bearing')"), {"t": s.tenant_id, "m": m.id})
        src = library.knowledge_sources(s, m.id, since=t0 - timedelta(days=1))
        assert [x.kind for x in src] == ["incident", "report", "work_order"]
        assert src[0].title == "Infeed jams" and "cam follower" in src[0].text
        assert "Cam follower worn" in src[1].text and "PM every 500 h" in src[1].text
        assert src[2].text == "Replace cam follower bearing"


def fmea_row(i=0, **kw):
    data = {"item": f"OP{i}", "failure_mode": "Not seated", "effect": "Noise", "cause": "Worn tool",
            "severity": 7, "occurrence": 4, "detection": 3}
    data.update(kw)
    return library.FmeaRowIn(data=data, severity=data.get("severity"), occurrence=data.get("occurrence"),
                             detection=data.get("detection"), rpn=84, ap="M")


def test_fmea_revisions_like_documents(a):
    with a() as s:
        ln, m = setup(s)
        f = library.create_fmea(s, library.FmeaIn(line_id=ln.id, type="pfmea", title="Press-fit PFMEA",
                                                  machine_id=m.id), [fmea_row(1), fmea_row(2)])
        assert (f.revision, f.status, f.family_id, len(f.rows)) == ("A", "draft", f.id, 2)
        f = library.replace_rows(s, f.id, [fmea_row(1), fmea_row(2), fmea_row(3, source=1)])
        assert [r.data["item"] for r in f.rows] == ["OP1", "OP2", "OP3"] and f.rows[0].position == 0
        with pytest.raises(StoreInvalidTransition):
            library.new_fmea_revision(s, f.id, change_note="too early")      # a draft is already open
        f = library.release_fmea(s, f.id, approver_name="Dana Lee")
        with pytest.raises(StoreInvalidTransition):
            library.replace_rows(s, f.id, [])
        b_ = library.new_fmea_revision(s, f.id, change_note="Add OP40")
        assert (b_.revision, b_.status, b_.family_id, len(b_.rows)) == ("B", "draft", f.id, 3)
        b_ = library.release_fmea(s, b_.id, approver_name="Sam")
        fam = library.fmea_family(s, f.id)
        assert [(x.revision, x.status) for x in fam] == [("A", "superseded"), ("B", "released")]
        listed = library.list_fmeas(s, ln.id, type="pfmea")
        assert {x.id for x in listed.items} == {f.id, b_.id} and listed.items[0].row_count == 3
        with pytest.raises(StoreInvalidInput):
            library.create_fmea(s, library.FmeaIn(line_id=ln.id, type="xfmea", title="x"), [])


def test_doe_study_round_trip(a):
    with a() as s:
        ln, m = setup(s)
        d = library.create_study(s, library.DoeIn(line_id=ln.id, machine_id=m.id, title="Seal temp",
                                                  factors=[{"name": "Temp", "low": 150, "high": 180}],
                                                  responses=[{"name": "Peel", "goal": "maximize"}],
                                                  design={"runs_count": 2}))
        assert d.status == "designed" and d.results == {} and d.analysis is None
        d = library.save_results(s, d.id, results={"Peel": {"1": [3.1], "2": [4.0]}},
                                 analysis={"Peel": {"method": "none"}}, status="analysed")
        assert d.status == "analysed" and d.results["Peel"]["2"] == [4.0]
        assert [x.id for x in library.list_studies(s, ln.id).items] == [d.id]


def test_rls_isolates_every_table(a, b):
    with a() as s:
        ln, m = setup(s)
        it = library.create_item(s, library.ItemIn(line_id=ln.id, kind="design", title="Secret"))
        r = library.add_revision(s, it.id, rev())
        f = library.create_fmea(s, library.FmeaIn(line_id=ln.id, type="dfmea", title="D"), [fmea_row()])
        d = library.create_study(s, library.DoeIn(line_id=ln.id, title="S", factors=[], responses=[], design={}))
        library.save_section(s, m.id, "overview", "Secret", base_version=0)
        (sug,) = library.add_suggestions(s, [library.SuggestionIn(machine_id=m.id, section="tips", text="t",
                                                                  cites=[], source_key="k")])
    with b() as s:
        for fn, arg in ((library.get_item, it.id), (library.get_revision, r.id), (library.get_fmea, f.id),
                        (library.get_study, d.id)):
            with pytest.raises(StoreNotFound):
                fn(s, arg)
        assert library.list_items(s, ln.id).items == []
        with pytest.raises(StoreNotFound):
            library.knowledge(s, m.id)
        with pytest.raises(StoreNotFound):
            library.decide_suggestion(s, sug.id, "reject")
        with pytest.raises(StoreNotFound):
            library.create_item(s, library.ItemIn(line_id=ln.id, kind="design", title="x"))
        for table in ("library_item", "library_revision", "fmea", "fmea_row", "doe_study", "machine_note",
                      "knowledge_suggestion"):
            assert s.conn.execute(text(f"select count(*) from {table}")).scalar_one() == 0
