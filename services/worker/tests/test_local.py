"""worker.local.run_inline: run a job synchronously in the caller's thread, no broker."""
from __future__ import annotations

import pytest

from worker.app import app
from worker.local import TASKS, run_inline

PARSER_FIXTURES = __import__("pathlib").Path(__file__).resolve().parents[3] / "packages" / "parser" / "tests" / "fixtures"


@pytest.fixture
def not_eager():
    old = app.conf.task_always_eager
    app.conf.task_always_eager = False
    yield
    app.conf.task_always_eager = old


def test_every_job_kind_has_a_task():
    from jobqueue import KINDS
    assert set(KINDS) <= set(TASKS)


def test_run_inline_executes_without_eager_mode(not_eager, wiring, put_doc):
    from jobqueue import submit, set_dispatcher

    ref = put_doc("p.L5X", (PARSER_FIXTURES / "sample_controller.L5X").read_bytes())
    set_dispatcher(run_inline)
    job_id = submit("ingest_file", {"document_ref": ref, "filename": "p.L5X"},
                    request_id="rid-local", tenant_id="t1")
    s = wiring.get(job_id)
    assert s.state == "succeeded" and s.result["devices"]


def test_run_inline_never_raises_on_job_failure(not_eager, wiring, put_doc):
    from jobqueue import submit, set_dispatcher

    ref = put_doc("bad.L5X", b"<nope")
    set_dispatcher(run_inline)
    job_id = submit("ingest_file", {"document_ref": ref, "filename": "bad.L5X"},
                    request_id="rid-local", tenant_id="t1")
    s = wiring.get(job_id)
    assert s.state == "failed" and s.error.code == "PARSER_L5X_INVALID"


def test_run_inline_rejects_unknown_kind():
    with pytest.raises(KeyError):
        run_inline("format_the_plc", {})
