"""Batch and upload live samples / state events to the collector upload API.

Shape (owned by brief 85, `services/collector/src/collector/upload.py` + `POST /collector/*`):
    POST /collector/samples {"source": "mqtt", "machine_id": uuid, "samples": [{tag, ts, value, unit}]}  <= 5000
    POST /collector/events  {"source": "mqtt", "machine_id": uuid, "events": [{kind, state, ts, reason_code, reason_text}]}

This is a local stand-in until brief 85's uploader is merged (see the PR's integration notes): same
endpoints and bodies, an in-memory bounded buffer instead of 85's disk buffer. Outbound HTTPS only.
"""
from __future__ import annotations

import logging
import threading
from collections import deque
from typing import Iterable, Protocol, Sequence

import httpx

from collector import __version__, tls
from collector.client import PERMANENT_STATUSES
from collector.errors import CollectorUploadError
from collector.mqtt.config import MAX_UPLOAD_SAMPLES
from collector.mqtt.mapper import Output, Sample, StateEvent

log = logging.getLogger("collector.mqtt")
SOURCE = "mqtt"
MAX_BUFFER = 200_000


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
    """Thread-safe buffer: MQTT callbacks add, a timer flushes. Oldest items are dropped past max_buffer."""

    def __init__(self, uploader: LiveUploader, *, max_batch: int = MAX_UPLOAD_SAMPLES,
                 max_buffer: int = MAX_BUFFER) -> None:
        self.uploader = uploader
        self.max_batch = max_batch
        self._buf: deque[Output] = deque()
        self._max_buffer = max_buffer
        self._lock = threading.Lock()
        self._flush_lock = threading.Lock()
        self.dropped = 0
        self.failures = 0
        self.rejected = 0
        self.uploaded = 0

    @property
    def pending(self) -> int:
        with self._lock:
            return len(self._buf)

    def add(self, items: Iterable[Output]) -> None:
        with self._lock:
            for it in items:
                self._buf.append(it)
            while len(self._buf) > self._max_buffer:
                self._buf.popleft()
                self.dropped += 1

    def flush(self) -> int:
        """Upload everything buffered. Returns items accepted; retryable failures stay buffered."""
        with self._flush_lock:
            with self._lock:
                items, self._buf = list(self._buf), deque()
            groups: dict[tuple[str, str], list[Output]] = {}
            for it in items:
                groups.setdefault((it.machine_id, it.kind), []).append(it)
            sent, keep = 0, []
            for (machine, kind), group in groups.items():
                for i in range(0, len(group), self.max_batch):
                    chunk = group[i:i + self.max_batch]
                    try:
                        if kind == "sample":
                            self.uploader.post_samples(machine, [o.item for o in chunk])
                        else:
                            self.uploader.post_events(machine, [o.item for o in chunk])
                    except CollectorUploadError as e:
                        if e.retryable:
                            self.failures += 1
                            keep += group[i:]
                            log.warning("mqtt.upload_failed", extra={"code": e.code, "machine_id": machine})
                        else:
                            self.rejected += len(chunk)
                            log.error("mqtt.upload_rejected", extra={"code": e.code, "machine_id": machine})
                            continue
                        break
                    sent += len(chunk)
            if keep:
                with self._lock:
                    self._buf.extendleft(reversed(keep))
                    while len(self._buf) > self._max_buffer:
                        self._buf.pop()
                        self.dropped += 1
            self.uploaded += sent
            return sent


__all__ = ["HttpLiveUploader", "LiveBatcher", "LiveUploader", "SOURCE"]
