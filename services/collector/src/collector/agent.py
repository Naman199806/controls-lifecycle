"""The collector loop: scan -> debounce -> hash -> dedupe -> queue -> upload -> poll. One pass = `tick()`."""
from __future__ import annotations

import logging
import threading
import time
from pathlib import Path

from collector.audit import AuditLog
from collector.client import ApiClient
from collector.config import Config
from collector.errors import CollectorUploadError
from collector.outbox import Outbox
from collector.prevalidate import prevalidate
from collector.scanner import StabilityTracker, iter_candidates, sha256_file

log = logging.getLogger("collector")


class Collector:
    def __init__(self, cfg: Config, client: ApiClient, outbox: Outbox | None = None,
                 audit: AuditLog | None = None) -> None:
        self.cfg = cfg
        self.client = client
        self.outbox = outbox or Outbox(cfg.queue_path)
        self.audit = audit or AuditLog(cfg.audit_path)
        self.stability = StabilityTracker(cfg.stable_seconds)
        # path -> (size, mtime_ns) already hashed, so unchanged files are not re-read every scan
        self._hashed: dict[str, tuple[int, int]] = {}

    # --- scanning -------------------------------------------------------------------------------
    def scan(self, now: float) -> list[str]:
        """Queue every stable, new file. Returns the sha256 values newly queued."""
        queued: list[str] = []
        for path in iter_candidates(self.cfg.folders, self.cfg.include):
            if not self.stability.observe(path, now):
                continue
            try:
                st = path.stat()
            except OSError:
                continue
            sig = (st.st_size, st.st_mtime_ns)
            if self._hashed.get(str(path)) == sig:
                continue
            self._hashed[str(path)] = sig
            try:
                reason = prevalidate(path, self.cfg.max_file_bytes)
                if reason:
                    self.audit.write("file_skipped", path=path, size=st.st_size, reason=reason)
                    continue
                digest = sha256_file(path)
            except OSError as e:
                self._hashed.pop(str(path), None)
                self.audit.write("file_unreadable", path=path, error=type(e).__name__)
                continue
            if self.outbox.add(digest, str(path), st.st_size, now=now):
                queued.append(digest)
                self.audit.write("file_queued", path=path, sha256=digest, size=st.st_size)
            else:
                self.audit.write("file_duplicate", path=path, sha256=digest)
        return queued

    # --- uploading ------------------------------------------------------------------------------
    def flush(self, now: float) -> int:
        """Try every due item. Stops early when the API is unreachable (no point hammering it)."""
        sent = 0
        for item in self.outbox.due(now):
            path = Path(item.path)
            try:
                if not path.is_file() or sha256_file(path) != item.sha256:
                    self.outbox.mark(item.sha256, "failed", error="source changed or removed before upload",
                                     now=now)
                    self.audit.write("upload_abandoned", path=path, sha256=item.sha256,
                                     reason="source changed or removed before upload")
                    continue
                job_id = self.client.upload(path, item.sha256)
            except CollectorUploadError as e:
                if e.retryable:
                    nxt = self.outbox.retry_later(item.sha256, e.message, now=now)
                    self.audit.write("upload_retry", path=path, sha256=item.sha256, error=e.message,
                                     attempts=item.attempts + 1, next_attempt_at=nxt)
                    if e.details.get("status") is None:  # network down: stop this pass
                        break
                else:
                    self.outbox.mark(item.sha256, "rejected", error=e.message, now=now)
                    self.audit.write("upload_rejected", path=path, sha256=item.sha256, error=e.message,
                                     status=e.details.get("status"), code=e.details.get("code"))
                continue
            self.outbox.mark(item.sha256, "uploaded", job_id=job_id, now=now)
            self.audit.write("uploaded", path=path, sha256=item.sha256, job_id=job_id)
            sent += 1
        return sent

    def poll(self, now: float) -> None:
        if not self.cfg.poll_jobs:
            return
        for item in self.outbox.in_state("uploaded"):
            try:
                st = self.client.job_status(item.job_id)
            except CollectorUploadError:
                return  # try again next tick
            state = st.get("state")
            if state == "succeeded":
                n = len((st.get("result") or {}).get("devices") or [])
                self.outbox.mark(item.sha256, "done", now=now)
                self.audit.write("job_succeeded", sha256=item.sha256, job_id=item.job_id, devices=n)
            elif state == "failed":
                err = st.get("error") or {}
                self.outbox.mark(item.sha256, "failed", error=err.get("code"), now=now)
                self.audit.write("job_failed", sha256=item.sha256, job_id=item.job_id,
                                 code=err.get("code"), message=err.get("message"))

    def tick(self, now: float | None = None) -> None:
        now = time.time() if now is None else now
        self.scan(now)
        self.flush(now)
        self.poll(now)

    def run_forever(self, stop: threading.Event | None = None) -> None:
        stop = stop or threading.Event()
        self.audit.write("collector_started", folders=[str(f) for f in self.cfg.folders],
                         api_url=self.cfg.api_url)
        while not stop.is_set():
            try:
                self.tick()
            except Exception as e:  # keep the service alive; the audit log says what happened
                log.exception("tick failed")
                self.audit.write("tick_error", error=type(e).__name__)
            stop.wait(self.cfg.scan_interval_s)
        self.audit.write("collector_stopped")
