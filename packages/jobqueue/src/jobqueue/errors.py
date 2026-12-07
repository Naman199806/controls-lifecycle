"""Worker errors. Each carries a stable code that ends up in JobStatus.error.code."""
from __future__ import annotations


class JobError(Exception):
    code = "JOB_FAILED"

    def __init__(self, message: str = "", code: str | None = None):
        super().__init__(message)
        if code:
            self.code = code
        self.message = message


class RetryableJobError(JobError):
    """Transient (network, storage, provider hiccup). Retried with backoff."""
    code = "JOB_RETRYABLE"


class PermanentJobError(JobError):
    """Bad input or a deterministic failure. Never retried."""
    code = "JOB_PERMANENT"


class DocumentNotFound(PermanentJobError):
    code = "WORKER_DOCUMENT_NOT_FOUND"
