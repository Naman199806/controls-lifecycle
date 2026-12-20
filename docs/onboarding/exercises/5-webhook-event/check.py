import hashlib
import hmac
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common import load  # noqa: E402

m = load(__file__)
STOP = {"machine_id": "m1", "started_at": "2026-03-10T06:00:00Z", "ended_at": "2026-03-10T06:12:00Z", "reason_code": "F12"}


def test_stop_closed_is_a_known_event():
    assert "stop.closed" in m.EVENTS


def test_a_stop_closed_event_carries_exactly_its_fields_and_a_valid_signature():
    out = m.build_event("stop.closed", {**STOP, "internal_note": "never sent"}, "s3cret")
    body = json.loads(out["body"])
    assert body == {"event": "stop.closed", "data": STOP}
    want = hmac.new(b"s3cret", out["body"].encode(), hashlib.sha256).hexdigest()
    assert out["signature"] == f"sha256={want}"


def test_a_missing_field_is_refused_by_name():
    with pytest.raises(m.BadPayload, match="reason_code"):
        m.build_event("stop.closed", {k: v for k, v in STOP.items() if k != "reason_code"}, "s")


def test_an_unknown_event_is_refused():
    with pytest.raises(m.UnknownEvent):
        m.build_event("stop.deleted", STOP, "s")


def test_the_old_events_still_work():
    assert m.build_event("alert.raised", {"alert_id": "a", "machine_id": "m", "severity": "high"}, "s")["signature"].startswith("sha256=")
