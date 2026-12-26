"""Brief 307: the layout routes on a real Postgres (all migrations, RLS); validation also without a database."""
from __future__ import annotations

import uuid

import cov_pg
import pytest

from api.routes import layout as routes


def box(x, y, w=1000, d=1000):
    return [[x, y], [x + w, y], [x + w, y + d], [x, y + d]]


def body(*items, **kw):
    return {"width_mm": 10000, "depth_mm": 5000, "items": list(items), **kw}


def item(footprint=None, kind="zone", **kw):
    return {"id": str(uuid.uuid4()), "kind": kind, "footprint": footprint or box(0, 0), **kw}


def test_broken_drawings_are_refused_before_the_database():
    from v3_harness import make_client, principal
    c, who = make_client(routes.router)
    who.current = principal()
    url = f"/lines/{uuid.uuid4()}/layout/draft"
    for bad in (body(units="inch"), body(item(box(0, 0), kind="machine")), body(item([[0, 0], [1, 1]])),
                body(item([[0, 0], [10, 10], [10, 0], [0, 10]])), body(width_mm=0), body(surprise=1),
                body(item(), links=[{"id": str(uuid.uuid4()), "from_item": str(uuid.uuid4()),
                                     "to_item": str(uuid.uuid4())}])):
        assert c.put(url, json=bad).status_code == 422, bad
    assert "units must be mm" in c.put(url, json=body(units="inch")).json()["detail"]


@pytest.fixture(scope="module")
def engine():
    yield from cov_pg.engine_gen("layout")


@pytest.fixture(scope="module")
def tenants(engine):
    return cov_pg.seed_tenants(engine)


@pytest.fixture(scope="module")
def world(engine, tenants):
    from store import machines, tenant_session

    _, line = cov_pg.plant_line(engine, tenants[0], "Layout plant", "Layout line")
    with tenant_session(engine, tenants[0].tid, tenants[0].owner) as s:
        return {"line": line, "machines": [str(machines.create(s, line, n).id) for n in ("Filler", "Capper")]}


@pytest.fixture
def api(engine, tenants, world, monkeypatch):
    c, who = cov_pg.make_real(engine, monkeypatch, routes.router)
    cov_pg.act(who, tenants[0])
    return c, who


def test_draft_publish_list_restore(api, world, tenants):
    c, who = api
    url = f"/lines/{world['line']}/layout"
    assert c.get(url).json() == {"line_id": world["line"], "layout": None}
    a = item(box(0, 0), "machine", machine_id=world["machines"][0], height_mm=2000)
    b = item(box(500, 0), "machine", machine_id=world["machines"][1])

    r = c.put(f"{url}/draft", json=body(a, b))                    # overlapping: saved, not publishable
    assert r.status_code == 200, r.text
    assert [i["code"] for i in r.json()["issues"]] == ["overlap"] and r.json()["issues"][0]["source"]
    r = c.post(f"{url}/versions/1/publish")
    assert r.status_code == 422 and "overlap" in r.json()["detail"]
    assert c.get(url).json()["layout"] is None

    b["footprint"] = box(3000, 0)
    b["locked"] = True
    link = {"id": str(uuid.uuid4()), "from_item": a["id"], "to_item": b["id"], "buffer_units": 12,
            "path": [[1000, 500], [3000, 500]]}
    r = c.put(f"{url}/draft", json=body(a, b, links=[link], note="moved"))
    assert r.json()["issues"] == [] and r.json()["layout"]["version"] == 2
    assert c.post(f"{url}/versions/2/publish").status_code == 200
    got = c.get(url).json()["layout"]
    assert got["version"] == 2 and got["current"] and got["units"] == "mm"
    assert {i["machine_name"] for i in got["items"]} == {"Filler", "Capper"}
    assert {i["id"]: i["locked"] for i in got["items"]} == {a["id"]: False, b["id"]: True}
    assert got["links"][0]["buffer_units"] == 12
    assert c.post(f"{url}/versions/2/publish").status_code == 409

    page = c.get(f"{url}/versions", params={"limit": 1}).json()
    assert page["items"][0]["version"] == 2 and page["next_cursor"]
    older = c.get(f"{url}/versions", params={"cursor": page["next_cursor"]}).json()
    assert [v["version"] for v in older["items"]] == [1] and older["items"][0]["created_by"] == tenants[0].owner
    assert c.get(f"{url}/versions", params={"cursor": "junk"}).status_code == 400

    r = c.post(f"{url}/versions/1/restore")
    assert r.json()["layout"]["version"] == 3 and r.json()["layout"]["restored_from"] == 1
    assert c.get(f"{url}/versions/3").json()["layout"]["status"] == "draft"
    assert c.get(url).json()["layout"]["version"] == 2
    assert c.get(f"{url}/versions/99").status_code == 404

    cov_pg.act(who, tenants[0], scopes=cov_pg.READ)
    assert c.get(url).status_code == 200
    assert c.put(f"{url}/draft", json=body()).status_code == 403
    assert c.post(f"{url}/versions/3/publish").status_code == 403

    cov_pg.act(who, tenants[1])
    assert c.get(url).status_code == 404
    assert c.put(f"{url}/draft", json=body()).status_code == 404
    assert c.post(f"{url}/versions/3/publish").status_code == 404


def test_a_draft_is_updated_in_place_and_a_published_version_never(api, world, tenants):
    """Brief 317: autosave writes over the person's own newest draft instead of adding a version each time."""
    c, who = api
    url = f"/lines/{world['line']}/layout"
    first = c.put(f"{url}/draft", json=body(item(), note="one")).json()["layout"]["version"]
    a, b = item(box(0, 0)), item(box(3000, 0))
    link = {"id": str(uuid.uuid4()), "from_item": a["id"], "to_item": b["id"]}
    r = c.put(f"{url}/versions/{first}", json=body(a, b, links=[link], note="two"))
    assert r.status_code == 200, r.text
    got = c.get(f"{url}/versions/{first}").json()["layout"]
    assert got["version"] == first and got["note"] == "two" and len(got["items"]) == 2 and len(got["links"]) == 1
    assert c.get(f"{url}/versions", params={"limit": 1}).json()["items"][0]["version"] == first
    # a broken drawing is refused and the stored draft stays
    assert c.put(f"{url}/versions/{first}", json=body(item([[0, 0], [1, 1], [2, 2]]))).status_code == 422
    assert c.get(f"{url}/versions/{first}").json()["layout"]["note"] == "two"

    cov_pg.act(who, tenants[0], role="viewer")                    # not the person who saved it
    assert c.put(f"{url}/versions/{first}", json=body()).status_code == 409
    cov_pg.act(who, tenants[0], scopes=cov_pg.READ)
    assert c.put(f"{url}/versions/{first}", json=body()).status_code == 403
    cov_pg.act(who, tenants[1])
    assert c.put(f"{url}/versions/{first}", json=body()).status_code == 404

    cov_pg.act(who, tenants[0])
    newer = c.put(f"{url}/draft", json=body(note="newer")).json()["layout"]["version"]
    assert c.put(f"{url}/versions/{first}", json=body()).status_code == 409      # no longer the newest
    assert c.post(f"{url}/versions/{newer}/publish").status_code == 200
    r = c.put(f"{url}/versions/{newer}", json=body(item(), note="changed"))
    assert r.status_code == 409 and c.get(url).json()["layout"]["note"] == "newer"
    assert c.put(f"{url}/versions/999", json=body()).status_code == 404


def test_the_drawing_behind_the_layout_is_made_by_the_server_and_read_back(api, world, tenants, tmp_path, monkeypatch):
    pytest.importorskip("ezdxf")
    from jobqueue import configure_documents
    from jobqueue.documents import LocalDocumentStore
    from parser.cad_plan import write_sample_floor_plan

    c, who = api
    url = f"/lines/{world['line']}/layout"
    write_sample_floor_plan(tmp_path)
    data = (tmp_path / "L3_floor_plan.dxf").read_bytes()
    configure_documents(LocalDocumentStore(tmp_path / "docs"))
    try:
        r = c.post(f"{url}/background", files={"file": ("L3_floor_plan.dxf", data)})
        assert r.status_code == 200, r.text
        doc = r.json()["document_id"]
        assert c.post(f"{url}/background", files={"file": ("L3_floor_plan.dxf", data)}).json()["document_id"] == doc
        assert c.get(f"{url}/background/{doc}").status_code == 404                # no version uses it yet
        assert c.put(f"{url}/draft", json=body(background={"document_id": doc})).status_code == 200
        svg = c.get(f"{url}/background/{doc}").json()["svg"]
        assert svg.startswith("<svg ") and 'class="wall"' in svg and "SAMPLE DATA" in svg
        cov_pg.act(who, tenants[0], scopes=cov_pg.READ)
        assert c.get(f"{url}/background/{doc}").status_code == 200
        assert c.post(f"{url}/background", files={"file": ("a.dxf", data)}).status_code == 403
        cov_pg.act(who, tenants[1])
        assert c.get(f"{url}/background/{doc}").status_code == 404
        assert c.post(f"{url}/background", files={"file": ("a.dxf", data)}).status_code == 404
    finally:
        configure_documents(None)


def test_two_tabs_or_two_people_cannot_overwrite_each_other_unseen(api, world, tenants):
    """Brief 324: each save says which draft it saw; a newer one is a 409 with its own code."""
    c, who = api
    url = f"/lines/{world['line']}/layout"
    top = c.get(f"{url}/versions", params={"limit": 1}).json()["items"]
    seen = {"base_version": top[0]["version"], "base_revision": top[0]["revision"]} if top else {
        "base_version": 0, "base_revision": 0}
    mine = c.put(f"{url}/draft", json=body(item()), params=seen).json()["layout"]
    assert mine["revision"] == 1

    r = c.put(f"{url}/draft", json=body(item()), params=seen)
    assert r.status_code == 409 and r.json()["error"]["code"] == "STORE_DRAFT_CHANGED"
    at = f"{url}/versions/{mine['version']}"
    assert c.put(at, json=body(note="tab one"), params={"base_revision": 1}).json()["layout"]["revision"] == 2
    r = c.put(at, json=body(note="tab two"), params={"base_revision": 1})
    assert r.status_code == 409 and r.json()["error"]["code"] == "STORE_DRAFT_CHANGED"
    assert c.get(at).json()["layout"]["note"] == "tab one"
    assert c.put(at, json=body(), params={"base_revision": 0}).status_code == 422
    assert c.put(f"{url}/draft", json=body(), params={"base_version": 1}).status_code == 422   # both or neither


def test_areas_are_approved_and_read_back(api, world):
    """Brief 340."""
    c, _ = api
    url = f"/lines/{world['line']}/areas"
    assert c.get(url).json() == {"line_id": world["line"], "areas": [], "approved_by_name": None, "approved_at": None}
    areas = [{"id": "a1", "name": " Filling ", "machine_ids": world["machines"]}]
    r = c.put(url, json={"areas": areas})
    assert r.status_code == 200, r.text
    assert r.json()["areas"][0]["name"] == "Filling" and r.json()["approved_at"]
    assert c.get(url).json() == r.json()
    assert c.put(url, json={"areas": [{**areas[0], "name": "  "}]}).status_code == 422
    assert c.put(url, json={"areas": [{**areas[0], "machine_ids": [str(uuid.uuid4())]}]}).status_code == 422
    assert c.put(url, json={"areas": []}).json()["areas"] == []
    assert c.get(f"/lines/{uuid.uuid4()}/areas").status_code == 404


def test_a_version_is_named_and_a_draft_is_sent_to_someone_who_may_publish(api, world, tenants):
    """Brief 353."""
    c, who = api
    url = f"/lines/{world['line']}/layout"
    machine = item(box(0, 0), "machine", machine_id=world["machines"][0])
    version = c.put(f"{url}/draft", json=body(machine)).json()["layout"]["version"]

    named = c.patch(f"{url}/versions/{version}", json={"name": " Filler moved ", "version_note": "Sample note"})
    assert named.status_code == 200, named.text
    assert (named.json()["name"], named.json()["version_note"]) == ("Filler moved", "Sample note")
    assert c.patch(f"{url}/versions/{version}", json={"name": "x" * 61}).status_code == 422
    assert c.patch(f"{url}/versions/999", json={"name": "a"}).status_code == 404

    sent = c.post(f"{url}/versions/{version}/review-request", json={"note": "Please look"})
    assert sent.status_code == 200, sent.text
    assert (sent.json()["status"], sent.json()["version"], sent.json()["note"]) == ("open", version, "Please look")
    again = c.post(f"{url}/versions/{version}/review-request", json={"note": "Again"}).json()
    assert c.get(f"{url}/review").json()["review"]["id"] == again["id"]            # one waiting per line

    back = c.post(f"{url}/review/{again['id']}/send-back", json={"reply": "Move the capper first"})
    assert back.status_code == 200 and back.json()["status"] == "sent_back"
    assert c.get(f"{url}/review").json()["review"]["reply"] == "Move the capper first"
    assert c.post(f"{url}/review/{again['id']}/send-back", json={"reply": "twice"}).status_code == 404

    c.post(f"{url}/versions/{version}/review-request", json={})
    published = c.post(f"{url}/versions/{version}/publish")
    assert published.status_code == 200 and c.get(f"{url}/review").json() == {"review": None}
    assert c.get(f"{url}/versions", params={"limit": 1}).json()["items"][0]["name"] == "Filler moved"
    assert c.post(f"{url}/versions/{version}/review-request", json={}).status_code == 409

    bad = c.put(f"{url}/draft", json=body(machine, item(box(500, 0), "machine", machine_id=world["machines"][1]))).json()["layout"]
    assert c.post(f"{url}/versions/{bad['version']}/review-request", json={}).status_code == 422

    cov_pg.act(who, tenants[0], scopes=cov_pg.READ)
    assert c.patch(f"{url}/versions/{version}", json={"name": "a"}).status_code == 403
    cov_pg.act(who, tenants[1])
    assert c.get(f"{url}/review").status_code == 404
    assert c.post(f"{url}/versions/{version}/review-request", json={}).status_code == 404
