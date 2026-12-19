"""Subscribe-only MQTT topic discovery for the tag wizard (plain MQTT and Sparkplug B topics).

The only packets this module sends are CONNECT, SUBSCRIBE, PINGREQ and DISCONNECT. `publish` and `will_set` on the
inner paho client are replaced by functions that raise, no will message is registered, and Sparkplug command
(NCMD, DCMD) and host STATE topics, or a bare `#`, are refused as subscriptions.
"""
from __future__ import annotations

import json
import ssl
import threading
import time
from dataclasses import dataclass
from typing import Optional, Sequence

import paho.mqtt.client as paho

from .errors import MqttAuthRejected, MqttUnreachable, WriteRefused
from .models import Tag

# What a Sparkplug B edge node announces and reports: births carry the metric list, data carries the changes.
SPARKPLUG_DISCOVERY = ("spBv1.0/+/NBIRTH/+", "spBv1.0/+/DBIRTH/+/+", "spBv1.0/+/NDATA/+", "spBv1.0/+/DDATA/+/+")
MAX_TOPICS = 5000


@dataclass(frozen=True, slots=True)
class MqttTarget:
    host: str
    port: int = 1883
    username: Optional[str] = None
    password: Optional[str] = None
    tls: bool = False
    ca_file: Optional[str] = None
    client_id: str = "plantkit-discovery"


def _refuse(*_a: object, **_k: object) -> None:
    raise WriteRefused("The connection kit is subscribe-only: publishing is disabled.")


def refused_filter(f: str) -> Optional[str]:
    """Why a subscription filter is not allowed, or None."""
    levels = f.split("/")
    if f == "#" or levels[0] == "#":
        return "A bare # also matches command topics. Name the topics or the Sparkplug group."
    if levels[0] == "spBv1.0":
        if len(levels) > 1 and levels[1] in ("STATE", "#"):
            return "Sparkplug STATE topics belong to the host application."
        if len(levels) > 2 and levels[2] in ("NCMD", "DCMD", "+", "#"):
            return "Sparkplug NCMD and DCMD topics write to edge nodes. Subscribe to BIRTH and DATA only."
    if levels[0] == "+" and len(levels) > 2 and levels[2] in ("NCMD", "DCMD"):
        return "Command topics are refused."
    return None


def _kind(topic: str, payload: bytes) -> str:
    if topic.startswith("spBv1.0/"):
        return "sparkplug"
    try:
        v = json.loads(payload.decode("utf-8"))
    except Exception:
        return "text"
    return "number" if isinstance(v, (int, float)) and not isinstance(v, bool) else "json"


def discover_topics(target: MqttTarget, filters: Sequence[str] = SPARKPLUG_DISCOVERY, seconds: float = 10.0,
                    max_topics: int = MAX_TOPICS, connect_timeout: float = 10.0) -> list[Tag]:
    """Listen for `seconds` and return every topic that spoke, as Tags (address = topic). Read-only."""
    for f in filters:
        why = refused_filter(f)
        if why:
            raise WriteRefused(f"Subscription {f!r} refused: {why}", details={"filter": f})
    seen: dict[str, Tag] = {}
    connected = threading.Event()
    failure: list[Exception] = []
    c = paho.Client(paho.CallbackAPIVersion.VERSION2, client_id=target.client_id, clean_session=True)
    c.publish = _refuse
    c.will_set = _refuse
    if target.username:
        c.username_pw_set(target.username, target.password)
    if target.tls:
        c.tls_set_context(ssl.create_default_context(cafile=target.ca_file))

    def on_connect(client, _u, _f, rc, _p=None):
        if getattr(rc, "is_failure", False):
            text = str(rc).lower()
            failure.append(MqttAuthRejected("The broker refused the user name or password.", details={"host": target.host})
                           if "authorized" in text or "bad user" in text or "credentials" in text
                           else MqttUnreachable(f"The broker refused the connection ({rc}).", details={"host": target.host}))
            connected.set()
            return
        client.subscribe([(f, 0) for f in filters])
        connected.set()

    def on_message(_c, _u, msg):
        if len(seen) >= max_topics or msg.topic in seen:
            return
        seen[msg.topic] = Tag(address=msg.topic, name=msg.topic.rsplit("/", 1)[-1], path=msg.topic,
                              datatype=_kind(msg.topic, bytes(msg.payload)))

    c.on_connect, c.on_message = on_connect, on_message
    try:
        c.connect_async(target.host, target.port, keepalive=30)
        c.loop_start()
        if not connected.wait(connect_timeout):
            raise MqttUnreachable("No answer from the broker. Check the address, the port and the firewall.",
                                  details={"host": target.host, "port": target.port})
        if failure:
            raise failure[0]
        time.sleep(max(0.0, seconds))
    finally:
        try:
            c.disconnect()
        finally:
            c.loop_stop()
    return sorted(seen.values(), key=lambda t: t.address)


__all__ = ["MqttTarget", "SPARKPLUG_DISCOVERY", "discover_topics", "refused_filter"]
