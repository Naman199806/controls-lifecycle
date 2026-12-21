"""import_layout job (brief 308), run eagerly on the SAMPLE drawing."""
from __future__ import annotations

import pytest

pytest.importorskip("ezdxf")

from jobqueue.documents import LocalDocumentStore  # noqa: E402
from parser.cad_plan import SAMPLE_MACHINES, write_sample_floor_plan  # noqa: E402

from worker import deps, jobs_layout_import  # noqa: E402


@pytest.fixture
def docs(tmp_path):
    store = LocalDocumentStore(tmp_path / "docs")
    deps.configure(documents=store)
    yield store
    deps.configure()


def run(docs, ref):
    return jobs_layout_import.import_layout.apply(kwargs={
        "document_ref": ref, "filename": ref, "machines": [["m1", "Filler"]], "request_id": "r", "tenant_id": "t"})


def test_the_job_previews_the_drawing_and_reports_a_bad_one(docs, tmp_path):
    write_sample_floor_plan(tmp_path)
    docs.put("a.dxf", "t", (tmp_path / "L3_floor_plan.dxf").read_bytes())
    docs.put("b.dxf", "t", b"not a drawing")
    assert run(docs, "a.dxf").get() == {"ok": True}
    assert run(docs, "b.dxf").get() == {"ok": False, "code": "PARSER_CAD_INVALID"}
    assert len(SAMPLE_MACHINES) == 5
