"""Draft layout routes (brief 343) on in-memory stores. The store runs on Postgres in
packages/store/tests/test_draft_layout_db.py, the whole flow in tests/e2e/test_zz_draft_layout.py."""
from __future__ import annotations

import io
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from jobqueue.errors import DocumentNotFound
from store import draft_layout as real
from store.errors import StoreNotFound

from api.routes import draft_layout as routes

from v3_harness import install_fake_store, make_client, principal

WHEN = datetime(2026, 12, 20, tzinfo=timezone.utc)
LINE = uuid.uuid4()


class FakeDrafts:
    def __init__(self):
        self.machine_list = [real.Machine(uuid.uuid4(), n, "other", None) for n in ("Capper", "Filler")]
        self.now = real.Status(None, False, None, None, False, False)
        self.made = self.confirmed = self.replaced_with = None

    def _line(self, line_id):
        if line_id != LINE:
            raise StoreNotFound("Line not found")

    def machines(self, s, line_id):
        self._line(line_id)
        return self.machine_list

    def status(self, s, line_id):
        self._line(line_id)
        return self.now

    def station_order(self, s, line_id):
        return []

    def create(self, s, line_id, drawing, *, order, sizes, fallback_name):
        self.made = (drawing, order, sizes)
        state = real.State(order, sizes, 1, fallback_name, WHEN, None, None, None)
        self.now = real.Status(state, True, None, 1, False, True)
        return 1

    def confirm(self, s, line_id, *, fallback_name):
        self.confirmed = fallback_name

    def replaced(self, s, line_id, version):
        self.replaced_with = version

    def lines_not_to_scale(self, s, plant_id):
        return [LINE]


class FakeDocuments:
    def __init__(self):
        self.blobs = {}

    def put(self, ref, tenant, data):
        self.blobs[ref] = data

    def get(self, ref, tenant):
        if ref not in self.blobs:
            raise DocumentNotFound("gone")
        return self.blobs[ref]


@pytest.fixture
def env(monkeypatch):
    install_fake_store(monkeypatch)
    repo, blobs, refs = FakeDrafts(), FakeDocuments(), {}

    def create(s, kind, name, sha, size, ref):
        doc = SimpleNamespace(id=uuid.uuid4(), storage_ref=ref)
        refs[doc.id] = ref
        return doc

    monkeypatch.setattr(routes, "repo", repo)
    monkeypatch.setattr(routes, "get_documents", lambda: blobs)
    monkeypatch.setattr(routes.documents, "create", create)
    monkeypatch.setattr(routes.layouts, "background_ref", lambda s, line_id, doc: refs[doc])
    client, who = make_client(routes.router)
    who.current = principal(scopes=frozenset({"plant:read", "plant:write"}))
    return client, repo, blobs


def test_status_suggests_an_order_with_sizes_and_can_be_asked_without_them(env):
    client, _, _ = env
    r = client.get(f"/lines/{LINE}/draft-layout").json()
    assert r["basis"] == "names" and [m["name"] for m in r["machines"]] == ["Capper", "Filler"]
    assert r["order"][0]["machine_id"] == r["machines"][1]["machine_id"]        # the filler comes first
    assert all("not measured" in m["source"] for m in r["machines"])
    short = client.get(f"/lines/{LINE}/draft-layout?detail=false").json()
    assert (short["order"], short["machines"], short["published_not_to_scale"]) == ([], [], False)
    assert client.get(f"/lines/{uuid.uuid4()}/draft-layout").status_code == 404


def test_use_the_draft_confirm_and_replace(env):
    client, repo, _ = env
    order = client.get(f"/lines/{LINE}/draft-layout").json()["order"]
    bad = client.post(f"/lines/{LINE}/draft-layout", json={"order": order + order[:1]})
    assert bad.status_code == 422 and repo.made is None
    assert client.post(f"/lines/{LINE}/draft-layout", json={"order": order}).json() == {"version": 1}
    drawing, _, sizes = repo.made
    assert "not to scale" in drawing.note and len(sizes) == 2 and drawing.links
    after = client.get(f"/lines/{LINE}/draft-layout").json()
    assert after["basis"] == "approved" and after["order"] == order and after["newest_not_to_scale"]
    assert client.post(f"/lines/{LINE}/draft-layout/confirm").status_code == 200 and repo.confirmed
    assert client.post(f"/lines/{LINE}/draft-layout/replaced", json={"version": 2}).status_code == 200
    assert repo.replaced_with == 2
    assert client.get(f"/plants/{uuid.uuid4()}/draft-layouts").json() == {"line_ids": [str(LINE)]}


def test_a_picture_is_kept_and_served_only_as_a_picture(env):
    from PIL import Image

    client, _, blobs = env
    out = io.BytesIO()
    Image.new("RGB", (30, 20), "white").save(out, "PNG")
    send = lambda data: client.post(f"/lines/{LINE}/layout-picture", files={"file": ("sketch.png", data, "image/png")})
    saved = send(out.getvalue())
    assert saved.status_code == 201, saved.text
    doc = saved.json()["document_id"]
    svg = client.get(f"/lines/{LINE}/layout-picture/{doc}").json()["svg"]
    assert 'viewBox="0 0 30 20"' in svg and "data:image/png;base64," in svg

    assert send(b"hello").status_code == 422
    assert send(b"\x89PNG\r\n\x1a\n broken").status_code == 422
    assert send(b"0" * (routes.MAX_PICTURE_BYTES + 1)).status_code == 413
    ref = next(iter(blobs.blobs))
    blobs.blobs[ref] = b"<svg><script/></svg>"                                   # anything else is never served
    assert client.get(f"/lines/{LINE}/layout-picture/{doc}").status_code == 404
    blobs.blobs.clear()
    assert client.get(f"/lines/{LINE}/layout-picture/{doc}").status_code == 404
