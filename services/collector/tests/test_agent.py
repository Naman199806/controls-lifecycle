import json
import shutil

import httpx
import pytest
import respx

from collector.agent import Collector
from collector.client import ApiClient
from collector.outbox import Outbox
from conftest import API, FIXTURES


def _events(cfg):
    return [json.loads(line) for line in cfg.audit_path.read_text().splitlines()]


@pytest.fixture
def collector(cfg):
    c = Collector(cfg, ApiClient(API, "k"), outbox=Outbox(":memory:"))
    yield c
    c.outbox.close()


def _stable(c, now=0):
    c.scan(now)
    return c.scan(now + c.cfg.stable_seconds)


def test_not_queued_until_stable(collector, sample):
    assert collector.scan(0) == []
    assert collector.scan(5) == []
    [sha] = collector.scan(10)
    assert collector.outbox.get(sha).state == "pending"


@respx.mock
def test_offline_then_retry_succeeds_and_source_untouched(collector, sample):
    before = (sample.read_bytes(), sample.stat().st_mtime_ns)
    route = respx.post(f"{API}/jobs/ingest").mock(side_effect=[
        httpx.ConnectError("offline"),
        httpx.Response(202, json={"job_id": "j-1", "state": "queued"}),
    ])
    [sha] = _stable(collector)
    assert collector.flush(10) == 0
    item = collector.outbox.get(sha)
    assert item.state == "pending" and item.attempts == 1
    assert collector.flush(11) == 0 and route.call_count == 1   # backoff: not due yet
    assert collector.flush(10 + 5) == 1
    assert route.call_count == 2
    assert collector.outbox.get(sha).job_id == "j-1"
    assert (sample.read_bytes(), sample.stat().st_mtime_ns) == before
    events = [e["event"] for e in _events(collector.cfg)]
    assert events == ["file_queued", "upload_retry", "uploaded"]


@respx.mock
def test_poll_done_and_failed(collector, export_dir, sample):
    other = export_dir / "b.csv"
    other.write_text("catalog_number,vendor\n1756-L83E,Rockwell Automation\n")
    respx.post(f"{API}/jobs/ingest").mock(side_effect=[
        httpx.Response(202, json={"job_id": "j-1", "state": "queued"}),
        httpx.Response(202, json={"job_id": "j-2", "state": "queued"}),
    ])
    respx.get(f"{API}/jobs/j-1").mock(return_value=httpx.Response(
        200, json={"job_id": "j-1", "state": "succeeded", "result": {"devices": [{}, {}]}}))
    respx.get(f"{API}/jobs/j-2").mock(return_value=httpx.Response(
        200, json={"job_id": "j-2", "state": "failed", "error": {"code": "PARSE_ERROR", "message": "bad"}}))
    shas = _stable(collector)
    assert len(shas) == 2
    collector.flush(10)
    collector.poll(11)
    assert sorted(i.state for i in collector.outbox.in_state("done") + collector.outbox.in_state("failed")) \
        == ["done", "failed"]
    ev = {e["event"]: e for e in _events(collector.cfg)}
    assert ev["job_succeeded"]["devices"] == 2
    assert ev["job_failed"]["code"] == "PARSE_ERROR"


def test_duplicate_content_queued_once(collector, export_dir, sample):
    shutil.copy(FIXTURES / "collector_sample.L5X", export_dir / "copy.L5X")
    assert len(_stable(collector)) == 1
    assert sorted(e["event"] for e in _events(collector.cfg)) == ["file_duplicate", "file_queued"]
    assert collector.scan(100) == []   # already hashed, nothing new


def test_oversize_and_bad_xml_skipped(tmp_path, export_dir):
    from collector.config import parse_config
    cfg = parse_config({"api_url": API, "api_key_env": "K", "folders": [str(export_dir)], "stable_seconds": 0,
                        "max_file_mb": 0.001, "state_dir": str(tmp_path / "s")}, base_dir=tmp_path)
    (export_dir / "big.csv").write_bytes(b"x" * 2000)
    (export_dir / "broken.aml").write_text("<CAEXFile><unclosed></CAEXFile>")
    (export_dir / "empty.csv").write_bytes(b"")
    c = Collector(cfg, ApiClient(API, "k"), outbox=Outbox(":memory:"))
    assert _stable(c) == []
    skipped = {e["path"].split("\\")[-1].split("/")[-1]: e["reason"] for e in _events(cfg)
               if e["event"] == "file_skipped"}
    assert set(skipped) == {"big.csv", "broken.aml", "empty.csv"}


@respx.mock
def test_rejected_is_not_retried(collector, sample):
    route = respx.post(f"{API}/jobs/ingest").mock(return_value=httpx.Response(
        415, json={"error": {"code": "UNSUPPORTED_FORMAT", "message": "nope"}}))
    [sha] = _stable(collector)
    collector.flush(10)
    collector.flush(10_000)
    assert route.call_count == 1
    assert collector.outbox.get(sha).state == "rejected"
    assert _events(collector.cfg)[-1]["event"] == "upload_rejected"


@respx.mock
def test_changed_source_is_abandoned(collector, sample):
    route = respx.post(f"{API}/jobs/ingest")
    [sha] = _stable(collector)
    sample.write_text("<changed/>")
    collector.flush(10)
    assert route.call_count == 0
    assert collector.outbox.get(sha).state == "failed"


def test_audit_lines_are_json_with_fields(collector, sample):
    _stable(collector)
    [line] = collector.cfg.audit_path.read_text().splitlines()
    e = json.loads(line)
    assert e["service"] == "collector" and e["event"] == "file_queued"
    assert len(e["sha256"]) == 64 and e["size"] == sample.stat().st_size and "ts" in e


def test_run_forever_stops(collector):
    import threading
    stop = threading.Event()
    stop.set()
    collector.run_forever(stop)
    events = [e["event"] for e in _events(collector.cfg)]
    assert events[0] == "collector_started" and events[-1] == "collector_stopped"
