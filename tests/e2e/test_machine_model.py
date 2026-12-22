"""E2E (brief 314): a sample STEP model is uploaded for the filler, converted by the worker job and read back as GLB.

An empty Postgres (every migration, RLS), the real app with dev auth, the worker job run in-process with the real
Open CASCADE kernel (skipped without it). A huge file is refused before anything is stored. Only the Racklore API is
called; nothing is written to a plant system.

Run: STORE_TEST_DATABASE_URL=postgresql://... pytest tests/e2e/test_machine_model.py
"""
from __future__ import annotations

import os

import pytest

cad = pytest.importorskip("cad")

from test_line_layout import _post, client, engine  # noqa: E402,F401  (same app, database and tenant fixtures)

from model_step import sample_machine_step  # noqa: E402  (test_line_layout put scripts/sample_plant on the path)

pytestmark = pytest.mark.skipif(
    not os.environ.get("STORE_TEST_DATABASE_URL") or not cad.kernel_available(),
    reason="needs STORE_TEST_DATABASE_URL and the CAD kernel")


@pytest.fixture
def worker(engine, monkeypatch, tmp_path):  # noqa: F811
    from jobqueue import client as jc
    from jobqueue.documents import LocalDocumentStore, configure_documents
    from jobqueue.status import MemoryJobStore, set_store
    from worker import jobs_cad_model

    configure_documents(LocalDocumentStore(tmp_path))
    set_store(MemoryJobStore())
    monkeypatch.setattr(jobs_cad_model, "_store_engine", lambda: engine)
    jc.set_dispatcher(lambda kind, kwargs: jobs_cad_model.convert_machine_model.apply(kwargs=kwargs))
    yield
    jc.set_dispatcher(None)
    configure_documents(None)
    set_store(None)


def test_sample_model_from_upload_to_glb(client, worker):  # noqa: F811
    plant = _post(client, "/plants", name="Sample plant")
    line = _post(client, f"/plants/{plant['id']}/lines", name="Juice line 3")
    filler = _post(client, f"/lines/{line['id']}/machines", name="Filler")["id"]

    r = client.post(f"/machines/{filler}/model", files={"file": ("SAMPLE_filler.step", sample_machine_step())})
    assert r.status_code == 202, r.text
    assert client.get(f"/jobs/{r.json()['job_id']}").json()["state"] == "succeeded"

    model, = client.get("/machine-models").json()["items"]
    assert model["machine_id"] == filler and model["state"] == "ready"
    assert model["size_mm"] == pytest.approx([3000, 2600, 2000], abs=2)
    assert len(model["lods"]) == 3 and sum(x["bytes"] for x in model["lods"]) < 5_000_000
    for lod in model["lods"]:
        glb = client.get(f"/machines/{filler}/model.glb", params={"lod": lod["lod"]})
        assert glb.status_code == 200 and glb.content[:4] == b"glTF" and len(glb.content) == lod["bytes"]

    turned = client.put(f"/machines/{filler}/model/turn", json={"turn_deg": 90})
    assert turned.status_code == 200 and turned.json()["turn_deg"] == 90
    assert client.get("/machine-models").json()["items"][0]["turn_deg"] == 90

    huge = b"ISO-10303-21;\n" + b" " * cad.MAX_MODEL_BYTES
    assert client.post(f"/machines/{filler}/model", files={"file": ("huge.step", huge)}).status_code == 413
    assert client.get("/machine-models").json()["items"][0]["file_name"] == "SAMPLE_filler.step"

    assert client.delete(f"/machines/{filler}/model").status_code == 204
    assert client.get("/machine-models").json()["items"] == []
