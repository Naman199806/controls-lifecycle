"""Subscribe-only MQTT client (paho-mqtt 2.x).

Read-only by construction:
  * this wrapper has no publish / will_set method, and the inner paho client's publish and will_set
    are replaced by functions that raise, so no code path can send an application PUBLISH;
  * no will message, so the broker never publishes on our behalf when we drop off;
  * a persistent session (clean session off, QoS 1) so the broker holds messages for us while we are away,
    unless the broker rejects the client id or `persistent_session = false`;
  * Sparkplug NCMD / DCMD (writes to edge nodes) and host STATE topics are refused as subscriptions.
The only packets sent are MQTT protocol ones: CONNECT, SUBSCRIBE, PUBACK, PINGREQ, DISCONNECT.
"""
from __future__ import annotations

import logging
import ssl
import threading
from typing import Callable, Optional, Sequence

import paho.mqtt.client as paho

from collector.mqtt.config import BrokerConfig
from collector.mqtt.errors import MqttReadOnlyViolation

log = logging.getLogger("collector.mqtt")


def _refuse(*_a, **_k):
    raise MqttReadOnlyViolation("The MQTT collector is subscribe-only: publishing is disabled")


def _is_command_filter(f: str) -> bool:
    levels = f.split("/")
    if levels[0] not in ("spBv1.0", "+", "#"):
        return False
    if levels[0] == "#" or (len(levels) > 2 and levels[2] in ("NCMD", "DCMD", "STATE", "+", "#")):
        return True
    return len(levels) > 1 and levels[1] in ("STATE", "#")


class ReadOnlyMqttClient:
    def __init__(self, broker: BrokerConfig, password: Optional[str] = None) -> None:
        self.broker = broker
        self.connected = threading.Event()
        c = paho.Client(paho.CallbackAPIVersion.VERSION2, client_id=broker.client_id,
                         clean_session=not broker.persistent_session)
        c.publish = _refuse          # instance attributes shadow paho's methods
        c.will_set = _refuse
        if broker.username:
            c.username_pw_set(broker.username, password)
        if broker.tls:
            ctx = ssl.create_default_context(cafile=str(broker.ca_file) if broker.ca_file else None)
            c.tls_set_context(ctx)
        c.reconnect_delay_set(min_delay=1, max_delay=60)
        self._paho = c
        self._subs: list[str] = []
        self._on_message: Optional[Callable[[str, bytes], None]] = None
        self._on_state: Optional[Callable[[bool, bool], None]] = None
        self._session_present = False
        self._extra: set[int] = set()               # message ids of subscriptions that do not make us "connected"
        c.on_connect = self._handle_connect
        c.on_subscribe = self._handle_subscribe
        c.on_disconnect = self._handle_disconnect
        c.on_message = self._handle_message

    def start(self, subscriptions: Sequence[str], on_message: Callable[[str, bytes], None],
              on_state: Optional[Callable[[bool, bool], None]] = None) -> None:
        """`on_state(connected, session_present)`: session_present means the broker kept our session."""
        bad = [s for s in subscriptions if _is_command_filter(s)]
        if bad:
            raise MqttReadOnlyViolation(
                f"Refusing to subscribe to Sparkplug command / host STATE topics: {', '.join(bad)}",
                details={"topics": bad})
        self._subs = list(subscriptions)
        self._on_message = on_message
        self._on_state = on_state
        self._paho.connect_async(self.broker.host, self.broker.port, keepalive=self.broker.keepalive_s)
        self._paho.loop_start()

    def ask(self, topic: str) -> None:
        """One more read-only subscription (the broker's own version), apart from the topics we are here for."""
        if _is_command_filter(topic):
            raise MqttReadOnlyViolation("Refusing to subscribe to Sparkplug command / host STATE topics")
        _result, mid = self._paho.subscribe(topic, 0)
        if mid is not None:
            self._extra.add(mid)

    def stop(self) -> None:
        self._on_state = None
        try:
            self._paho.disconnect()
        finally:
            self._paho.loop_stop()
            self.connected.clear()

    # ---- paho callbacks (network thread) --------------------------------------------------------

    def _handle_connect(self, client, userdata, flags, reason_code, properties=None) -> None:
        if getattr(reason_code, "is_failure", False):
            log.warning("mqtt.connect_failed", extra={"reason": str(reason_code)})
            if not client._clean_session and "identifier" in str(reason_code).lower():
                client._clean_session = True             # this broker will not keep a session for us
                log.warning("mqtt.persistent_session_refused")
            return
        self._session_present = bool(getattr(flags, "session_present", False))
        if self._on_state is not None:
            self._on_state(True, self._session_present)
        if self._subs:   # subscribe again after every (re)connect: a session the broker dropped has none
            client.subscribe([(s, 1) for s in self._subs])
        else:
            self.connected.set()

    def _handle_subscribe(self, client, userdata, mid, reason_codes, properties=None) -> None:
        """"Connected" means the broker accepted our topics: before that it sends us nothing, and a broker that
        refuses every topic (an access rule) would otherwise look connected while no data ever arrives."""
        if mid in self._extra:
            self._extra.discard(mid)
            return
        refused = [t for t, rc in zip(self._subs, reason_codes) if getattr(rc, "is_failure", False)]
        if refused:
            log.warning("mqtt.subscribe_refused", extra={"topics": refused})
        accepted = len(self._subs) - len(refused)
        if accepted > 0:
            self.connected.set()
            log.info("mqtt.connected", extra={"host": self.broker.host, "subscriptions": accepted})

    def _handle_disconnect(self, client, userdata, flags, reason_code, properties=None) -> None:
        self.connected.clear()
        if self._on_state is not None:
            self._on_state(False, False)
        log.info("mqtt.disconnected", extra={"reason": str(reason_code)})

    def _handle_message(self, client, userdata, msg) -> None:
        if self._on_message is None:
            return
        try:
            self._on_message(msg.topic, bytes(msg.payload))
        except Exception:  # never let one bad message kill the network loop
            log.exception("mqtt.message_failed", extra={"topic": msg.topic})


__all__ = ["ReadOnlyMqttClient"]
