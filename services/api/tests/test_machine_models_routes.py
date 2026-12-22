"""Machine 3D model routes (brief 314) on in-memory stores. The repository runs on Postgres in
packages/store/tests/test_machine_models_db.py, the conversion in packages/cad and services/worker."""
from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest

cad = pytest.importorskip("cad")

from jobqueue import client as jc  # noqa: E402
from jobqueue.documents import LocalDocumentStore, configure_documents  # noqa: E402
from jobqueue.status import MemoryJobStore, set_store  # noqa: E402
from store.errors import StoreNotFound  # noqa: E402

from api.routes import machine_models as routes  # noqa: E402

from v3_harness import TENANT_A, TENANT_B, install_fake_store, make_client, principal  # noqa: E402

STEP = b"ISO-10303-21;\nHEADER;\nENDSEC;\n"


class FakeRepo:
    def __init__(self):
        self.rows = {}

    def set_upload(self, s, machine_id, *, file_name, source_ref, sha256, size):
        old = self.rows.get((s.tenant_id, machine_id))
        self.rows[s.tenant_id, machine_id] = SimpleNamespace(
            machine_id=machine_id, file_name=file_name, source_ref=source_ref, state="queued", error_code=None,
            error=None, job_id=None, lods=old.lods if old else [], size_mm=None, uploaded_at=None, built_at=None,
            turn_deg=old.turn_deg if old else 0, tip_x_deg=old.tip_x_deg if old else 0,
            tip_z_deg=old.tip_z_deg if old else 0)

    def set_job(self, s, machine_id, job_id):
        self.rows[s.tenant_id, machine_id].job_id = job_id

    def set_turn(self, s, machine_id, turn_deg):
        self.get(s, machine_id).turn_deg = turn_deg

    def set_tip(self, s, machine_id, tip_x_deg, tip_z_deg):
        row = self.get(s, machine_id)
        row.tip_x_deg, row.tip_z_deg = tip_x_deg, tip_z_deg

    def get(self, s, machine_id):
        try:
            return self.rows[s.tenant_id, machine_id]
        except KeyError:
            raise StoreNotFound("This machine has no 3D model") from None

    def list_all(self, s):
        return [m for (tenant, _), m in self.rows.items() if tenant == s.tenant_id]

    def delete(self, s, machine_id):
        self.get(s, machine_id)
        del self.rows[s.tenant_id, machine_id]


@pytest.fixture
def env(monkeypatch, tmp_path):
    install_fake_store(monkeypatch)
    repo = FakeRepo()
    monkeypatch.setattr(routes, "_repo", lambda: repo)
    docs = LocalDocumentStore(tmp_path)
    configure_documents(docs)
    set_store(MemoryJobStore())
    sent = []
    jc.set_dispatcher(lambda kind, kwargs: sent.append((kind, kwargs)))
    client, who = make_client(routes.router)
    who.current = principal(scopes=frozenset({"plant:read", "plant:write"}))
    yield client, repo, docs, sent, who
    jc.set_dispatcher(None)
    configure_documents(None)
    set_store(None)


def send(client, machine_id, name="SAMPLE.step", data=STEP):
    return client.post(f"/machines/{machine_id}/model", files={"file": (name, data)})


def test_upload_stores_the_source_and_queues_the_conversion(env):
    client, repo, docs, sent, _ = env
    mid = uuid.uuid4()
    r = send(client, mid)
    assert r.status_code == 202, r.text
    (kind, kwargs), = sent
    assert kind == "convert_machine_model" and kwargs["machine_id"] == str(mid) and len(kwargs["sha256"]) == 64
    listed = client.get("/machine-models").json()["items"]
    assert [(m["file_name"], m["state"], m["job_id"], m["lods"]) for m in listed] == [
        ("SAMPLE.step", "queued", r.json()["job_id"], [])]
    assert docs.get(repo.rows[TENANT_A, mid].source_ref, str(TENANT_A)) == STEP


def test_a_huge_or_foreign_file_is_refused_and_nothing_is_stored(env, monkeypatch):
    client, repo, _, sent, _ = env
    r = send(client, uuid.uuid4(), "model.stl", b"solid x")
    assert r.status_code == 415 and r.json()["error"]["code"] == "CAD_MODEL_UNSUPPORTED"
    monkeypatch.setattr(cad, "MAX_MODEL_BYTES", 1024)
    assert send(client, uuid.uuid4(), data=STEP + b" " * 200_000).status_code == 413
    assert not repo.rows and not sent


def test_download_a_level_then_delete(env):
    client, repo, docs, _, _ = env
    mid = uuid.uuid4()
    send(client, mid)
    url = f"/machines/{mid}/model.glb"
    assert client.get(url).status_code == 404                       # still converting
    docs.put("models/x/lod0.glb", str(TENANT_A), b"glTF-0")
    repo.rows[TENANT_A, mid].lods = [{"ref": "models/x/lod0.glb", "bytes": 6, "triangles": 12}]
    r = client.get(url)
    assert r.content == b"glTF-0" and r.headers["content-type"] == "model/gltf-binary"
    assert client.get(url, params={"lod": 2}).status_code == 404
    assert client.get(url, params={"lod": 3}).status_code == 422
    assert client.delete(f"/machines/{mid}/model").status_code == 204
    assert client.get(url).status_code == 404


def test_another_company_sees_no_model(env):
    client, _, _, _, who = env
    mid = uuid.uuid4()
    send(client, mid)
    who.current = principal(tenant=TENANT_B)
    assert client.get("/machine-models").json()["items"] == []
    assert client.get(f"/machines/{mid}/model.glb").status_code == 404
    assert client.delete(f"/machines/{mid}/model").status_code == 404


def test_turn_the_model_to_face_the_right_way(env):
    client, _, _, _, who = env
    mid = uuid.uuid4()
    url = f"/machines/{mid}/model/turn"
    assert client.put(url, json={"turn_deg": 90}).status_code == 404        # nothing to turn yet
    send(client, mid)
    r = client.put(url, json={"turn_deg": 90})
    assert r.status_code == 200 and r.json()["turn_deg"] == 90
    send(client, mid)                                                       # a replacement keeps the direction
    assert client.get("/machine-models").json()["items"][0]["turn_deg"] == 90
    assert client.put(url, json={"turn_deg": 45}).status_code == 422
    who.current = principal(tenant=TENANT_B)
    assert client.put(url, json={"turn_deg": 180}).status_code == 404


def test_tip_a_model_that_lies_on_its_side(env):
    client, _, _, _, who = env
    mid = uuid.uuid4()
    url = f"/machines/{mid}/model/tip"
    assert client.put(url, json={"tip_x_deg": 90, "tip_z_deg": 0}).status_code == 404
    send(client, mid)
    r = client.put(url, json={"tip_x_deg": 90, "tip_z_deg": 270})
    assert r.status_code == 200 and (r.json()["tip_x_deg"], r.json()["tip_z_deg"]) == (90, 270)
    send(client, mid)                                                       # a replacement keeps it
    listed = client.get("/machine-models").json()["items"][0]
    assert (listed["tip_x_deg"], listed["tip_z_deg"], listed["turn_deg"]) == (90, 270, 0)
    assert client.put(url, json={"tip_x_deg": 45, "tip_z_deg": 0}).status_code == 422
    who.current = principal(tenant=TENANT_B)
    assert client.put(url, json={"tip_x_deg": 0, "tip_z_deg": 0}).status_code == 404
