"""convert_machine_model (brief 314) on in-memory stores; the kernel itself is tested in packages/cad."""
from __future__ import annotations

from contextlib import contextmanager
from types import SimpleNamespace
from uuid import uuid4

import pytest

cad = pytest.importorskip("cad")

from jobqueue.documents import LocalDocumentStore  # noqa: E402
from jobqueue.errors import PermanentJobError  # noqa: E402

from worker import jobs_cad_model as job  # noqa: E402

TENANT, USER = str(uuid4()), str(uuid4())


class Repo:
    def __init__(self):
        self.model = SimpleNamespace(file_name="SAMPLE.step", source_ref="models/m/a.step", source_sha256="a" * 64)
        self.ready, self.failed, self.applies = None, None, True

    def get(self, s, machine_id):
        return self.model

    def record_ready(self, s, machine_id, sha, *, lods, size_mm):
        self.ready = (sha, lods, size_mm)
        return self.applies

    def record_failed(self, s, machine_id, sha, *, code, message):
        self.failed = (sha, code, message)


@contextmanager
def session(*_):
    yield object()


@pytest.fixture
def env(tmp_path):
    docs = LocalDocumentStore(tmp_path)
    docs.put("models/m/a.step", TENANT, b"ISO-10303-21;")
    repo = Repo()

    def run(sha="a" * 64):
        return job.convert_model(None, TENANT, USER, uuid4(), sha, session=session, repo=repo, documents=docs)

    return run, repo, docs


def test_levels_are_stored_and_recorded(env, monkeypatch):
    run, repo, docs = env
    made = cad.ConvertedModel(lods=(cad.Lod(b"fine", 30), cad.Lod(b"coarse", 3)), size_mm=(1.0, 2.0, 3.0))
    monkeypatch.setattr(cad, "convert_model", lambda name, data: made)
    out = run()
    assert out["applied"] and [x["triangles"] for x in out["lods"]] == [30, 3]
    sha, lods, size = repo.ready
    assert size == [1.0, 2.0, 3.0] and [docs.get(x["ref"], TENANT) for x in lods] == [b"fine", b"coarse"]
    repo.applies = False
    assert run()["applied"] is False                    # replaced while converting


def test_an_older_upload_is_not_converted(env, monkeypatch):
    run, repo, _ = env
    monkeypatch.setattr(cad, "convert_model", lambda *a: pytest.fail("stale"))
    assert run("b" * 64)["applied"] is False and repo.ready is None


def test_a_refused_model_fails_for_good_and_says_why(env, monkeypatch):
    run, repo, _ = env

    def refuse(name, data):
        raise cad.CadModelTooComplex("Too complex.")

    monkeypatch.setattr(cad, "convert_model", refuse)
    with pytest.raises(PermanentJobError) as e:
        run()
    assert e.value.code == "CAD_MODEL_TOO_COMPLEX" and repo.failed[1:] == ("CAD_MODEL_TOO_COMPLEX", "Too complex.")


def test_the_task_is_registered():
    from jobqueue.client import KINDS
    from worker.local import TASKS

    assert job.KIND in KINDS and TASKS[job.KIND].name == f"worker.{job.KIND}"
