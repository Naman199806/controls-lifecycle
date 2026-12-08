"""The real SPARETECH client against recorded payloads written from the published Sync API docs."""
from __future__ import annotations

import base64
from datetime import datetime, timezone
from pathlib import Path

import pytest

from integrations.sparetech import (
    SparetechAuthError, SparetechClient, SparetechInvalidResponse, SparetechLimitError, SparetechRateLimited,
    SparetechRequestError, check_field_map, check_plants, split_credentials,
)
from integrations.sparetech.testing import RecordedTransport

REC = Path(__file__).resolve().parent / "fixtures" / "sparetech_recorded.json"
FMAP = {"classification": "ECLASS", "lifecycle": "LIFECYCLE"}


def client(t, **kw) -> SparetechClient:
    return SparetechClient("cid", "csecret", transport=t, sleep=lambda _s: None, **kw)


def test_one_token_basic_auth_then_bearer_reads():
    t = RecordedTransport(REC)
    c = client(t)
    assert c.schema_export() == ["MANU", "ART_NUM", "TYP", "DESC", "ECLASS", "LIFECYCLE"]
    c.snapshot()
    token_reqs = [r for r in t.sent if r.method == "POST"]
    assert len(token_reqs) == 1                                            # tokens are rationed per day
    assert token_reqs[0].url == "https://sync.sparetech.io/v1/oauth/token" and token_reqs[0].body is None
    assert token_reqs[0].headers["Authorization"] == "Basic " + base64.b64encode(b"cid:csecret").decode()
    gets = [r for r in t.sent if r.method == "GET"]
    assert gets and all(r.headers["Authorization"] == "Bearer eyJz93a.synthetic.k4laUWw" for r in gets)


def test_snapshot_reads_every_intent_kind_and_folds_records():
    t = RecordedTransport(REC)
    snap = client(t, field_map=FMAP).snapshot()
    assert snap.intents_read == {"creation": 3, "extension": 1, "change": 1}
    assert snap.skipped == 1 and snap.cursor == "2026-12-04"
    recs = {r.ref: r for r in snap.records}
    assert set(recs) == {"6ES7214-1AG40-0XB0|siemens", "1756-L61|rockwellautomation", "1756-EN2T|allenbradley"}
    s7 = recs["6ES7214-1AG40-0XB0|siemens"]                     # creation then change: the change wins
    assert (s7.intent_kind, s7.intent_id, s7.material_number, s7.plant) == ("change", "904136", "79850030905", "1000")
    assert s7.lifecycle == "Phase-out announced" and s7.classification == "27-24-22-07"
    assert s7.created_at == datetime(2026, 12, 4, 10, 0, tzinfo=timezone.utc)
    assert s7.citation == "SPARETECH Sync API, change intent 904136 (2026-12-04)"
    assert recs["1756-L61|rockwellautomation"].series == "B"
    change = next(r for r in t.sent if r.url.endswith("/change-intents"))
    assert change.params == {"limit": "99", "page": "0", "changes.only": "false"}
    pages = [r.params["page"] for r in t.sent if r.url.endswith("/creation-intents")]
    assert pages == ["0", "1"]


def test_incremental_since_and_plant_scope():
    t = RecordedTransport(REC)
    snap = client(t, plants=["2000"]).snapshot(since="2026-12-01T05:00:00Z")
    assert all(r.params.get("created.gt") == "2026-12-01" for r in t.sent if r.method == "GET")
    assert "6ES7214-1AG40-0XB0|siemens" in {r.ref for r in snap.records}   # the creation intent has no plant
    assert all(r.plant in (None, "2000") for r in snap.records)            # the plant-1000 change was left out


def test_no_lifecycle_unless_mapped():
    snap = client(RecordedTransport(REC)).snapshot()
    assert all(r.lifecycle is None and r.classification is None for r in snap.records)


def test_auth_errors_and_retries():
    with pytest.raises(SparetechAuthError) as e:
        client(RecordedTransport(REC, fail=[403])).snapshot()
    assert "quota" in str(e.value) and "csecret" not in str(e.value)
    slept: list[float] = []
    c = SparetechClient("cid", "csecret", transport=RecordedTransport(REC, fail=[429], retry_after="3"), sleep=slept.append)
    c.schema_export()
    assert slept == [3.0]
    with pytest.raises(SparetechRateLimited):
        client(RecordedTransport(REC, fail=[429] * 9)).schema_export()


def test_bad_answers_and_limits():
    with pytest.raises(SparetechInvalidResponse):
        client(RecordedTransport({"/oauth/token": {"nope": 1}})).schema_export()
    with pytest.raises(SparetechInvalidResponse):
        client(RecordedTransport({**_rec(), "/schema/export": {"a": 1}})).schema_export()
    loop = {**_rec(), "/creation-intents": [{"hasMore": True, "totalCount": 9, "limit": 99, "page": 0,
                                             "creationIntents": [{"id": "1", "metadata": {}}]}] * 5}
    with pytest.raises(SparetechLimitError):
        client(RecordedTransport(loop), max_pages=3).intents("creation")


def _rec():
    import json
    return json.loads(REC.read_text(encoding="utf-8"))


def test_settings_validation_and_repr():
    assert split_credentials(" a : b ") == ("a", "b")
    for bad in ("", "nocolon", ":x", "x:"):
        with pytest.raises(SparetechAuthError):
            split_credentials(bad)
    with pytest.raises(SparetechRequestError):
        SparetechClient("a", "b", environment="staging")
    assert "csecret" not in repr(SparetechClient("cid", "csecret", environment="sandbox"))
    assert SparetechClient("a", "b", environment="sandbox").base == "https://sync.sandbox.sparetech.io/v1"
    with pytest.raises(SparetechRequestError):
        check_field_map({"price": "NETPR"})
    with pytest.raises(SparetechRequestError):
        check_field_map({"part_number": ""})
    assert check_field_map({"lifecycle": "LIFE"})["lifecycle"] == "LIFE"
    assert check_plants("1000; 2000,1000") == ["1000", "2000"]
