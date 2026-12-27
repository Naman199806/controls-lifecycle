"""Wire-up: read-only MQTT client -> LiveMapper -> LiveBatcher -> upload API."""
from __future__ import annotations

import logging
import threading
from datetime import datetime, timezone
from typing import Callable, Optional

from collector.mqtt.client import ReadOnlyMqttClient
from collector.mqtt.config import MqttConfig, subscriptions
from collector.mqtt.mapper import LiveMapper
from collector.mqtt.upload import LiveBatcher, LiveUploader
from collector.upload import LiveBuffer

log = logging.getLogger("collector.mqtt")


class MqttCollector:
    def __init__(self, cfg: MqttConfig, uploader: LiveUploader, *, password: Optional[str] = None,
                 clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
                 buffer: Optional[LiveBuffer] = None) -> None:
        self.cfg = cfg
        self.mapper = LiveMapper(cfg, clock=clock)
        self.batcher = LiveBatcher(uploader, max_batch=cfg.max_batch, buffer=buffer)
        self.client = ReadOnlyMqttClient(cfg.broker, password)
        self._lock = threading.Lock()     # the mapper keeps session state; one message at a time

    @property
    def connected(self) -> bool:
        return self.client.connected.is_set()

    def _on_message(self, topic: str, data: bytes) -> None:
        with self._lock:
            out = self.mapper.handle(topic, data)
        if out:
            self.batcher.add(out)

    def start(self) -> None:
        self.client.start(subscriptions(self.cfg), self._on_message)

    def flush(self) -> int:
        return self.batcher.flush()

    def stop(self) -> None:
        self.client.stop()
        self.flush()

    def run(self, stop: threading.Event) -> None:
        """Run until `stop` is set: flush every batch_seconds."""
        self.start()
        try:
            while not stop.wait(self.cfg.batch_seconds):
                self.flush()
        finally:
            self.stop()
            s = self.mapper.stats
            log.info("mqtt.stopped", extra={"messages": s.messages, "samples": s.samples, "events": s.events,
                                            "uploaded": self.batcher.uploaded, "dropped": self.batcher.dropped})


__all__ = ["MqttCollector"]
