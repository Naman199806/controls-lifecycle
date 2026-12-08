"""Read-only by construction, the fake drives the real client, and matching sends conflicts to review."""
from __future__ import annotations

import uuid

import pytest

from integrations.sparetech import (
    FakeSparetechServer, HttpRequest, MaterialRecord, SparetechWriteRefused, StoreItem, UrllibTransport,
    check_read_only, match, same_manufacturer,
)

V1 = "https://sync.sparetech.io/v1"


@pytest.mark.parametrize("method,url", [
    ("POST", f"{V1}/material"), ("PUT", f"{V1}/material/123"), ("POST", f"{V1}/material/123/extend"),
    ("POST", f"{V1}/creation-intents/1/confirm"), ("POST", f"{V1}/change-intents/1/reject"),
    ("POST", f"{V1}/extension-intents/1/confirm"), ("POST", f"{V1}/auth"),           # deprecated: not used
    ("GET", f"{V1}/creation-intents/1"),                                             # not needed: not allowed
    ("GET", "https://evil.example.com/v1/schema/export"), ("GET", "http://sync.sparetech.io/v1/schema/export"),
])
def test_writes_and_unlisted_requests_are_refused(method, url):
    with pytest.raises(SparetechWriteRefused):
        check_read_only(HttpRequest(method, url))
    with pytest.raises(SparetechWriteRefused):
        UrllibTransport().send(HttpRequest(method, url))


def test_token_request_with_a_body_is_refused():
    with pytest.raises(SparetechWriteRefused):
        check_read_only(HttpRequest("POST", f"{V1}/oauth/token", body=b'{"clientId":"x"}'))
    check_read_only(HttpRequest("POST", f"{V1}/oauth/token"))
    check_read_only(HttpRequest("GET", "https://sync.sandbox.sparetech.io/v1/change-intents"))


def test_fake_server_through_the_real_client_only_reads():
    server = FakeSparetechServer()
    server.add_intent("creation", {"MANU": "Siemens", "ART_NUM": "6ES7214-1AG40-0XB0"})
    server.add_intent("change", {"MANU": "Siemens", "ART_NUM": "6ES7214-1AG40-0XB0", "LIFECYCLE": "Discontinued"},
                      plant="1000")
    snap = server.client(field_map={"lifecycle": "LIFECYCLE"}).snapshot()
    [rec] = snap.records
    assert rec.lifecycle == "Discontinued" and rec.intent_kind == "change"
    assert server.tokens_issued == 1
    assert all(r.method == "GET" for r in server.sent[1:]) and server.sent[0].url.endswith("/oauth/token")
    for kind in server.intents:
        assert all(i["status"] in ("Ready", "Done") for i in server.intents[kind])      # untouched


def rec(cat="1756-EN2T", mfr="Rockwell Automation", series=None, ref=None):
    return MaterialRecord(ref=ref or f"{cat}|{mfr}", catalog_number=cat, series=series, part_number=cat,
                          manufacturer=mfr, intent_id="1")


def test_matching_rule():
    a, b, c, d = (uuid.uuid4() for _ in range(4))
    items = [StoreItem(a, "1756-en2t", "Rockwell Automation"),          # same part -> linked
             StoreItem(b, "1756-L61/A", None),                          # series differs -> review
             StoreItem(c, "6ES7214-1AG40-0XB0", "Rockwell Automation"), # manufacturer differs -> review
             StoreItem(d, None, None)]
    recs = [rec(), rec("1756-L61", series="B"), rec("6ES7214-1AG40-0XB0", "Siemens"), rec("NOT-IN-STORE")]
    got, unmatched = match(recs, items)
    by_item = {m.item_id: m for m in got}
    assert by_item[a].status == "linked" and by_item[a].reasons == ()
    assert by_item[b].status == "needs_review" and "series differs" in by_item[b].reasons[0]
    assert by_item[c].status == "needs_review" and "manufacturer differs" in by_item[c].reasons[0]
    assert d not in by_item and unmatched == 1
    assert all(m.rule == "SPARETECH-MATCH-1" for m in got)


def test_two_sparetech_records_for_one_number_go_to_review():
    item = StoreItem(uuid.uuid4(), "1756-EN2T", None)
    got, _ = match([rec(mfr="Rockwell Automation"), rec(mfr="Allen-Bradley", ref="x")], [item])
    assert [m.status for m in got] == ["needs_review", "needs_review"]


def test_same_manufacturer():
    assert same_manufacturer("Siemens", "SIEMENS AG")
    assert same_manufacturer(None, "Siemens")
    assert not same_manufacturer("Allen-Bradley", "Rockwell Automation")
