"""S3DocumentStore against moto (no network)."""
from __future__ import annotations

import pytest

boto3 = pytest.importorskip("boto3")
moto = pytest.importorskip("moto")

import jobqueue  # noqa: E402
from jobqueue import DocumentNotFound, PermanentJobError, RetryableJobError  # noqa: E402
from jobqueue.documents import configure_documents, get_documents  # noqa: E402
from jobqueue.storage_s3 import (  # noqa: E402
    DocumentTooLarge, S3Config, S3DocumentStore, StorageConfigError, object_key,
)

BUCKET = "cl-docs-test"
TA, TB = "11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222"


@pytest.fixture
def s3(monkeypatch):
    for k, v in {"AWS_ACCESS_KEY_ID": "testing", "AWS_SECRET_ACCESS_KEY": "testing",
                 "AWS_DEFAULT_REGION": "us-east-1"}.items():
        monkeypatch.setenv(k, v)
    with moto.mock_aws():
        client = boto3.client("s3", region_name="us-east-1")
        client.create_bucket(Bucket=BUCKET)
        yield client


def make(s3, **kw):
    return S3DocumentStore(S3Config(bucket=BUCKET, region="us-east-1", **kw), client=s3)


def test_roundtrip_with_tenant_key_sse_and_content_type(s3):
    store = make(s3)
    store.put("abc123.l5x", TA, b"<RSLogix5000Content/>")
    assert store.get("abc123.l5x", TA) == b"<RSLogix5000Content/>"
    head = s3.head_object(Bucket=BUCKET, Key=f"{TA}/abc123.l5x")
    assert head["ServerSideEncryption"] == "AES256"
    assert head["ContentType"] == "application/xml"
    store.put("photo.jpg", TA, b"\xff\xd8")
    assert s3.head_object(Bucket=BUCKET, Key=f"{TA}/photo.jpg")["ContentType"] == "image/jpeg"


def test_sse_can_be_disabled_for_providers_that_reject_the_header(s3):
    make(s3, sse=None).put("a.csv", TA, b"x")
    assert "ServerSideEncryption" not in s3.head_object(Bucket=BUCKET, Key=f"{TA}/a.csv")


def test_tenant_isolation_same_ref_different_tenant(s3):
    store = make(s3)
    store.put("same.aml", TA, b"tenant a")
    with pytest.raises(DocumentNotFound):
        store.get("same.aml", TB)
    store.put("same.aml", TB, b"tenant b")
    assert store.get("same.aml", TA) == b"tenant a"
    assert store.get("same.aml", TB) == b"tenant b"


@pytest.mark.parametrize("ref", [
    "../x.l5x", f"../{TB}/same.aml", "a/../../b", "/abs.l5x", "a//b", ".", "", r"a\..\b",
    "a b.l5x", "%2e%2e/x",
])
def test_path_jail_refuses_refs_that_could_escape(s3, ref):
    store = make(s3)
    with pytest.raises(DocumentNotFound):
        store.put(ref, TA, b"x")
    with pytest.raises(DocumentNotFound):
        store.get(ref, TA)
    assert s3.list_objects_v2(Bucket=BUCKET).get("KeyCount", 0) == 0


@pytest.mark.parametrize("tenant", ["", "..", "a/b", "t" * 65])
def test_path_jail_refuses_bad_tenant_ids(tenant):
    with pytest.raises(DocumentNotFound):
        object_key("x.l5x", tenant)


def test_nested_ref_stays_under_tenant_prefix():
    assert object_key("uploads/2026/x.l5x", TA) == f"{TA}/uploads/2026/x.l5x"


def test_max_size_enforced_on_put_and_get(s3):
    small = make(s3, max_bytes=4)
    with pytest.raises(DocumentTooLarge) as e:
        small.put("big.csv", TA, b"12345")
    assert e.value.code == "STORAGE_DOCUMENT_TOO_LARGE"
    make(s3).put("big.csv", TA, b"12345")  # written by a store with a larger limit
    with pytest.raises(DocumentTooLarge):
        small.get("big.csv", TA)


def test_missing_object_is_document_not_found(s3):
    with pytest.raises(DocumentNotFound) as e:
        make(s3).get("nope.l5x", TA)
    assert e.value.code == "WORKER_DOCUMENT_NOT_FOUND"


def test_missing_bucket_is_permanent_and_network_error_is_retryable(s3):
    with pytest.raises(PermanentJobError):
        S3DocumentStore(S3Config(bucket="no-such-bucket"), client=s3).put("a.csv", TA, b"x")

    class Broken:
        def get_object(self, **kw):
            raise ConnectionError("down")

    with pytest.raises(RetryableJobError):
        S3DocumentStore(S3Config(bucket=BUCKET), client=Broken()).get("a.csv", TA)


def test_config_from_env():
    c = S3Config.from_env({"S3_BUCKET": "b", "S3_ENDPOINT_URL": "https://x.supabase.co/storage/v1/s3",
                           "S3_REGION": "eu-central-1", "S3_SSE": "none", "S3_MAX_BYTES": "10",
                           "S3_FORCE_PATH_STYLE": "true"})
    assert (c.bucket, c.region, c.sse, c.max_bytes, c.force_path_style) == (
        "b", "eu-central-1", None, 10, True)
    assert c.endpoint_url.endswith("/s3")
    assert S3Config.from_env({"S3_BUCKET": "b"}).sse == "AES256"
    with pytest.raises(StorageConfigError):
        S3Config.from_env({})


def test_get_documents_picks_s3_when_configured(monkeypatch, s3):
    monkeypatch.setenv("DOCUMENT_STORE", "s3")
    monkeypatch.setenv("S3_BUCKET", BUCKET)
    monkeypatch.setenv("S3_REGION", "us-east-1")
    configure_documents(None)
    try:
        store = get_documents()
        assert isinstance(store, S3DocumentStore)
        store.put("via-env.l5x", TA, b"ok")  # real boto3 client, intercepted by moto
        assert store.get("via-env.l5x", TA) == b"ok"
    finally:
        configure_documents(None)


def test_get_documents_defaults_to_local(monkeypatch, tmp_path):
    monkeypatch.delenv("DOCUMENT_STORE", raising=False)
    monkeypatch.setenv("DOCUMENT_ROOT", str(tmp_path))
    configure_documents(None)
    try:
        assert isinstance(get_documents(), jobqueue.LocalDocumentStore)
    finally:
        configure_documents(None)
