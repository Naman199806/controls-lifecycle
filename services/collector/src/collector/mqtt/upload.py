"""Batch and upload live samples / state events to the collector upload API.

Shape (owned by brief 85, `services/collector/src/collector/upload.py` + `POST /collector/*`):
    POST /collector/samples {"source": "mqtt", "machine_id": uuid, "samples": [{tag, ts, value, unit}]}  <= 5000
    POST /collector/events  {"source": "mqtt", "machine_id": uuid, "events": [{kind, state, ts, reason_code, reason_text}]}

The values wait in `collector.upload.LiveBuffer`, on disk. Outbound HTTPS only.
"""
from __future__ import annotations

import logging
import math
import threading
from datetime import datetime
from typing import Iterable, Optional, Protocol, Sequence

import httpx

from collector import __version__, tls
from collector.client import PERMANENT_STATUSES
from collector.errors import CollectorUploadError
from collector.mqtt.config import MAX_UPLOAD_SAMPLES
from collector.mqtt.mapper import Output, Sample, StateEvent
from collector.upload import DROPPED_TAG, LiveBuffer

log = logging.getLogger("collector.mqtt")
SOURCE = "mqtt"


class LiveUploader(Protocol):
    def post_samples(self, machine_id: str, samples: Sequence[Sample]) -> None: ...
    def post_events(self, machine_id: str, events: Sequence[StateEvent]) -> None: ...


class HttpLiveUploader:
    def __init__(self, api_url: str, api_key: str, *, proxy: str | None = None, timeout: float = 30.0,
                 transport: httpx.BaseTransport | None = None) -> None:
        self.http = httpx.Client(
            base_url=api_url, proxy=proxy, timeout=timeout, transport=transport, verify=tls.context(),
            headers={"X-API-Key": api_key, "User-Agent": f"controls-lifecycle-collector/{__version__}"})

    def close(self) -> None:
        self.http.close()

    def _post(self, path: str, body: dict) -> None:
        try:
            r = self.http.post(path, json=body)
        except httpx.HTTPError as e:
            raise CollectorUploadError(f"API unreachable: {type(e).__name__}", retryable=True) from e
        if r.status_code < 300:
            return
        retryable = r.status_code not in PERMANENT_STATUSES
        raise CollectorUploadError(f"Upload rejected: HTTP {r.status_code}", retryable=retryable,
                                   details={"status": r.status_code, "path": path})

    def post_samples(self, machine_id: str, samples: Sequence[Sample]) -> None:
        if len(samples) > MAX_UPLOAD_SAMPLES:
            raise ValueError(f"at most {MAX_UPLOAD_SAMPLES} samples per call")
        self._post("/collector/samples", {"source": SOURCE, "machine_id": machine_id,
                                          "samples": [s.as_json() for s in samples]})

    def post_events(self, machine_id: str, events: Sequence[StateEvent]) -> None:
        if len(events) > MAX_UPLOAD_SAMPLES:
            raise ValueError(f"at most {MAX_UPLOAD_SAMPLES} events per call")
        self._post("/collector/events", {"source": SOURCE, "machine_id": machine_id,
                                         "events": [e.as_json() for e in events]})


class LiveBatcher:
    """MQTT callbacks add, a timer flushes. The values wait in the same disk buffer, under the same rule, as the OPC UA
    command's (`collector.upload.LiveBuffer`, brief 362): a stopped or killed process loses nothing."""

    def __init__(self, uploader: LiveUploader, *, max_batch: int = MAX_UPLOAD_SAMPLES,
                 max_buffer: Optional[int] = None, buffer: Optional[LiveBuffer] = None) -> None:
        self.uploader = uploader
        self.max_batch = max_batch
        self.buffer = buffer or LiveBuffer(":memory:", max_rows=max_buffer)
        self._flush_lock = threading.Lock()
        self.failures = 0
        self.rejected = 0
        self.uploaded = 0

    @property
    def pending(self) -> int:
        return sum(self.buffer.pending().values())

    @property
    def dropped(self) -> int:
        return self.buffer.stats()["dropped"]

    def add(self, items: Iterable[Output]) -> None:
        for o in items:
            x = o.item
            if o.kind == "event":
                self.buffer.add_event(SOURCE, o.machine_id, x.state, x.ts, x.reason_code, x.reason_text)
            elif math.isfinite(x.value):                        # NaN / inf cannot be sent as JSON
                self.buffer.add_sample(SOURCE, o.machine_id, x.tag, x.ts, x.value, x.unit)

    def flush(self) -> int:
        """Upload everything buffered (states first). Returns items accepted; retryable failures stay buffered."""
        with self._flush_lock:
            sent = 0
            try:
                for run in self.buffer.dropped_runs():
                    _, machine, start, stop, n = run
                    marks = [Sample(DROPPED_TAG, datetime.fromisoformat(start), float(n), None),
                             Sample(DROPPED_TAG, datetime.fromisoformat(stop), 0.0, None)]
                    self._send(self.uploader.post_samples, machine, marks[:1] if stop == start else marks)
                    self.buffer.dropped_sent(run)
                for table, take, post, make in (
                        ("events", self.buffer.next_events, self.uploader.post_events,
                         lambda i: StateEvent(i["state"], datetime.fromisoformat(i["ts"]), i["reason_code"],
                                              i["reason_text"])),
                        ("samples", self.buffer.next_samples, self.uploader.post_samples,
                         lambda i: Sample(i["tag"], datetime.fromisoformat(i["ts"]), i["value"], i["unit"]))):
                    while batches := take(self.max_batch):
                        b = batches[0]
                        ok = self._send(post, b.key[1], [make(i) for i in b.items])
                        self.buffer.remove(table, b.ids, rejected=not ok)
                        sent += len(b.ids) if ok else 0
            except CollectorUploadError as e:                   # retryable: everything not accepted stays
                self.failures += 1
                log.warning("mqtt.upload_failed", extra={"code": e.code})
            self.uploaded += sent
            return sent

    def _send(self, post, machine: str, items: list) -> bool:
        """True: accepted. False: refused for good. A retryable failure is raised."""
        try:
            post(machine, items)
            return True
        except CollectorUploadError as e:
            if e.retryable:
                raise
            self.rejected += len(items)
            log.error("mqtt.upload_rejected", extra={"code": e.code, "machine_id": machine})
            return False


__all__ = ["HttpLiveUploader", "LiveBatcher", "LiveUploader", "SOURCE"]
