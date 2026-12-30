"""Connection check (scripts/cmms_check.py, Settings > Test connection): read-only, counts and field names
only, a clear reason for each failure. Synthetic recordings; no network."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from parser.cmms import (
    CmmsUnavailable, FiixClient, HttpResponse, MaintainXClient, RetryPolicy, check_read_only, explain, format_report,
    run_check,
)
from parser.cmms.testing import RecordedTransport

FIX = Path(__file__).parent / "fixtures"
MX = json.loads((FIX / "maintainx_recorded.json").read_text(encoding="utf-8"))
FX = json.loads((FIX / "fiix_recorded.json").read_text(encoding="utf-8"))
KEY = "mx-check-key-0123456789"
VALUES = ("Case packer", "BP-1", "Bosch", "1769-PA4", "Packaging hall", "Allen-Bradley", "2017", "PWR")


def _mx(transport, **kw):
    return MaintainXClient(KEY, transport, sleep=lambda s: None, retry=RetryPolicy(max_retries=1), **kw)


def test_maintainx_check_counts_and_names_fields_only():
    t = RecordedTransport(MX)
    rep = run_check(_mx(t))
    assert rep.ok and rep.mapping_ok and rep.reason is None
    counts = {r.resource: r.count for r in rep.resources}
    assert counts == {"locations": 2, "assets": 4, "parts": 2, "work_orders": 4, "criticalities": 2}
    assets = next(r for r in rep.resources if r.resource == "assets")
    assert "manufacturer" in assets.fields and "criticalityId" in assets.fields and "extraFields" in assets.fields
    assert assets.missing_required == [] and "criticality" in assets.found
    doc = {k: v for k, v in rep.to_dict().items() if k != "checked_at"}      # its microseconds can spell "2017"
    text = format_report(rep) + json.dumps(doc)
    assert KEY not in text
    for v in VALUES:
        assert v not in text, f"a value leaked into the report: {v}"
    assert "assets: 4" in text and "RESULT: connection works; mapping covers every needed field" in text
    assert {r.method for r in t.sent} == {"GET"} and all(r.json is None for r in t.sent)


def test_check_reads_a_bounded_number_of_pages():
    rep = run_check(_mx(RecordedTransport(MX)), pages=1)
    assets = next(r for r in rep.resources if r.resource == "assets")
    assert (assets.count, assets.complete) == (2, False)
    assert "2+ (more pages not read)" in format_report(rep)


def test_missing_needed_field_is_reported():
    rec = json.loads(json.dumps(MX))
    for page in rec["/workorders"]:
        for w in page["workOrders"]:
            w.pop("createdAt", None)
    rep = run_check(_mx(RecordedTransport(rec)))
    wo = next(r for r in rep.resources if r.resource == "work_orders")
    assert rep.ok and not rep.mapping_ok and wo.missing_required == ["opened"]
    assert "opened (needed)" in format_report(rep)


def test_fiix_check_splits_assets_and_only_sends_find_requests():
    t = RecordedTransport(FX)
    c = FiixClient("acme.macmms.com", "app", "access", "s3cret-key", t, page_size=100)
    rep = run_check(c)
    counts = {r.resource: r.count for r in rep.resources}
    assert counts == {"locations": 2, "assets": 3, "parts": 1, "asset_categories": 2, "work_orders": 2,
                      "work_order_assets": 2, "maintenance_types": 2}
    assert rep.ok and rep.mapping_ok
    assert {(r.method, r.json["_maCn"]) for r in t.sent} == {("POST", "FindRequest")}
    for r in t.sent:
        check_read_only(r)
    assert "s3cret-key" not in format_report(rep) and "s3cret-key" not in json.dumps(rep.to_dict())


class _Status:
    def __init__(self, status, body=None, headers=None):
        self.status, self.body, self.headers, self.sent = status, body, headers or {}, []

    def send(self, request):
        check_read_only(request)
        self.sent.append(request)
        return HttpResponse(self.status, self.headers, self.body)


class _Dns:
    def send(self, request):
        raise CmmsUnavailable("CMMS not reachable: URLError", details={"reason": "dns"})


@pytest.mark.parametrize("transport,reason,words", [
    (_Status(401, {"message": "Invalid token"}), "wrong_key", "Settings > Integrations > API Keys"),
    (_Status(403, {}), "no_permission", "Administrator"),
    (_Status(429, {}), "rate_limited", "Wait a minute"),
    (_Status(400, {"error": "Missing x-organization-id header."}), "needs_organization", "organization id"),
    (_Status(404, {}), "wrong_address", "api.getmaintainx.com"),
    (_Status(503, {}), "unavailable", "reach"),
    (_Status(200, "<html>login</html>"), "unexpected_response", "shape"),
    (_Dns(), "wrong_address", "Leave the address empty"),
])
def test_each_failure_has_a_reason_and_a_fix(transport, reason, words):
    rep = run_check(_mx(transport))
    assert not rep.ok and rep.reason == reason and words in rep.message
    assert rep.resources == [] and KEY not in format_report(rep)
    assert format_report(rep).startswith("MaintainX connection check") and f"FAILED: {reason}" in format_report(rep)


def test_fiix_failures_point_at_the_fiix_fix():
    c = FiixClient("acme.macmms.com", "a", "b", "c",
                   _Status(200, {"error": {"code": 32, "message": "Authentication failed: bad signature"}}))
    rep = run_check(c)
    assert rep.reason == "wrong_key" and "appKey:accessKey:secretKey" in rep.message
    assert "bad signature" not in rep.message                       # the vendor's text is never repeated
    rep = run_check(FiixClient("nope.macmms.com", "a", "b", "c", _Dns(), sleep=lambda s: None,
                               retry=RetryPolicy(max_retries=0)))
    assert rep.reason == "wrong_address" and "https://acme.macmms.com" in rep.message


def test_explain_wrong_fiix_address_from_the_url_check():
    from parser.cmms import CmmsRequestError

    reason, message, status = explain(CmmsRequestError("x", details={"field": "base_url"}), "fiix")
    assert reason == "wrong_address" and status is None and "macmms.com" in message
