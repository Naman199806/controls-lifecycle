"""E2E (brief 86): synthetic Sparkplug B edge node + JSON publisher -> in-process MQTT broker (127.0.0.1)
-> MQTT collector (subscribe-only) -> collector upload API -> live line status.

Brief 85 owns POST /collector/samples and /collector/events and store.live; it was not merged when this
was written, so a local stub of those endpoints (same request shape) writes into the in-memory
store.live stand-in (services/api/tests/live_read_fake.py). Swap in 85's router at merge.

Read-only: the test also asserts nothing but the synthetic edge node ever published to the broker.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Literal, Optional

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
sys.path.insert(0, str(ROOT / "services" / "collector" / "tests" / "mqtt"))

pytest.importorskip("paho.mqtt.client")
pytest.importorskip("amqtt")
pytest.importorskip("google.protobuf")

from pydantic import BaseModel, Field  # noqa: E402


# ---- stand-in request bodies for brief 85's upload API (same shape as the brief) ----------------

class SampleIn(BaseModel):
    tag: str
    ts: str
    value: float
    unit: Optional[str] = None

class EventIn(BaseModel):
    kind: Literal["state"]
    state: Literal["running", "stopped", "faulted", "idle"]
    ts: str
    reason_code: Optional[str] = None
    reason_text: Optional[str] = None

class SamplesBody(BaseModel):
    source: Literal["opcua", "mqtt"]
    machine_id: str
    samples: list[SampleIn] = Field(max_length=5000)

class EventsBody(BaseModel):
    source: Literal["opcua", "mqtt"]
    machine_id: str
    events: list[EventIn] = Field(max_length=5000)



def _upload_stub_router(api_key: str, who):
    """Stand-in for brief 85's collector upload API (auth: API key with scope ingest:write)."""
    from fastapi import APIRouter, Header, HTTPException

    import store
    from v3_harness import FakeSession

    r = APIRouter()

    def _session(key: Optional[str]):
        if key != api_key:
            raise HTTPException(401, "bad key")
        return FakeSession(who.current.tenant_id, who.current.user_id)

    @r.post("/collector/samples")
    def samples(body: SamplesBody, x_api_key: Optional[str] = Header(default=None)):
        n = store.live.record_samples(_session(x_api_key), body.source, body.machine_id,
                                      [x.model_dump() for x in body.samples])
        return {"accepted": n}

    @r.post("/collector/events")
    def events(body: EventsBody, x_api_key: Optional[str] = Header(default=None)):
        n = store.live.record_events(_session(x_api_key), body.source, body.machine_id,
                                     [x.model_dump() for x in body.events])
        return {"accepted": n}

    return r


@pytest.fixture
def stack(monkeypatch):
    from api.routes import live, machines, plants
    from live_read_fake import install_fake_live
    from process_fake import install_fake_process
    from v3_harness import install_fake_store, make_client

    db = install_fake_store(monkeypatch)
    process = install_fake_process(monkeypatch, db)
    install_fake_live(monkeypatch, db, process)
    client, who = make_client(plants.router, machines.router, live.router)  # live: until main.py registers it
    client.app.include_router(_upload_stub_router("k-e2e", who))
    return client


def _forward(client):
    import httpx

    def handler(req: httpx.Request) -> httpx.Response:
        r = client.request(req.method, req.url.path, content=req.content, headers=dict(req.headers))
        return httpx.Response(r.status_code, content=r.content, headers=r.headers)
    return httpx.MockTransport(handler)


def test_sparkplug_and_json_to_live_line_view(stack):
    from collector.mqtt import HttpLiveUploader, MqttCollector, parse_mqtt_config
    from collector.mqtt.sparkplug import FLOAT, STRING
    from mqtt_fixtures import DEVICE, EdgeNode, InProcessBroker, Spy, metric, nbirth, payload, topic, wait_until

    c = stack
    pid = c.post("/plants", json={"name": "Synthetic plant"}).json()["id"]
    lid = c.post(f"/plants/{pid}/lines", json={"name": "Bottling line 1"}).json()["id"]
    filler = c.post(f"/lines/{lid}/machines", json={"name": "Filler"}).json()["id"]
    press = c.post(f"/lines/{lid}/machines", json={"name": "Cap press"}).json()["id"]

    broker = InProcessBroker().start()
    spy = Spy(broker.port)
    cfg = parse_mqtt_config({
        "api": {"api_url": "https://api.example.test", "api_key_env": "COLLECTOR_API_KEY"},
        "broker": {"host": "127.0.0.1", "port": broker.port, "client_id": "e2e-collector", "allow_insecure": True},
        "json_topic": [
            {"topic": "plant/line1/press/pressure", "machine_id": press, "tag": "Press pressure", "unit": "bar",
             "value_key": "v"},
            {"topic": "plant/line1/press/state", "machine_id": press, "kind": "state", "value_key": "state"}],
        "sparkplug": [{"group_id": "SynthPlant", "edge_node_id": "Line1Edge", "device_id": DEVICE,
                       "machine_id": filler, "state_metric": "Status/State",
                       "reason_code_metric": "Status/StopReason", "reason_text_metric": "Status/StopText",
                       "metrics": {"Process/Temperature": {"tag": "Filler temperature", "unit": "degC"}}}],
    })
    uploader = HttpLiveUploader(cfg.api_url, "k-e2e", transport=_forward(c))
    col = MqttCollector(cfg, uploader)
    col.start()
    edge = EdgeNode(broker.port)
    try:
        assert wait_until(lambda: col.connected)
        now_ms = int(time.time() * 1000)
        edge.publish(topic("NBIRTH"), nbirth(seq=0))
        edge.publish(topic("DBIRTH", DEVICE), payload(
            [metric("Process/Temperature", 21.0, FLOAT, alias=10), metric("Status/State", "RUNNING", STRING, alias=11),
             metric("Status/StopReason", "", STRING, alias=12), metric("Status/StopText", "", STRING, alias=13)],
            seq=1, ts_ms=now_ms - 60_000))
        for i in range(5):
            edge.publish(topic("DDATA", DEVICE), payload([metric(None, 21.0 + i, FLOAT, alias=10)], seq=2 + i,
                                                          ts_ms=now_ms - 50_000 + i * 1000))
        edge.publish(topic("DDATA", DEVICE), payload(
            [metric(None, "JAM", STRING, alias=12), metric(None, "Bottle jam at infeed", STRING, alias=13),
             metric(None, "STOPPED", STRING, alias=11)], seq=7, ts_ms=now_ms - 30_000))
        edge.publish("plant/line1/press/pressure", json.dumps({"v": 4.5}).encode())
        edge.publish("plant/line1/press/state", json.dumps({"state": "running"}).encode())
        assert wait_until(lambda: col.mapper.stats.messages >= 10)
        assert col.flush() > 0 and col.batcher.pending == 0
    finally:
        col.stop()
        edge.stop()
        spy.stop()
        broker.stop()
        uploader.close()

    # The collector never published: every message on the broker came from the synthetic edge node.
    assert sorted(t for t, _ in spy.messages) == sorted(edge.sent)

    r = c.get(f"/lines/{lid}/live")
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["live_connected"] and b["counts"]["stopped"] == 1 and b["counts"]["running"] == 1
    ms = {m["name"]: m for m in b["machines"]}
    f = ms["Filler"]
    assert (f["state"], f["state_label"], f["reason_code"], f["reason_text"], f["source"]) == \
        ("stopped", "Stopped", "JAM", "Bottle jam at infeed", "mqtt")
    assert f["duration_seconds"] >= 29 and not f["stale"] and f["stops_today"] == 1
    (temp,) = f["parameters"]
    assert temp["name"] == "Filler temperature" and [v["value"] for v in temp["values"]] == \
        [21.0, 21.0, 22.0, 23.0, 24.0, 25.0]
    p = ms["Cap press"]
    assert p["state"] == "running" and p["parameters"][0]["last_value"] == 4.5
