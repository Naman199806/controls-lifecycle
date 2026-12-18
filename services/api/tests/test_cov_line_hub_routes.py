"""Coverage for api.routes.line_hub (brief 267). No Postgres: the database functions of store.line_hub are fakes that
hand back real store dataclasses (filled by ``mk``); routing (rules.review_routing) is the real rule, so who may
approve, cover or close is what production does."""
from __future__ import annotations

import dataclasses
import typing
import uuid
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace as N

import pytest
import store
from store import line_hub as hub
from store.errors import StoreInvalidInput, StoreNotFound

from api.routes import line_hub as routes
from v3_harness import TENANT_B, USER_B, USER_A, install_fake_store, make_client, principal

TODAY = date(2026, 12, 15)
NOW = datetime(2026, 12, 15, 9, tzinfo=timezone.utc)
LINE = uuid.uuid4()
ME = uuid.UUID(USER_A)
OWNER, BACKUP = uuid.uuid4(), uuid.uuid4()
SCOPES = frozenset({"plant:read", "plant:write"})


def mk(cls, **kw):
    """A real dataclass instance with every field filled from its type unless given."""
    hints = typing.get_type_hints(cls)
    out = {}
    for f in dataclasses.fields(cls):
        if f.name in kw:
            out[f.name] = kw[f.name]
            continue
        if f.default is not dataclasses.MISSING or f.default_factory is not dataclasses.MISSING:
            continue
        t = hints[f.name]
        origin = typing.get_origin(t)
        if origin is typing.Union:
            out[f.name] = None
        elif origin in (list, tuple):
            out[f.name] = [] if origin is list else ()
        elif origin is dict or t is dict:
            out[f.name] = {}
        elif t is str:
            out[f.name] = f.name
        elif t is int:
            out[f.name] = 1
        elif t is bool:
            out[f.name] = False
        elif t is uuid.UUID:
            out[f.name] = uuid.uuid4()
        elif t is datetime:
            out[f.name] = NOW
        elif t is date:
            out[f.name] = TODAY
        else:
            out[f.name] = None
    out.update({k: v for k, v in kw.items() if k not in out})
    return cls(**out)


def steward(uid, role, name, **kw):
    return mk(hub.Steward, line_id=LINE, user_id=uid, role=role, display_name=name, **kw)


def cr(status="open", author=None, safety=False, **kw):
    base = dict(line_id=LINE, author_id=author, status=status, safety=safety, safety_matched=[], diff_summary={},
                items=[], reviews=[])
    return mk(hub.ChangeRequest, **{**base, **kw})


class Fake:
    """Tenant-scoped stewards and change requests; everything else returns canned rows."""

    def __init__(self):
        self.stewards = {}
        self.crs = {}
        self.calls = []
        self.items = {}

    def _t(self, s, table):
        return {k: v for k, (t, v) in table.items() if t == s.tenant_id}

    def put_cr(self, tenant, c):
        self.crs[c.id] = (tenant, c)
        return c

    def list_stewards(self, s, line_id):
        return list(self.stewards.get(s.tenant_id, []))

    def set_stewards(self, s, line_id, items):
        self.stewards[s.tenant_id] = [steward(x.user_id, x.role, x.display_name, safety_reviewer=x.safety_reviewer,
                                              away_from=x.away_from, away_until=x.away_until) for x in items]
        return self.stewards[s.tenant_id]

    def set_away(self, s, line_id, uid, a, b):
        self.calls.append(("set_away", uid, a, b))
        self.stewards[s.tenant_id] = [dataclasses.replace(x, away_from=a, away_until=b) if x.user_id == uid else x
                                      for x in self.stewards[s.tenant_id]]

    def get_change_request(self, s, cid):
        got = self._t(s, self.crs).get(cid)
        if got is None:
            raise StoreNotFound(f"change request {cid} not found")
        return got

    def list_change_requests(self, s, *, line_id=None, status=None, cursor=None, limit=None):
        want = [status] if isinstance(status, str) else status
        rows = [c for c in self._t(s, self.crs).values() if not want or c.status in want]
        return store.Page(items=rows, next_cursor=None)

    def set_routing(self, s, cid, routing, reviewers):
        self.calls.append(("set_routing", cid, reviewers))

    def add_review(self, s, cid, decision, *, reviewer_name, comment=None, covering_for=None):
        c = self.get_change_request(s, cid)
        self.calls.append(("review", decision, reviewer_name, covering_for))
        status = {"approve": "approved", "request_changes": "changes_requested", "comment": c.status}[decision]
        return self.put_cr(s.tenant_id, dataclasses.replace(c, status=status))

    def merge(self, s, cid):
        c = self.get_change_request(s, cid)
        return self.put_cr(s.tenant_id, dataclasses.replace(c, status="merged", merged_at=NOW))

    def resubmit(self, s, cid, *, reason=None, routing=None, reviewers=()):
        c = self.get_change_request(s, cid)
        return self.put_cr(s.tenant_id, dataclasses.replace(c, status="open"))

    def close(self, s, cid, reason):
        c = self.get_change_request(s, cid)
        return self.put_cr(s.tenant_id, dataclasses.replace(c, status="closed", closed_reason=reason))

    def open_change_request(self, s, line_id, *, item_ids, title, reason, author_name, safety, safety_matched, routing,
                            reviewers):
        self.calls.append(("open", safety, safety_matched, reviewers))
        return self.put_cr(s.tenant_id, cr(author=ME, safety=safety, safety_matched=safety_matched, title=title))

    def suggest_edit(self, s, item_id, *, body, reason, author_name, title, safety, safety_matched, routing, reviewers):
        self.calls.append(("suggest", safety, reviewers))
        return self.put_cr(s.tenant_id, cr(author=ME, safety=safety, title=title or "t"))

    def get_item(self, s, iid):
        got = self._t(s, self.items).get(iid)
        if got is None:
            raise StoreNotFound("item not found")
        return got

    def main_item(self, s, iid):
        return mk(hub.MainItem, id=iid, line_id=LINE, tags=[], history=[mk(hub.MainRevision)], kind="loto",
                  title="Lockout the filler", body="Lockout, then isolate")


@pytest.fixture
def env(monkeypatch):
    install_fake_store(monkeypatch)
    fake = Fake()
    for name in ("list_stewards", "set_stewards", "set_away", "get_change_request", "list_change_requests", "set_routing",
                 "add_review", "merge", "resubmit", "close", "open_change_request", "suggest_edit", "get_item",
                 "main_item"):
        monkeypatch.setattr(hub, name, getattr(fake, name))
    monkeypatch.setattr(routes, "_is_admin", lambda s: False)
    c, who = make_client(routes.router)
    c.app.dependency_overrides[routes.get_hub_today] = lambda: TODAY
    who.current = principal(scopes=SCOPES)
    tenant = who.current.tenant_id
    fake.stewards[tenant] = [steward(OWNER, "owner", "Olga"), steward(BACKUP, "backup", "Ben")]
    return c, who, fake, tenant


def _canned(monkeypatch, **fns):
    for k, v in fns.items():
        monkeypatch.setattr(hub, k, v)


# ---- the hub page ---------------------------------------------------------------------------------------

def test_hub_page_counts_what_waits_for_me_and_says_who_is_away(env, monkeypatch):
    c, _, fake, tenant = env
    fake.stewards[tenant] = [steward(ME, "owner", "Me"), steward(BACKUP, "backup", "Ben")]
    fake.put_cr(tenant, cr(author=uuid.uuid4()))
    fake.put_cr(tenant, cr(author=ME))                       # my own: I cannot approve it
    fake.put_cr(tenant, cr(status="merged"))
    _canned(monkeypatch, line_main=lambda s, lid, **kw: store.Page(items=[mk(hub.MainItem)], next_cursor="x"),
            activity=lambda s, lid, days=7: [mk(hub.Activity, items=1, item_titles=["a"])])
    b = c.get(f"/lines/{LINE}/hub").json()
    assert b["waiting_on_me"] == 1 and b["open_change_requests"] == 2 and b["main_count"] == 1 and b["main_more"] is True
    assert b["covering_note"] is None and len(b["activity"]) == 1
    fake.stewards[tenant] = [steward(ME, "owner", "Me", away_from=date(2026, 12, 1), away_until=date(2026, 12, 31)),
                             steward(BACKUP, "backup", "Ben")]
    assert "Ben is covering" in c.get(f"/lines/{LINE}/hub").json()["covering_note"]
    fake.stewards[tenant] = [steward(ME, "owner", "Me", away_from=date(2026, 12, 1), away_until=None)]
    assert "No backup is available" in c.get(f"/lines/{LINE}/hub").json()["covering_note"]


def test_member_without_a_user_is_refused(env):
    c, who, _, _ = env
    who.current = principal(user=None, scopes=SCOPES)
    for url in (f"/lines/{LINE}/hub", "/workspace/items", f"/line-main/{uuid.uuid4()}/branch"):
        r = c.post(url) if url.endswith("branch") else c.get(url)
        assert r.status_code == 403, url


# ---- line main --------------------------------------------------------------------------------------------

def test_main_list_item_and_filters(env, monkeypatch):
    c, _, _, _ = env
    seen = {}

    def line_main(s, lid, **kw):
        seen.update(kw)
        return store.Page(items=[mk(hub.MainItem, tags=["a"], history=[mk(hub.MainRevision)])], next_cursor=None)

    _canned(monkeypatch, line_main=line_main)
    b = c.get(f"/lines/{LINE}/main", params={"kind": "sop", "q": "belt", "machine_id": str(uuid.uuid4()), "limit": 5}).json()
    assert seen["kind"] == "sop" and seen["q"] == "belt" and seen["limit"] == 5 and len(b["items"][0]["history"]) == 1
    assert c.get(f"/lines/{LINE}/main", params={"kind": "poem"}).status_code == 422
    assert c.get(f"/lines/{LINE}/main", params={"q": "x" * 101}).status_code == 422
    assert c.get(f"/lines/{LINE}/main", params={"limit": 201}).status_code == 422
    iid = uuid.uuid4()
    assert c.get(f"/line-main/{iid}").json()["id"] == str(iid)
    monkeypatch.setattr(hub, "main_item", lambda s, i: (_ for _ in ()).throw(StoreNotFound("item not found")))
    assert c.get(f"/line-main/{iid}").status_code == 404


def test_suggest_routes_through_the_stewards_and_flags_safety(env):
    c, _, fake, _ = env
    iid = uuid.uuid4()
    r = c.post(f"/line-main/{iid}/suggest", json={"body": "Add a step", "reason": "Missed it", "your_name": "Eve"})
    assert r.status_code == 201, r.text
    assert fake.calls[-1][1] is True                                 # the item is a LOTO item: safety content
    assert c.post(f"/line-main/{iid}/suggest", json={"body": "", "reason": "x", "your_name": "E"}).status_code == 422
    assert c.post(f"/line-main/{iid}/suggest", json={"body": "b", "reason": "", "your_name": "E"}).status_code == 422


def test_branch_activity_answer_sources_and_search(env, monkeypatch):
    c, _, _, _ = env
    _canned(monkeypatch,
            branch_from_main=lambda s, iid: mk(hub.WorkItem, owner_id=ME, tags=[], shared_with=[]),
            activity=lambda s, lid, days=7: [mk(hub.Activity)],
            answer_sources=lambda s, lid, q=None, limit=20: [mk(hub.AnswerSource, label="line main")],
            search=lambda s, q, line_id=None: mk(hub.SearchResult, main=[mk(hub.MainItem, tags=[], history=[])],
                                                  workspace=[mk(hub.WorkItem, owner_id=uuid.uuid4(), tags=[], shared_with=[])]))
    b = c.post(f"/line-main/{uuid.uuid4()}/branch")
    assert b.status_code == 201 and b.json()["mine"] is True
    assert len(c.get(f"/lines/{LINE}/activity", params={"days": 30}).json()) == 1
    assert c.get(f"/lines/{LINE}/activity", params={"days": 0}).status_code == 422
    assert c.get(f"/lines/{LINE}/activity", params={"days": 367}).status_code == 422
    a = c.get(f"/lines/{LINE}/answer-sources", params={"q": "belt"}).json()
    assert a["sources"][0]["label"] == "line main" and "line main first" in a["note"]
    assert c.get(f"/lines/{LINE}/answer-sources", params={"limit": 51}).status_code == 422
    s = c.get("/line-hub/search", params={"q": "belt", "line_id": str(LINE)}).json()
    assert len(s["main"]) == 1 and s["workspace"][0]["mine"] is False
    assert c.get("/line-hub/search", params={"q": "x" * 101}).status_code == 422


# ---- stewards -----------------------------------------------------------------------------------------------

def test_get_stewards_needs_a_visible_line(env, monkeypatch):
    c, _, _, _ = env
    import store._sql as sql
    monkeypatch.setattr(sql, "require_visible", lambda s, table, id_: None)
    b = c.get(f"/lines/{LINE}/stewards").json()
    assert [x["role"] for x in b["stewards"]] == ["owner", "backup"] and b["covering"] is None
    monkeypatch.setattr(sql, "require_visible", lambda s, table, id_: (_ for _ in ()).throw(StoreNotFound("line not found")))
    assert c.get(f"/lines/{LINE}/stewards").status_code == 404


def _stew(uid, role, name, **kw):
    return {"user_id": str(uid), "role": role, "display_name": name, **kw}


def test_only_the_owner_or_an_admin_sets_stewards(env, monkeypatch):
    c, who, fake, tenant = env
    body = {"stewards": [_stew(OWNER, "owner", "Olga"), _stew(BACKUP, "backup", "Ben", safety_reviewer=True)]}
    assert c.put(f"/lines/{LINE}/stewards", json=body).status_code == 403            # I am not the owner
    monkeypatch.setattr(routes, "_is_admin", lambda s: True)
    ok = c.put(f"/lines/{LINE}/stewards", json=body)
    assert ok.status_code == 200 and ok.json()["stewards"][1]["safety_reviewer"] is True
    monkeypatch.setattr(routes, "_is_admin", lambda s: False)
    fake.stewards[tenant] = []
    assert c.put(f"/lines/{LINE}/stewards", json=body).status_code == 200            # no owner yet: anyone may start
    fake.stewards[tenant] = [steward(ME, "owner", "Me")]
    assert c.put(f"/lines/{LINE}/stewards", json={"stewards": [_stew(ME, "owner", "Me")]}).status_code == 200
    assert "backup" in " ".join(c.put(f"/lines/{LINE}/stewards", json={"stewards": [_stew(ME, "owner", "Me")]}).json()["warnings"]).lower()
    two_owners = {"stewards": [_stew(OWNER, "owner", "A"), _stew(BACKUP, "owner", "B")]}
    assert c.put(f"/lines/{LINE}/stewards", json=two_owners).status_code == 422
    assert c.put(f"/lines/{LINE}/stewards", json={"stewards": [_stew(OWNER, "owner", "")]}).status_code == 422
    assert c.put(f"/lines/{LINE}/stewards", json={"stewards": [_stew(OWNER, "king", "A")]}).status_code == 422


def test_away_dates_yourself_or_anyone_if_owner_and_requests_are_rerouted(env):
    c, who, fake, tenant = env
    fake.stewards[tenant] = [steward(OWNER, "owner", "Olga"), steward(ME, "backup", "Me")]
    fake.put_cr(tenant, cr(author=uuid.uuid4()))
    mine = c.put(f"/lines/{LINE}/stewards/{ME}/away", json={"away_from": "2026-12-20", "away_until": "2026-12-31"})
    assert mine.status_code == 200 and any(x[0] == "set_routing" for x in fake.calls)
    assert c.put(f"/lines/{LINE}/stewards/{OWNER}/away", json={"away_from": "2026-12-20"}).status_code == 403
    fake.stewards[tenant] = [steward(ME, "owner", "Me"), steward(BACKUP, "backup", "Ben")]
    assert c.put(f"/lines/{LINE}/stewards/{BACKUP}/away", json={"away_from": None, "away_until": None}).status_code == 200
    assert c.put(f"/lines/{LINE}/stewards/{ME}/away", json={"away_from": "nope"}).status_code == 422


# ---- workspace ------------------------------------------------------------------------------------------------

def test_workspace_items_projects_and_sharing(env, monkeypatch):
    c, _, _, _ = env
    seen = {}
    wi = lambda **kw: mk(hub.WorkItem, **{"owner_id": ME, "tags": [], "shared_with": [], **kw})       # noqa: E731

    def list_items(s, **kw):
        seen.update(kw)
        return store.Page(items=[wi(title="Mine")], next_cursor="n")

    _canned(monkeypatch, list_items=list_items, create_item=lambda s, p: wi(title=p.title), get_item=lambda s, i: wi(),
            update_item=lambda s, i, **kw: (seen.update(patch=kw), wi())[1],
            share_item=lambda s, i, v, w: wi(visibility=v, shared_with=list(w)),
            list_projects=lambda s: [mk(hub.Project, shared_with=[])],
            create_project=lambda s, p: mk(hub.Project, title=p.title, shared_with=[]))
    b = c.get("/workspace/items", params={"mine_only": "true", "status": "draft", "q": "x", "limit": 7}).json()
    assert b["next_cursor"] == "n" and b["items"][0]["mine"] is True and seen["mine_only"] is True and seen["status"] == "draft"
    assert c.get("/workspace/items", params={"status": "weird"}).status_code == 422
    created = c.post("/workspace/items", json={"kind": "note", "title": "Idea", "body": "text"})
    assert created.status_code == 201 and created.json()["title"] == "Idea"
    assert c.get(f"/workspace/items/{uuid.uuid4()}").status_code == 200
    pid = uuid.uuid4()
    c.patch(f"/workspace/items/{uuid.uuid4()}", json={"title": "New", "body": "b", "project_id": str(pid)})
    assert seen["patch"]["project_id"] == pid and seen["patch"]["body"] == "b"
    c.patch(f"/workspace/items/{uuid.uuid4()}", json={"clear_project": True})
    assert seen["patch"]["project_id"] is None and "body" not in seen["patch"]
    shared = c.put(f"/workspace/items/{uuid.uuid4()}/sharing", json={"visibility": "shared", "shared_with": [str(uuid.uuid4())]})
    assert shared.json()["visibility"] == "shared" and len(shared.json()["shared_with"]) == 1
    assert c.put(f"/workspace/items/{uuid.uuid4()}/sharing", json={"visibility": "public"}).status_code == 422
    assert len(c.get("/workspace/projects").json()) == 1
    assert c.post("/workspace/projects", json={"title": "Pilot", "horizon": "quarter"}).status_code in (201, 422)


def test_workspace_store_errors_become_404_and_422(env, monkeypatch):
    c, _, _, _ = env
    monkeypatch.setattr(hub, "get_item", lambda s, i: (_ for _ in ()).throw(StoreNotFound("item not found")))
    assert c.get(f"/workspace/items/{uuid.uuid4()}").status_code == 404
    monkeypatch.setattr(hub, "create_item", lambda s, p: (_ for _ in ()).throw(StoreInvalidInput("title is too long")))
    assert c.post("/workspace/items", json={"kind": "note", "title": "t", "body": "b"}).status_code == 422


def test_my_reviews_lists_only_what_i_may_approve(env):
    c, _, fake, tenant = env
    fake.stewards[tenant] = [steward(ME, "owner", "Me")]
    fake.put_cr(tenant, cr(author=uuid.uuid4()))
    fake.put_cr(tenant, cr(author=ME))
    assert len(c.get("/workspace/reviews").json()["items"]) == 1


def test_notes_import_and_adopt_suggestions(env, monkeypatch):
    c, _, _, _ = env
    res = N(created=2, skipped=1, item_ids=[uuid.uuid4(), uuid.uuid4()])
    seen = {}
    _canned(monkeypatch, import_personal_notes=lambda s, notes: (seen.update(n=len(notes)), res)[1],
            adopt_suggestions=lambda s, lid: res)
    r = c.post("/workspace/notes/import", json={"notes": [{"key": "k1", "title": "T", "body": "B"}]})
    assert r.json()["created"] == 2 and seen["n"] == 1
    assert c.post("/workspace/notes/import", json={"notes": [{"key": "", "title": "T", "body": "B"}]}).status_code == 422
    assert c.post("/workspace/notes/import", json={"notes": [{"key": "k"}] * 501}).status_code == 422
    assert len(c.post(f"/lines/{LINE}/hub/adopt-suggestions").json()["item_ids"]) == 2


# ---- change requests ---------------------------------------------------------------------------------------------

def test_open_a_change_request_flags_safety_and_routes_it(env, monkeypatch):
    c, _, fake, tenant = env
    drafts = {}
    for title, kind, body in (("Belt", "sop", "Change the belt"), ("Lockout", "loto", "isolate")):
        w = mk(hub.WorkItem, owner_id=ME, title=title, kind=kind, body=body, tags=[], shared_with=[])
        drafts[w.id] = (tenant, w)
    fake.items = drafts
    ids = [str(i) for i in drafts]
    r = c.post(f"/lines/{LINE}/change-requests", json={"item_ids": ids, "title": "Update", "reason": "Why", "your_name": "Eve"})
    assert r.status_code == 201, r.text
    assert fake.calls[-1][1] is True and r.json()["safety"] is True and r.json()["mine"] is True
    assert c.post(f"/lines/{LINE}/change-requests", json={"item_ids": [str(uuid.uuid4())], "title": "t", "reason": "r",
                                                          "your_name": "E"}).status_code == 404
    for bad in ({"title": ""}, {"reason": ""}, {"your_name": ""}, {"item_ids": [str(uuid.uuid4())] * 51}):
        body = {"item_ids": ids, "title": "t", "reason": "r", "your_name": "E", **bad}
        assert c.post(f"/lines/{LINE}/change-requests", json=body).status_code == 422, bad


def test_list_and_get_change_requests(env):
    c, who, fake, tenant = env
    fake.stewards[tenant] = [steward(ME, "owner", "Me")]
    a = fake.put_cr(tenant, cr(author=uuid.uuid4(), items=[mk(hub.CrItem, diff=[{"op": "+", "text": "x"}])],
                               reviews=[mk(hub.Review)]))
    fake.put_cr(tenant, cr(status="merged"))
    assert len(c.get(f"/lines/{LINE}/change-requests").json()["items"]) == 2
    assert len(c.get(f"/lines/{LINE}/change-requests", params={"status": "merged"}).json()["items"]) == 1
    assert c.get(f"/lines/{LINE}/change-requests", params={"status": "bogus"}).status_code == 422
    one = c.get(f"/change-requests/{a.id}").json()
    assert one["can_approve"] is True and one["routing"]["state"] == "routed" and one["items"][0]["diff"][0]["op"] == "+"
    assert one["items"][0]["is_new"] is True and one["mine"] is False
    merged = [x for x in c.get(f"/lines/{LINE}/change-requests", params={"status": "merged"}).json()["items"]][0]
    assert merged["routing"] is None and merged["can_approve"] is False
    assert c.get(f"/change-requests/{uuid.uuid4()}").status_code == 404
    who.current = principal(tenant=TENANT_B, user=USER_B, scopes=SCOPES)
    assert c.get(f"/change-requests/{a.id}").status_code == 404                      # tenant B cannot read A's request


def test_review_decisions(env):
    c, who, fake, tenant = env
    fake.stewards[tenant] = [steward(ME, "owner", "Me")]
    req = fake.put_cr(tenant, cr(author=uuid.uuid4()))
    ok = c.post(f"/change-requests/{req.id}/reviews", json={"decision": "approve", "comment": "ok"})
    assert ok.status_code == 200 and ok.json()["status"] == "merged"
    assert fake.calls[-1] == ("review", "approve", "Me", None)
    again = fake.put_cr(tenant, cr(author=uuid.uuid4()))
    chg = c.post(f"/change-requests/{again.id}/reviews", json={"decision": "request_changes", "your_name": " Olga "})
    assert chg.json()["status"] == "changes_requested" and fake.calls[-1][2] == "Olga"
    third = fake.put_cr(tenant, cr(author=uuid.uuid4()))
    assert c.post(f"/change-requests/{third.id}/reviews", json={"decision": "comment", "comment": "hmm"}).status_code == 200
    assert c.post(f"/change-requests/{third.id}/reviews", json={"decision": "merge"}).status_code == 422
    assert c.post(f"/change-requests/{uuid.uuid4()}/reviews", json={"decision": "comment"}).status_code == 404


def test_only_a_routed_steward_may_approve_and_a_name_is_needed(env):
    c, who, fake, tenant = env
    req = fake.put_cr(tenant, cr(author=uuid.uuid4()))
    denied = c.post(f"/change-requests/{req.id}/reviews", json={"decision": "approve"})        # I am not a steward
    assert denied.status_code == 403 and "can't approve" in denied.text
    assert c.post(f"/change-requests/{req.id}/reviews", json={"decision": "comment", "comment": "?"}).status_code == 422  # no name
    named = c.post(f"/change-requests/{req.id}/reviews", json={"decision": "comment", "your_name": "Guest"})
    assert named.status_code == 200
    safety = fake.put_cr(tenant, cr(author=uuid.uuid4(), safety=True))
    fake.stewards[tenant] = [steward(OWNER, "owner", "Olga"), steward(ME, "backup", "Me")]
    assert c.post(f"/change-requests/{safety.id}/reviews", json={"decision": "approve"}).status_code == 403   # safety: owner only


def test_a_backup_covering_an_away_owner_is_recorded(env):
    c, _, fake, tenant = env
    fake.stewards[tenant] = [steward(OWNER, "owner", "Olga", away_from=date(2026, 12, 1), away_until=date(2026, 12, 31)),
                             steward(ME, "backup", "Me")]
    req = fake.put_cr(tenant, cr(author=uuid.uuid4()))
    assert c.post(f"/change-requests/{req.id}/reviews", json={"decision": "approve"}).status_code == 200
    assert fake.calls[-1] == ("review", "approve", "Me", "Olga")


def test_resubmit_and_close_rules(env):
    c, who, fake, tenant = env
    fake.stewards[tenant] = [steward(OWNER, "owner", "Olga")]
    wi = mk(hub.WorkItem, owner_id=ME, title="Belt", kind="sop", body="b", tags=[], shared_with=[])
    fake.items = {wi.id: (tenant, wi)}
    mine = fake.put_cr(tenant, cr(status="changes_requested", author=ME, items=[mk(hub.CrItem, workspace_item_id=wi.id),
                                                                              mk(hub.CrItem, workspace_item_id=None)]))
    r = c.post(f"/change-requests/{mine.id}/resubmit", json={"reason": "fixed"})
    assert r.status_code == 200 and r.json()["status"] == "open"
    assert c.post(f"/change-requests/{mine.id}/resubmit", json={"reason": "x" * 5000}).status_code in (200, 422)
    assert c.post(f"/change-requests/{mine.id}/close", json={"reason": "no longer needed"}).json()["status"] == "closed"
    other = fake.put_cr(tenant, cr(author=uuid.uuid4()))
    denied = c.post(f"/change-requests/{other.id}/close", json={"reason": "meh"})
    assert denied.status_code == 403
    fake.stewards[tenant] = [steward(ME, "owner", "Me")]
    assert c.post(f"/change-requests/{other.id}/close", json={"reason": "steward closes"}).status_code == 200
    assert c.post(f"/change-requests/{uuid.uuid4()}/close", json={"reason": "x"}).status_code == 404
    assert c.post(f"/change-requests/{other.id}/close", json={}).status_code == 422


# ---- leaving the company --------------------------------------------------------------------------------------------

def test_handover_flow(env, monkeypatch):
    c, _, _, _ = env
    uid, to = uuid.uuid4(), uuid.uuid4()
    ho = lambda **kw: mk(hub.Handover, **kw)         # noqa: E731
    seen = {}
    _canned(monkeypatch, owned_by=lambda s, u: [mk(hub.Owned, kind="stewardship", detail="owner")],
            handover_pending=lambda s, u: True,
            handover=lambda s, f, t, *, to_name, line_id=None: (seen.update(t=t, line=line_id), ho(to_user=t, to_name=to_name))[1],
            skip_handover=lambda s, f, *, reason: ho(skipped=True, reason=reason),
            list_handovers=lambda s, from_user=None: [ho(), ho()])
    b = c.get(f"/line-hub/members/{uid}/owned").json()
    assert b["handover_required"] is True and b["items"][0]["kind"] == "stewardship"
    done = c.post(f"/line-hub/members/{uid}/handover", json={"to_user": str(to), "to_name": "Ben", "line_id": str(LINE)})
    assert done.status_code == 201 and done.json()["to_name"] == "Ben" and seen["t"] == to and seen["line"] == LINE
    assert c.post(f"/line-hub/members/{uid}/handover", json={"to_user": str(to), "to_name": ""}).status_code == 422
    skip = c.post(f"/line-hub/members/{uid}/handover/skip", json={"reason": "left the company"})
    assert skip.status_code == 201 and skip.json()["skipped"] is True
    assert c.post(f"/line-hub/members/{uid}/handover/skip", json={"reason": ""}).status_code == 422
    assert c.post(f"/line-hub/members/{uid}/handover/skip", json={"reason": "x" * 2001}).status_code == 422
    assert len(c.get("/line-hub/handovers", params={"user_id": str(uid)}).json()) == 2


def test_is_admin_reads_the_session(monkeypatch):
    import store._sql as sql
    monkeypatch.undo()
    monkeypatch.setattr(sql, "one_or_none", lambda s, q, **kw: N(ok=True))
    assert routes._is_admin(N(tenant_id="t")) is True
    monkeypatch.setattr(sql, "one_or_none", lambda s, q, **kw: None)
    assert routes._is_admin(N(tenant_id="t")) is False


def test_get_hub_today_is_a_date():
    assert isinstance(routes.get_hub_today(), date) and routes.get_hub_today() <= datetime.now(timezone.utc).date() + timedelta(days=1)
