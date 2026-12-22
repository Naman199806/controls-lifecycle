import json

from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse

from conftest import PARSER_FIXTURES, TENANT
from worker import deps, jobs
from jobqueue.errors import RetryableJobError
from jobqueue.status import get_store
from jobqueue.client import get_status, submit

PNG = (b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x02\x00\x00\x00\x02'
       b'\x08\x02\x00\x00\x00\xfd\xd4\x9as\x00\x00\x00\x12IDATx\x9cc\xe4\xe4\xe4d'
       b'```b\x00\x03\x00\x01n\x00\x1fP\x98V\xb5\x00\x00\x00\x00IEND\xae'
       b'B`\x82')  # a real 2x2 picture: a broken one is refused


def run(kind, params, **kw):
    jid = submit(kind, params, request_id="req-1", tenant_id=TENANT, **kw)
    return jid, get_status(jid, TENANT)


def test_ingest_l5x_happy(put_doc):
    ref = put_doc("c.L5X", (PARSER_FIXTURES / "sample_controller.L5X").read_bytes())
    _, s = run("ingest_file", {"document_ref": ref, "filename": "c.L5X"})
    assert s.state == "succeeded" and s.error is None
    assert s.result["devices"]
    assert s.request_id == "req-1"


def test_ingest_aml_and_csv(put_doc):
    a = put_doc("p.aml", (PARSER_FIXTURES / "s7_1500_line4.aml").read_bytes())
    assert run("ingest_file", {"document_ref": a, "filename": "p.aml"})[1].state == "succeeded"
    g = put_doc("g.csv", (PARSER_FIXTURES / "gx_iqr_utf8.csv").read_bytes())
    assert run("ingest_file", {"document_ref": g, "filename": "g.csv"})[1].state == "succeeded"


def test_ingest_bad_file_is_permanent_with_code(put_doc):
    ref = put_doc("bad.L5X", b"<not-xml")
    _, s = run("ingest_file", {"document_ref": ref, "filename": "bad.L5X"})
    assert s.state == "failed" and s.error.code == "PARSER_L5X_INVALID"


def test_unsupported_type_and_missing_doc(put_doc):
    ref = put_doc("x.bin", b"1")
    assert run("ingest_file", {"document_ref": ref, "filename": "x.bin"})[1].error.code == "WORKER_UNSUPPORTED_FILE_TYPE"
    assert run("ingest_file", {"document_ref": "nope.L5X", "filename": "nope.L5X"})[1].error.code == "WORKER_DOCUMENT_NOT_FOUND"


def test_path_traversal_blocked(put_doc, docroot):
    (docroot / "secret.L5X").write_bytes(b"x")
    _, s = run("ingest_file", {"document_ref": "../secret.L5X", "filename": "a.L5X"})
    assert s.error.code == "WORKER_DOCUMENT_NOT_FOUND"


def test_nameplate_happy(put_doc):
    reply = json.dumps({"manufacturer": "Rockwell Automation", "catalog_number": "1756-L73",
                        "product_type": "plc_module", "overall_confidence": 0.9})
    llm = FakeLLM([LLMResponse(text=reply)])
    deps.configure(documents=deps.documents(), llm_factory=lambda: llm)
    ref = put_doc("n.png", PNG)
    _, s = run("extract_nameplate", {"document_ref": ref, "media_type": "image/png", "hint": None})
    assert s.state == "succeeded"
    assert s.result["catalog_number"] == "1756-L73"
    assert len(llm.calls) == 1


def test_nameplate_bad_media_type_permanent(put_doc):
    deps.configure(documents=deps.documents(), llm_factory=lambda: FakeLLM([]))
    ref = put_doc("n.gif", PNG)
    _, s = run("extract_nameplate", {"document_ref": ref, "media_type": "image/gif", "hint": None})
    assert s.state == "failed" and s.error.code == "AI_NAMEPLATE_INPUT_INVALID"


def test_lifecycle_happy():
    from datetime import datetime, timezone
    from ai.features.lifecycle_research import FetchedPage

    quote = "The 1756-L73 controller is discontinued as of 2023-01-01."
    url = "https://vendor.example/1756-L73"

    class F:
        def fetch(self, u):
            return FetchedPage(u, 200, f"Intro. {quote} More text.", datetime.now(timezone.utc))

    reply = json.dumps({"status": "discontinued", "status_date": "2023-01-01",
                        "successor_catalog_numbers": [], "source_url": url,
                        "supporting_quote": quote, "confidence": 0.9})
    deps.configure(documents=deps.documents(), llm_factory=lambda: FakeLLM([LLMResponse(text=reply)]),
                   fetcher=F())
    _, s = run("refresh_lifecycle", {"catalog_number": "1756-L73", "manufacturer": "Rockwell Automation",
                                     "candidate_urls": [url]})
    assert s.state == "succeeded"
    assert s.result["lifecycle_status"] == "discontinued"


def test_provider_config_error_permanent():
    from ai.core.config import ProviderConfigError

    def boom():
        raise ProviderConfigError("no key")
    deps.configure(documents=deps.documents(), llm_factory=boom, fetcher=object())
    _, s = run("refresh_lifecycle", {"catalog_number": "X", "manufacturer": "Siemens", "candidate_urls": []})
    assert s.state == "failed"


def test_retry_then_success(put_doc, monkeypatch, logs):
    calls = {"n": 0}
    real = deps.documents()

    class Flaky:
        def get(self, ref, tenant):
            calls["n"] += 1
            if calls["n"] < 3:
                raise RetryableJobError("blip")
            return real.get(ref, tenant)

    deps.configure(documents=Flaky())
    ref = put_doc("c.L5X", (PARSER_FIXTURES / "sample_controller.L5X").read_bytes())
    _, s = run("ingest_file", {"document_ref": ref, "filename": "c.L5X"})
    assert calls["n"] == 3
    assert s.state == "succeeded"
    assert sum(1 for l in logs if l["event"] == "job_retry") == 2


def test_retries_exhausted_dead_letter(put_doc, logs):
    class Down:
        def get(self, ref, tenant):
            raise ConnectionError("down")

    deps.configure(documents=Down())
    _, s = run("ingest_file", {"document_ref": "a", "filename": "a.L5X"})
    assert s.state == "failed" and s.error.code == "JOB_RETRIES_EXHAUSTED"
    dl = [l for l in logs if l["event"] == "job_dead_letter"]
    assert len(dl) == 1 and dl[0]["code"] == "JOB_RETRIES_EXHAUSTED"


def test_idempotency(put_doc):
    ref = put_doc("c.L5X", (PARSER_FIXTURES / "sample_controller.L5X").read_bytes())
    p = {"document_ref": ref, "filename": "c.L5X"}
    a = submit("ingest_file", p, request_id="r1", tenant_id=TENANT, idempotency_key="k")
    b = submit("ingest_file", p, request_id="r2", tenant_id=TENANT, idempotency_key="k")
    c = submit("ingest_file", p, request_id="r3", tenant_id=TENANT, idempotency_key="other")
    d = submit("ingest_file", p, request_id="r4", tenant_id="t2", idempotency_key="k")
    assert a == b and c != a and d != a


def test_idempotency_expires():
    from jobqueue.status import IDEMPOTENCY_TTL_S, MemoryJobStore
    now = [0.0]
    st = MemoryJobStore(clock=lambda: now[0])
    assert st.claim_idempotency("t", "k", "j1") == "j1"
    now[0] = IDEMPOTENCY_TTL_S - 1
    assert st.claim_idempotency("t", "k", "j2") == "j1"
    now[0] = IDEMPOTENCY_TTL_S + 1
    assert st.claim_idempotency("t", "k", "j3") == "j3"


def test_request_id_tenant_in_every_log_line(put_doc, logs):
    ref = put_doc("c.L5X", (PARSER_FIXTURES / "sample_controller.L5X").read_bytes())
    run("ingest_file", {"document_ref": ref, "filename": "c.L5X"})
    assert logs
    for l in logs:
        assert l["request_id"] == "req-1" and l["tenant_id"] == TENANT and l["service"] == "worker"
        assert {"ts", "level", "event", "duration_ms", "code"} <= l.keys()
    assert any(l["event"] == "job_succeeded" and l["duration_ms"] is not None for l in logs)


def test_status_isolated_by_tenant(put_doc):
    ref = put_doc("c.L5X", (PARSER_FIXTURES / "sample_controller.L5X").read_bytes())
    jid, _ = run("ingest_file", {"document_ref": ref, "filename": "c.L5X"})
    assert get_status(jid, "other") is None


def test_celery_config_and_uuid7():
    from worker.app import app
    from jobqueue.status import uuid7
    assert app.conf.task_serializer == "json" and app.conf.accept_content == ["json"]
    assert app.conf.task_acks_late and app.conf.worker_prefetch_multiplier == 1
    a, b = uuid7(), uuid7()
    assert a[14] == "7" and a != b
