import httpx
import pytest
import respx

from collector import CollectorUploadError
from collector.client import ApiClient

API = "https://api.example.test"


@respx.mock
def test_upload_sends_key_idempotency_and_file(sample):
    route = respx.post(f"{API}/jobs/ingest").mock(
        return_value=httpx.Response(202, json={"job_id": "j-1", "state": "queued"}))
    c = ApiClient(API, "k3y")
    assert c.upload(sample, "f" * 64) == "j-1"
    req = route.calls.last.request
    assert req.headers["X-API-Key"] == "k3y"
    assert req.headers["Idempotency-Key"] == "f" * 64
    assert req.headers["User-Agent"].startswith("controls-lifecycle-collector/")
    body = req.content
    assert b'name="file"; filename="line1.L5X"' in body and b"SYNTH_LINE1" in body


@pytest.mark.parametrize("status,retryable", [(413, False), (422, False), (401, True), (500, True), (503, True)])
@respx.mock
def test_error_mapping(sample, status, retryable):
    respx.post(f"{API}/jobs/ingest").mock(
        return_value=httpx.Response(status, json={"error": {"code": "X_CODE", "message": "m"}}))
    with pytest.raises(CollectorUploadError) as e:
        ApiClient(API, "k").upload(sample, "f" * 64)
    assert e.value.retryable is retryable
    assert e.value.details["status"] == status and e.value.details["code"] == "X_CODE"


@respx.mock
def test_network_error_is_retryable(sample):
    respx.post(f"{API}/jobs/ingest").mock(side_effect=httpx.ConnectError("down"))
    with pytest.raises(CollectorUploadError) as e:
        ApiClient(API, "k").upload(sample, "f" * 64)
    assert e.value.retryable and e.value.details.get("status") is None


@respx.mock
def test_job_status_and_check_key():
    respx.get(f"{API}/jobs/j-1").mock(return_value=httpx.Response(200, json={"job_id": "j-1", "state": "running"}))
    respx.get(f"{API}/jobs/00000000-0000-0000-0000-000000000000").mock(
        side_effect=[httpx.Response(404), httpx.Response(401)])
    c = ApiClient(API, "k")
    assert c.job_status("j-1")["state"] == "running"
    assert c.check_key()[0] is True
    assert c.check_key()[0] is False
