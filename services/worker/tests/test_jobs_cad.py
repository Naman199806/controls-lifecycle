"""build_cad_part (brief 83): stored parameters -> STEP / STL / GLB / PDF in object storage, refs on the part.
In-memory repo stand-in (services/api/tests/cad_fake.py); the real store is covered in test_jobs_cad_db.py."""
from __future__ import annotations

import sys
from contextlib import contextmanager
from pathlib import Path

import pytest

pytest.importorskip("cad")
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "api" / "tests"))

import cad  # noqa: E402
from cad_fake import FakeCadParts  # noqa: E402
from jobqueue.documents import LocalDocumentStore  # noqa: E402
from jobqueue.errors import PermanentJobError  # noqa: E402

from worker import jobs_cad  # noqa: E402

TENANT = "t1"
USER = "00000000-0000-0000-0000-00000000aaaa"
needs_kernel = pytest.mark.skipif(not cad.geometry_available(), reason="cad build extra not installed")


class S:
    tenant_id = TENANT
    user_id = USER


@contextmanager
def session(engine, tenant_id, user_id):
    yield S()


def make_part(repo, template="sensor_bracket", **params):
    e = cad.evaluate(template, params)
    return repo.create(S(), repo.PartIn(
        title="Infeed prox bracket", template=template, template_version=e.template.version, parameters=e.params,
        quantity=e.params["quantity"], process=e.params["process"], material=e.params["material"],
        checks=[c.to_dict() for c in e.checks], checks_version=cad.CHECKS_VERSION, checks_passed=e.passed))


@needs_kernel
def test_builds_and_stores_every_file_under_the_parameter_hash(docroot):
    repo, docs = FakeCadParts(), LocalDocumentStore(docroot)
    part = make_part(repo)
    out = jobs_cad.build_part(None, TENANT, USER, part.id, session=session, repo=repo, documents=docs)
    assert out["applied"] and out["files"] == ["glb", "pdf", "step", "stl"] and out["volume_mm3"] > 0
    got = repo.get(S(), part.id)
    assert got.build_state == "ready" and got.files_current
    step = got.files["step"]
    assert step["ref"] == f"cad/{part.id}/{part.params_hash[:16]}/infeed-prox-bracket.step"
    data = docs.get(step["ref"], TENANT)
    assert data.startswith(b"ISO-10303-21") and len(data) == step["bytes"]
    assert docs.get(got.files["glb"]["ref"], TENANT)[:4] == b"glTF"


@needs_kernel
def test_a_build_from_stale_parameters_is_not_kept(docroot, monkeypatch):
    repo, docs = FakeCadParts(), LocalDocumentStore(docroot)
    part = make_part(repo)
    real_build = cad.build_outputs

    def change_meanwhile(*a, **k):
        out = real_build(*a, **k)
        e = cad.evaluate("sensor_bracket", {"standoff": 60})
        repo.update_parameters(S(), part.id, title=part.title, template_version="1", parameters=e.params,
                               quantity=1, process=e.params["process"], material=e.params["material"],
                               checks=[], checks_version=cad.CHECKS_VERSION, checks_passed=True)
        return out

    monkeypatch.setattr(cad, "build_outputs", change_meanwhile)
    out = jobs_cad.build_part(None, TENANT, USER, part.id, session=session, repo=repo, documents=docs)
    assert out["applied"] is False and "changed" in out["reason"]
    assert repo.get(S(), part.id).build_state == "none"


def test_kernel_failure_is_permanent_and_recorded(docroot, monkeypatch):
    repo = FakeCadParts()
    part = make_part(repo)

    def boom(*a, **k):
        raise cad.CadBuildUnavailable("build123d is not installed")

    monkeypatch.setattr(cad, "build_outputs", boom)
    with pytest.raises(PermanentJobError) as e:
        jobs_cad.build_part(None, TENANT, USER, part.id, session=session, repo=repo,
                            documents=LocalDocumentStore(docroot))
    assert e.value.code == "CAD_BUILD_UNAVAILABLE"
    got = repo.get(S(), part.id)
    assert (got.build_state, got.build_error_code) == ("failed", "CAD_BUILD_UNAVAILABLE")


def test_template_version_change_asks_to_resave(docroot):
    repo = FakeCadParts()
    part = make_part(repo)
    repo._put(S(), part.__class__(**{**part.__dict__, "template_version": "0"}))
    with pytest.raises(PermanentJobError) as e:
        jobs_cad.build_part(None, TENANT, USER, part.id, session=session, repo=repo,
                            documents=LocalDocumentStore(docroot))
    assert e.value.code == "CAD_TEMPLATE_CHANGED"


def test_approved_parts_are_not_rebuilt(docroot):
    repo = FakeCadParts()
    part = make_part(repo)
    repo._put(S(), part.__class__(**{**part.__dict__, "status": "approved"}))
    out = jobs_cad.build_part(None, TENANT, USER, part.id, session=session, repo=repo,
                              documents=LocalDocumentStore(docroot))
    assert out["applied"] is False


@needs_kernel
def test_celery_task_runs_the_job_and_reports_status(docroot, monkeypatch, wiring):
    from jobqueue import JobStatus
    from datetime import datetime, timezone

    repo = FakeCadParts()
    part = make_part(repo, "v_block")
    monkeypatch.setattr(jobs_cad, "_store_engine", lambda: None)
    real = jobs_cad.build_part
    monkeypatch.setattr(jobs_cad, "build_part", lambda eng, t, u, pid: real(eng, t, u, pid, session=session, repo=repo))
    now = datetime.now(timezone.utc)
    wiring.put(JobStatus(job_id="j1", state="queued", request_id="r1", created_at=now, updated_at=now,
                         kind="build_cad_part", tenant_id=TENANT))
    jobs_cad.build_cad_part.apply(kwargs={"part_id": str(part.id), "user_id": USER, "request_id": "r1",
                                          "tenant_id": TENANT, "job_id": "j1"})
    st = wiring.get("j1")
    assert st.state == "succeeded" and st.result["applied"] is True
    assert repo.get(S(), part.id).build_state == "ready"
