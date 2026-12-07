"""S3-compatible DocumentStore (AWS S3, Supabase Storage's S3 endpoint, MinIO).

Keys are ``<tenant_id>/<document_ref>``. A ref that could leave the tenant prefix is refused
before any network call (tenant path jail). Objects are written with server-side encryption
and a content type, and both put and get enforce a maximum size.

boto3 is an optional dependency (``pip install jobqueue[s3]``) and is imported lazily.
"""
from __future__ import annotations

import mimetypes
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from jobqueue.errors import DocumentNotFound, PermanentJobError, RetryableJobError

DEFAULT_MAX_BYTES = 50 * 1024 * 1024
_TENANT = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_REF_PART = re.compile(r"^[A-Za-z0-9._-]{1,200}$")
_NOT_FOUND = {"NoSuchKey", "404", "NotFound"}
_TRANSIENT = {"SlowDown", "RequestTimeout", "InternalError", "ServiceUnavailable", "503", "500",
              "ThrottlingException", "RequestTimeTooSkewed"}


class DocumentTooLarge(PermanentJobError):
    code = "STORAGE_DOCUMENT_TOO_LARGE"


class StorageConfigError(PermanentJobError):
    code = "STORAGE_NOT_CONFIGURED"


@dataclass(frozen=True)
class S3Config:
    bucket: str
    endpoint_url: str | None = None
    region: str | None = None
    access_key_id: str | None = None
    secret_access_key: str | None = None
    sse: str | None = "AES256"          # "AES256", "aws:kms", or None to send no SSE header
    kms_key_id: str | None = None
    max_bytes: int = DEFAULT_MAX_BYTES
    force_path_style: bool = False      # Supabase Storage and MinIO need path-style addressing

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "S3Config":
        bucket = env.get("S3_BUCKET", "").strip()
        if not bucket:
            raise StorageConfigError("DOCUMENT_STORE=s3 needs S3_BUCKET")
        sse = env.get("S3_SSE", "AES256").strip()
        return cls(
            bucket=bucket,
            endpoint_url=env.get("S3_ENDPOINT_URL") or None,
            region=env.get("S3_REGION") or env.get("AWS_REGION") or None,
            access_key_id=env.get("S3_ACCESS_KEY_ID") or None,
            secret_access_key=env.get("S3_SECRET_ACCESS_KEY") or None,
            sse=None if sse.lower() in ("", "none", "off") else sse,
            kms_key_id=env.get("S3_KMS_KEY_ID") or None,
            max_bytes=int(env.get("S3_MAX_BYTES") or DEFAULT_MAX_BYTES),
            force_path_style=(env.get("S3_FORCE_PATH_STYLE", "").lower() in ("1", "true", "yes")),
        )


def object_key(document_ref: str, tenant_id: str) -> str:
    """``<tenant_id>/<document_ref>``, or DocumentNotFound if either part could escape the prefix."""
    tenant_id = str(tenant_id)
    if not _TENANT.match(tenant_id):
        raise DocumentNotFound("invalid tenant id for storage")
    parts = str(document_ref).split("/")
    if not parts or any(p in ("", ".", "..") or not _REF_PART.match(p) for p in parts):
        raise DocumentNotFound("document_ref outside tenant storage")
    return f"{tenant_id}/{'/'.join(parts)}"


def _content_type(document_ref: str) -> str:
    guessed, _ = mimetypes.guess_type(document_ref)
    ext = document_ref.rsplit(".", 1)[-1].lower() if "." in document_ref else ""
    if ext in ("l5x", "aml"):
        return "application/xml"
    return guessed or "application/octet-stream"


class S3DocumentStore:
    def __init__(self, config: S3Config, client: Any | None = None):
        self.config = config
        self._client = client

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "S3DocumentStore":
        return cls(S3Config.from_env(env))

    @property
    def client(self) -> Any:
        if self._client is None:
            try:
                import boto3
                from botocore.config import Config
            except ImportError as exc:  # pragma: no cover - depends on install
                raise StorageConfigError("boto3 not installed: pip install jobqueue[s3]") from exc
            c = self.config
            self._client = boto3.client(
                "s3", endpoint_url=c.endpoint_url, region_name=c.region,
                aws_access_key_id=c.access_key_id, aws_secret_access_key=c.secret_access_key,
                config=Config(
                    connect_timeout=5, read_timeout=30, retries={"max_attempts": 3, "mode": "standard"},
                    s3={"addressing_style": "path" if c.force_path_style else "auto"},
                ),
            )
        return self._client

    def _wrap(self, exc: Exception) -> Exception:
        code = ""
        resp = getattr(exc, "response", None)
        if isinstance(resp, dict):
            code = str(resp.get("Error", {}).get("Code", ""))
        if code in _NOT_FOUND:
            return DocumentNotFound("document not found")
        if code and code not in _TRANSIENT:
            return PermanentJobError(f"storage error {code}", "STORAGE_REQUEST_FAILED")
        return RetryableJobError(f"storage call failed: {type(exc).__name__}")

    def put(self, document_ref: str, tenant_id: str, data: bytes) -> None:
        key = object_key(document_ref, tenant_id)
        if len(data) > self.config.max_bytes:
            raise DocumentTooLarge(f"document exceeds {self.config.max_bytes} bytes")
        kw: dict[str, Any] = {"Bucket": self.config.bucket, "Key": key, "Body": data,
                              "ContentType": _content_type(document_ref)}
        if self.config.sse:
            kw["ServerSideEncryption"] = self.config.sse
            if self.config.sse == "aws:kms" and self.config.kms_key_id:
                kw["SSEKMSKeyId"] = self.config.kms_key_id
        try:
            self.client.put_object(**kw)
        except Exception as exc:  # botocore ClientError / connection errors
            raise self._wrap(exc) from None

    def get(self, document_ref: str, tenant_id: str) -> bytes:
        key = object_key(document_ref, tenant_id)
        try:
            obj = self.client.get_object(Bucket=self.config.bucket, Key=key)
        except Exception as exc:
            raise self._wrap(exc) from None
        if int(obj.get("ContentLength") or 0) > self.config.max_bytes:
            obj["Body"].close()
            raise DocumentTooLarge(f"document exceeds {self.config.max_bytes} bytes")
        try:
            data = obj["Body"].read(self.config.max_bytes + 1)
        except Exception as exc:
            raise self._wrap(exc) from None
        if len(data) > self.config.max_bytes:
            raise DocumentTooLarge(f"document exceeds {self.config.max_bytes} bytes")
        return data
