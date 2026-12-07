"""Job contract shared by the API (submits) and the worker (executes). Neither imports the other."""
from jobqueue.client import KINDS, get_status, set_dispatcher, submit
from jobqueue.documents import DocumentStore, LocalDocumentStore, configure_documents, get_documents
from jobqueue.errors import DocumentNotFound, JobError, PermanentJobError, RetryableJobError
from jobqueue.status import JobStatus, MemoryJobStore, RedisJobStore, get_store, set_store

__all__ = [
    "KINDS", "DocumentNotFound", "DocumentStore", "JobError", "JobStatus", "LocalDocumentStore",
    "MemoryJobStore", "PermanentJobError", "RedisJobStore", "RetryableJobError", "configure_documents",
    "get_documents", "get_status", "get_store", "set_dispatcher", "set_store", "submit",
]
