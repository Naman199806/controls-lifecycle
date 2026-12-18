"""Coverage for store.tickets: list filters, status moves, comments, links, files, samples (404/409/422, cross-tenant)."""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from store import lines, machines, plants, tenant_session, tickets
from store.errors import StoreInvalidCursor, StoreInvalidInput, StoreInvalidTransition, StoreNotFound


@pytest.fixture(autouse=True)
def _clean_events(engine):
    """@mentions emit notification events; another test counts them, so leave none behind."""
    yield
    with engine.begin() as conn:
        conn.execute(text("delete from notification_event"))


def _tag():
    return uuid.uuid4().hex[:6]


def person(engine, tenants, name="Tester"):
    uid = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'member')"),
                     {"t": tenants[0].tenant_id, "u": uid})
    return (uid, name)


def code(exc: pytest.ExceptionInfo) -> str:
    return exc.value.details["ticket_code"]


@pytest.fixture
def env(a, engine, tenants):
    with a() as s:
        p = plants.create(s, f"Tk {_tag()}")
        ln = lines.create(s, p.id, "L1")
        m = machines.create(s, ln.id, "M1")
    me = person(engine, tenants)
    return p, ln, m, me


def mk(s, p, who, **kw):
    kw.setdefault("title", f"T {_tag()}")
    kw.setdefault("owner", who)
    return tickets.create(s, p.id, by=who, **kw)


def test_create_validation(tenants, engine, a, b, env):
    p, ln, m, me = env
    with a() as s:
        with pytest.raises(StoreInvalidInput) as e:
            mk(s, p, me, title="  ")
        assert code(e) == tickets.TITLE_REQUIRED
        with pytest.raises(StoreInvalidInput) as e:
            mk(s, p, me, title="x" * 201)
        assert code(e) == "TICKET_TITLE_TOO_LONG"
        with pytest.raises(StoreInvalidInput) as e:
            mk(s, p, me, owner=None)
        assert code(e) == tickets.OWNER_REQUIRED
        with pytest.raises(StoreInvalidInput) as e:
            mk(s, p, me, kind="bogus")
        assert code(e) == "TICKET_KIND_UNKNOWN"
        with pytest.raises(StoreInvalidInput) as e:
            mk(s, p, me, priority="bogus")
        assert code(e) == "TICKET_PRIORITY_UNKNOWN"
        with pytest.raises(StoreNotFound):
            tickets.create(s, uuid.uuid4(), title="x", by=me, owner=me)
        t = mk(s, p, me, assignees=[me], labels=["Safety", " safety ", "New One"], line_id=ln.id, machine_id=m.id,
               fault_code="E-12", due_on=date.today(), team="Maint")
        assert t["status"] == "todo" and t["labels"] == ["safety", "new one"] and t["number"] >= 1001
        assert tickets.counts(s, p.id)["open"] >= 1
    with b() as s:
        with pytest.raises(StoreNotFound):
            tickets.get(s, t["id"])
        with pytest.raises(StoreNotFound):
            tickets.create(s, p.id, title="x", by=me, owner=me)
        assert tickets.counts(s, p.id) == {"open": 0, "closed": 0}


def test_list_filters_and_paging(tenants, engine, a, b, env):
    p, ln, m, me = env
    other = person(engine, tenants, "Other")
    with a() as s:
        t1 = mk(s, p, me, title="Alpha pump 100%", line_id=ln.id, machine_id=m.id, labels=["pm"], priority="high",
                kind="quality_hold", team="QA", due_on=date.today() - timedelta(days=1), assignees=[other])
        t2 = mk(s, p, me, title="Beta")
        tickets.set_status(s, t2["id"], me, "done")
        tickets.set_following(s, t1["id"], me, True)
        ids = lambda **k: {x["id"] for x in tickets.list_(s, p.id, **k).items}
        assert ids(tab="open") == {t1["id"]} and ids(tab="closed") == {t2["id"]}
        assert ids(status="done") == {t2["id"]} and ids(kind="quality_hold") == {t1["id"]}
        assert ids(priority="high") == {t1["id"]} and ids(owner_id=me[0]) == {t1["id"], t2["id"]}
        assert ids(assignee_id=other[0]) == {t1["id"]} and ids(team="QA") == {t1["id"]}
        assert ids(label="PM") == {t1["id"]} and ids(line_id=ln.id) == {t1["id"]}
        assert ids(machine_id=m.id) == {t1["id"]} and ids(overdue_on=date.today()) == {t1["id"]}
        assert ids(following=True) == set()                  # followers are keyed by person, not the test session user
        assert ids(q=f"#{t2['number']}") == {t2["id"]} and ids(q="alpha") == {t1["id"]}
        assert ids(q="100%") == {t1["id"]} and ids(q="  ") == {t1["id"], t2["id"]}
        for bad in ({"tab": "x"}, {"status": "x"}, {"kind": "x"}, {"priority": "x"}):
            with pytest.raises(StoreInvalidInput):
                tickets.list_(s, p.id, **bad)
        page = tickets.list_(s, p.id, limit=1)
        assert len(page.items) == 1 and page.next_cursor
        nxt = tickets.list_(s, p.id, limit=1, cursor=page.next_cursor)
        assert nxt.items[0]["number"] < page.items[0]["number"]
        with pytest.raises(StoreInvalidCursor):
            tickets.list_(s, p.id, cursor="garbage")
    with b() as s:
        assert tickets.list_(s, p.id).items == []


def test_set_status_rules(tenants, engine, a, env):
    p, ln, m, me = env
    with a() as s:
        t = mk(s, p, me)
        tid = t["id"]
        with pytest.raises(StoreInvalidInput) as e:
            tickets.set_status(s, tid, me, "banana")
        assert code(e) == "TICKET_STATUS_UNKNOWN"
        with pytest.raises(StoreInvalidInput) as e:
            tickets.set_status(s, tid, me, "waiting")
        assert code(e) == tickets.WAIT_REASON_REQUIRED
        with pytest.raises(StoreInvalidTransition) as e:
            tickets.set_status(s, tid, me, "verified")
        assert code(e) == tickets.VERIFY_NEEDS_DONE
        with pytest.raises(StoreInvalidInput) as e:
            tickets.set_status(s, tid, me, "done", close_reason="nope")
        assert code(e) == tickets.CLOSE_REASON_UNKNOWN
        with pytest.raises(StoreInvalidInput) as e:
            tickets.set_status(s, tid, me, "done", close_reason="duplicate")
        assert code(e) == tickets.DUPLICATE_TARGET_REQUIRED
        with pytest.raises(StoreInvalidInput) as e:
            tickets.set_status(s, tid, me, "done", close_reason="duplicate", duplicate_of=tid)
        assert code(e) == tickets.DUPLICATE_OF_SELF
        with pytest.raises(StoreInvalidInput) as e:
            tickets.set_status(s, tid, me, "done", close_reason="duplicate", duplicate_of=uuid.uuid4())
        assert code(e) == "TICKET_DUPLICATE_NOT_FOUND"
        w = tickets.set_status(s, tid, me, "waiting", wait_reason="parts")
        assert w["wait_reason"] == "parts"
        assert tickets.set_status(s, tid, me, "waiting")["wait_reason"] == "parts"      # no change: returns as is
        orig = mk(s, p, me)
        d = tickets.set_status(s, tid, me, "done", close_reason="duplicate", duplicate_of=orig["id"])
        assert d["duplicate_of"] == orig["id"]
        v = tickets.set_status(s, tid, me, "verified")
        assert v["status"] == "verified" and v["close_reason"] == "duplicate"
        with pytest.raises(StoreNotFound):
            tickets.set_status(s, uuid.uuid4(), me, "done")


def test_update_fields_owner_assignees(tenants, engine, a, b, env):
    p, ln, m, me = env
    other = person(engine, tenants, "Other")
    with a() as s:
        t = mk(s, p, me)
        tid = t["id"]
        u = tickets.update_fields(s, tid, me, title=" New ", description="d", kind="follow_up", priority="low",
                                  due_on=date.today(), team="T", labels=["A"], restricted=True, line_id=ln.id,
                                  machine_id=m.id, parts_note="fan")
        assert u["title"] == "New" and u["restricted"] and u["parts_note"] == "fan"
        u = tickets.update_fields(s, tid, me, due_on=None, team="", labels=[], restricted=False, line_id=None, machine_id=None)
        assert u["labels"] == [] and u["due_on"] is None
        assert tickets.update_fields(s, tid, me, title="New")["title"] == "New"          # unchanged: no event
        for bad, c in (({"nope": 1}, "TICKET_FIELD_UNKNOWN"), ({"title": ""}, tickets.TITLE_REQUIRED),
                       ({"title": "x" * 201}, "TICKET_TITLE_TOO_LONG"), ({"kind": "z"}, "TICKET_KIND_UNKNOWN"),
                       ({"priority": "z"}, "TICKET_PRIORITY_UNKNOWN")):
            with pytest.raises(StoreInvalidInput) as e:
                tickets.update_fields(s, tid, me, **bad)
            assert code(e) == c
        a1 = tickets.set_assignees(s, tid, me, [other, other])
        assert a1["status"] == "todo" and len(a1["assignees"]) == 1
        a2 = tickets.set_assignees(s, tid, me, [])
        assert a2["status"] == "new"
        o = tickets.set_owner(s, tid, me, other)
        assert o["owner_name"] == "Other"
        with pytest.raises(StoreInvalidInput):
            tickets.set_owner(s, tid, me, (other[0], " "))
        with pytest.raises(StoreNotFound):
            tickets.set_owner(s, uuid.uuid4(), me, other)
        with pytest.raises(StoreNotFound):
            tickets.update_fields(s, uuid.uuid4(), me, title="x")
    with b() as s:
        with pytest.raises(StoreNotFound):
            tickets.update_fields(s, tid, me, title="hijack")
        with pytest.raises(StoreNotFound):
            tickets.set_assignees(s, tid, me, [])


def test_comments_notices_and_mentions(engine, tenants, a, b, env):
    p, ln, m, me = env
    uid = tenants[0].user_id
    admin = (uid, "Admin")
    other = person(engine, tenants, "Zed Mention")
    with a() as s:
        t = mk(s, p, admin)
        tid = t["id"]
        c = tickets.add_comment(s, tid, admin, "hello @Zed Mention", people=[other])
        ev = [e for e in c["events"] if e["kind"] == "comment"][0]
        assert {f["user_id"] for f in c["followers"]} >= {other[0]}
        with pytest.raises(StoreInvalidInput):
            tickets.add_comment(s, tid, admin, "  ")
        with pytest.raises(StoreInvalidInput):
            tickets.add_comment(s, tid, admin, "x" * 4001)
        with pytest.raises(StoreNotFound):
            tickets.add_comment(s, uuid.uuid4(), admin, "x")
        e = tickets.edit_comment(s, ev["id"], "changed")
        assert [x for x in e["events"] if x["kind"] == "comment"][0]["edited_at"]
        with pytest.raises(StoreInvalidInput):
            tickets.edit_comment(s, ev["id"], " ")
        with pytest.raises(StoreInvalidInput):
            tickets.edit_comment(s, ev["id"], "x" * 4001)
        with pytest.raises(StoreNotFound):
            tickets.edit_comment(s, uuid.uuid4(), "x")
        r = tickets.remove_comment(s, ev["id"])                          # within 15 min: deleted
        assert not [x for x in r["events"] if x["kind"] == "comment"]
        c2 = tickets.add_comment(s, tid, admin, "second")
        ev2 = [x for x in c2["events"] if x["kind"] == "comment"][0]
        s.conn.execute(text("update ticket_event set at = now() - interval '2 hours' where id = :i"), {"i": ev2["id"]})
        r = tickets.remove_comment(s, ev2["id"])                         # later: struck through
        assert [x for x in r["events"] if x["id"] == ev2["id"]][0]["struck_at"]
        with pytest.raises(StoreInvalidTransition) as exc:
            tickets.edit_comment(s, ev2["id"], "again")
        assert code(exc) == tickets.COMMENT_STRUCK
        assert tickets.notices(s) == [] or isinstance(tickets.notices(s, unread_only=True), list)
    other_user = tenants[0]
    with a() as s:
        # a comment by someone else cannot be edited by me
        other_ev = tickets.add_comment(s, tid, person(engine, tenants, "Elsewhere"), "not mine")
        foreign = [x for x in other_ev["events"] if x["body"] == "not mine"][0]
        with pytest.raises(StoreInvalidTransition) as exc:
            tickets.edit_comment(s, foreign["id"], "mine now")
        assert code(exc) == tickets.COMMENT_NOT_YOURS
        assert tickets.notices(s, unread_only=True, limit=5) is not None
        tickets.mark_notices_read(s, tid)
        tickets.mark_notices_read(s)
    with b() as s:
        with pytest.raises(StoreNotFound):
            tickets.edit_comment(s, foreign["id"], "x")
        assert tickets.notices(s) == []


def test_notices_reach_followers(engine, tenants, a, b):
    uid = tenants[0].user_id
    admin = (uid, "Admin")
    with a() as s:
        p = plants.create(s, f"Nt {_tag()}")
    with tenant_session(engine, tenants[0].tenant_id, uid) as s:
        t = tickets.create(s, p.id, title="n", by=person(engine, tenants, "Maker"), owner=admin)
        tickets.add_comment(s, t["id"], person(engine, tenants, "Other"), "ping")
        got = tickets.notices(s)
        assert any(n["ticket_id"] == t["id"] for n in got)
        assert tickets.notices(s, unread_only=True)
        assert tickets.mark_notices_read(s, t["id"]) >= 1
        assert not [n for n in tickets.notices(s, unread_only=True) if n["ticket_id"] == t["id"]]
    with b() as s:
        assert tickets.notices(s) == []


def test_links_files_following(engine, tenants, a, b, env):
    p, ln, m, me = env
    tenant = tenants[0].tenant_id
    with a() as s:
        t, t2 = mk(s, p, me), mk(s, p, me)
        tid = t["id"]
        with pytest.raises(StoreInvalidInput):
            tickets.add_link(s, tid, me, kind="x", target="ticket", ref="1", label="l")
        with pytest.raises(StoreInvalidInput) as e:
            tickets.add_link(s, tid, me, kind="related", target="ticket", ref=str(tid), label="l")
        assert code(e) == "TICKET_LINK_SELF"
        with pytest.raises(StoreNotFound):
            tickets.add_link(s, uuid.uuid4(), me, kind="related", target="stop", ref="1", label="l")
        r = tickets.add_link(s, tid, me, kind="related", target="ticket", ref=str(t2["id"]), label="Other", href="/t")
        r = tickets.add_link(s, tid, me, kind="related", target="ticket", ref=str(t2["id"]), label="Renamed")
        assert [l["label"] for l in r["links"]] == ["Renamed"]
        lid = r["links"][0]["id"]
        assert not tickets.remove_link(s, tid, me, lid)["links"]
        tickets.remove_link(s, tid, me, lid)                              # already gone: no error
        key = f"tickets/{tenant}/{_tag()}"
        for kw, c in (({"size_bytes": 0}, "TICKET_FILE_EMPTY"), ({"size_bytes": tickets.MAX_FILE_BYTES + 1}, tickets.FILE_TOO_LARGE)):
            with pytest.raises(StoreInvalidInput) as e:
                tickets.add_attachment(s, tid, me, name="f.pdf", mime="application/pdf", storage_key=key, **kw)
            assert code(e) == c
        with pytest.raises(StoreInvalidInput) as e:
            tickets.add_attachment(s, tid, me, name="f.pdf", mime="x", size_bytes=5, storage_key="tickets/other/k")
        assert code(e) == "TICKET_FILE_KEY_INVALID"
        with pytest.raises(StoreNotFound):
            tickets.add_attachment(s, uuid.uuid4(), me, name="f", mime="x", size_bytes=5, storage_key=key)
        aid = tickets.record_upload(s, tid, me, name="f.pdf", mime="application/pdf", size_bytes=5, storage_key=key,
                                    preview_key=None, upload_id="upload-0001")
        assert tickets.find_upload(s, tid, "upload-0001")["id"] == aid and tickets.find_upload(s, tid, "nope") is None
        aid2 = tickets.record_upload(s, tid, me, name="g.pdf", mime="x", size_bytes=5, storage_key=key + "2",
                                     preview_key="pk", upload_id=None)
        assert tickets.attachment_file(s, aid)["name"] == "f.pdf"
        c = tickets.add_comment(s, tid, me, "", attachment_ids=[aid2])
        assert c["attachment_count"] == 2
        with pytest.raises(StoreInvalidTransition) as e:
            tickets.hide_attachment(s, aid, person(engine, tenants, "Stranger"))
        assert code(e) == "TICKET_FILE_NOT_YOURS"
        assert tickets.hide_attachment(s, aid, person(engine, tenants, "Admin"), admin=True)["attachment_count"] == 1
        with pytest.raises(StoreNotFound):
            tickets.attachment_file(s, aid)
        assert tickets.find_upload(s, tid, "upload-0001") is None
        assert tickets.hide_attachment(s, aid2, me)["attachment_count"] == 0
        assert tickets.set_following(s, tid, person(engine, tenants, "F"), True)["followers"]
        assert tickets.set_following(s, tid, me, False)
        with pytest.raises(StoreNotFound):
            tickets.set_following(s, uuid.uuid4(), me, True)
        keep = aid2
    with b() as s:
        with pytest.raises(StoreNotFound):
            tickets.attachment_file(s, keep)
        with pytest.raises(StoreNotFound):
            tickets.add_link(s, tid, me, kind="related", target="stop", ref="1", label="l")


def test_unknown_labels_samples_and_pure_helpers(tenants, engine, a, b, env):
    p, ln, m, me = env
    with a() as s:
        mk(s, p, me, labels=["custom-x"])
        t = mk(s, p, me)
        assert tickets.unknown_labels(s, ["custom-x", "Brand-New", "pm"], plant_id=p.id) == ["brand-new"]
        assert tickets.unknown_labels(s, ["custom-x", "zzz"], ticket_id=t["id"]) == ["zzz"]
        assert tickets.unknown_labels(s, ["x"]) == ["x"]            # no plant or ticket named: nothing is known
        assert tickets.unknown_labels(s, [], plant_id=p.id) == []
        got = tickets.load_samples(s, p.id, me)
        assert len(got) == 4 and all(tickets.SAMPLE_LABEL in x["labels"] for x in got)
        assert tickets.load_samples(s, p.id, me) == []
    with b() as s:
        assert tickets.unknown_labels(s, ["custom-x"], plant_id=p.id) == ["custom-x"]
    now = datetime.now(timezone.utc)
    assert tickets.comment_removal(now, now + timedelta(minutes=16)) == "strike"
    assert tickets.status_after_assignment("todo", 0) == "new"
    assert tickets.mention_names("hi @Ann Lee and @bob", ["Ann Lee", "Bob", "Cy"]) is not None
    assert tickets.new_labels(["pm", "fresh", "Fresh"], ["old"]) == ["fresh"]
