"""MaintainX and Fiix clients on recorded synthetic JSON: read-only, paging, backoff, incremental cursor."""
from __future__ import annotations

import inspect
import json
import re
from pathlib import Path

import pytest

from parser.cmms import (
    CmmsAuthError, CmmsInvalidResponse, CmmsLimitError, CmmsRateLimited, CmmsRequestError, CmmsUnavailable,
    CmmsWriteRefused, FiixClient, check_base_url, HttpRequest, MaintainXClient, ReadOnlyClient, RetryPolicy, UrllibTransport,
    check_read_only, make_client,
)
from parser.cmms.testing import RecordedTransport

FIX = Path(__file__).parent / "fixtures"
MX = json.loads((FIX / "maintainx_recorded.json").read_text(encoding="utf-8"))
FX = json.loads((FIX / "fiix_recorded.json").read_text(encoding="utf-8"))
WRITE_WORDS = re.compile(r"(create|update|delete|remove|post|put|patch|write|add|insert|upsert|change|set_|"
                         r"close|complete|assign|submit|send_)", re.I)


def mx(**kw):
    t = RecordedTransport(MX, **{k: kw.pop(k) for k in ("fail", "retry_after") if k in kw})
    sleeps: list[float] = []
    return MaintainXClient("mx-secret-key", t, sleep=sleeps.append, **kw), t, sleeps


def fx(**kw):
    t = RecordedTransport(FX, **{k: kw.pop(k) for k in ("fail", "retry_after") if k in kw})
    sleeps: list[float] = []
    c = FiixClient("acme.macmms.com", "app", "access", "s3cret", t, clock=lambda: 1_700_000_000.0,
                   sleep=sleeps.append, page_size=kw.pop("page_size", 2), **kw)
    return c, t, sleeps


# ---- read-only ----------------------------------------------------------------------------

@pytest.mark.parametrize("cls", [MaintainXClient, FiixClient, ReadOnlyClient, UrllibTransport, RecordedTransport])
def test_clients_have_no_write_methods(cls):
    public = [n for n, _ in inspect.getmembers(cls, callable) if not n.startswith("__")]
    offenders = [n for n in public if WRITE_WORDS.search(n) and n not in ("send",)]
    assert offenders == [], f"{cls.__name__} exposes write-looking methods: {offenders}"


def test_every_maintainx_request_is_a_get():
    c, t, _ = mx()
    c.snapshot()
    assert t.sent and {r.method for r in t.sent} == {"GET"} and all(r.json is None for r in t.sent)


def test_every_fiix_request_is_a_find():
    c, t, _ = fx()
    c.snapshot()
    assert t.sent and {(r.method, r.json["_maCn"]) for r in t.sent} == {("POST", "FindRequest")}


@pytest.mark.parametrize("req", [
    HttpRequest("POST", "https://x/api/", json={"_maCn": "AddRequest", "className": "WorkOrder"}),
    HttpRequest("POST", "https://x/api/", json={"_maCn": "ChangeRequest"}),
    HttpRequest("POST", "https://x/api/", json={"_maCn": "RemoveRequest"}),
    HttpRequest("POST", "https://x/api/", json={"_maCn": "BatchRequest"}),
    HttpRequest("POST", "https://x/workorders", json={"title": "new"}),
    HttpRequest("GET", "https://x/workorders", json={"title": "smuggled body"}),
    HttpRequest("PUT", "https://x/workorders/1"),        # type: ignore[arg-type]
    HttpRequest("DELETE", "https://x/workorders/1"),     # type: ignore[arg-type]
])
def test_anything_that_could_write_is_refused_before_sending(req):
    with pytest.raises(CmmsWriteRefused) as e:
        check_read_only(req)
    assert e.value.code == "PARSER_CMMS_WRITE_REFUSED"
    t = RecordedTransport(MX)
    with pytest.raises(CmmsWriteRefused):
        t.send(req)
    assert t.sent == []
    with pytest.raises(CmmsWriteRefused):
        UrllibTransport().send(req)                     # refused before any socket is opened


def test_real_transport_refuses_plain_http():
    with pytest.raises(CmmsWriteRefused):
        UrllibTransport().send(HttpRequest("GET", "http://api.example.invalid/v1/assets"))


def test_key_never_appears_in_repr_or_errors():
    c, t, _ = mx(fail=[401])
    assert "mx-secret-key" not in repr(c) and "mx-secret-key" not in repr(t.sent)
    with pytest.raises(CmmsAuthError) as e:
        c.list_assets()
    assert "mx-secret-key" not in str(e.value) and "mx-secret-key" not in json.dumps(e.value.details)
    f, ft, _ = fx(fail=[403])
    assert "s3cret" not in repr(f)
    with pytest.raises(CmmsAuthError):
        f.list_assets()
    assert "s3cret" not in repr(ft.sent)


# ---- paging, cursor -----------------------------------------------------------------------

def test_maintainx_pages_through_next_cursor_and_sends_bearer_key():
    c, t, _ = mx()
    assets = c.list_assets()
    assert [a["id"] for a in assets] == [9001, 9002, 9003, None]
    asset_calls = [r for r in t.sent if r.url.endswith("/assets")]
    assert [r.params.get("cursor") for r in asset_calls] == [None, "assets-p2"]
    assert all(r.headers["Authorization"] == "Bearer mx-secret-key" for r in t.sent)
    assert all("x-organization-id" not in r.headers for r in t.sent)      # single-organization key: none
    assert asset_calls[0].url == "https://api.getmaintainx.com/v1/assets" and asset_calls[0].params["limit"] == "100"
    # manufacturer, model, asset types and custom fields are only returned when expanded (OpenAPI, 2026-12-10)
    assert asset_calls[0].params["expand"] == ["manufacturer", "model", "asset_types", "extra_fields"]


def test_maintainx_snapshot_reads_everything_and_sets_cursor():
    c, _, _ = mx()
    s = c.snapshot()
    assert s.counts() == {"assets": 4, "locations": 2, "parts": 2, "work_orders": 4}
    assert s.cursor["work_orders"] == "2026-11-27T06:00:00+00:00"
    assert s.cursor["assets"] == "2026-11-22T10:00:00+00:00"
    assert s.requests == 6                          # + /assetcriticalities
    assert [c["label"] for c in s.extra["criticalities"]] == ["High", "Normal"]


def test_maintainx_incremental_sends_updated_since_and_filters_locally():
    c, t, _ = mx()
    s = c.snapshot(since={"work_orders": "2026-11-25T06:00:00+00:00", "assets": "2026-11-21T00:00:00Z"})
    wo_call = [r for r in t.sent if r.url.endswith("/workorders")][0]
    assert wo_call.params["updatedAt[gte]"] == "2026-11-25T06:00:00.000Z"
    assert "updatedAtFrom" not in wo_call.params
    assert wo_call.params["expand"] == ["categories", "parts", "asset", "extra_fields"]
    # The recording ignores the filter (as a server might): the client filters again.
    assert [w["id"] for w in s.work_orders] == [30002, 30003, 30004]
    assert len(s.assets) == 4                       # reference data is read in full
    assert s.since["assets"] == "2026-11-21T00:00:00Z"


def test_cursor_never_goes_backwards():
    c, _, _ = mx()
    s = c.snapshot(since={"work_orders": "2027-01-01T00:00:00+00:00"})
    assert s.work_orders == [] and s.cursor["work_orders"] == "2027-01-01T00:00:00+00:00"


def test_fiix_pages_by_start_index_and_signs_requests():
    c, t, _ = fx()
    everything, complete = c.read_pages("Asset")
    assert [a["id"] for a in everything] == [11, 15, 12, 13, 14, 16, 17] and complete
    # Fiix's FindRequest pages with startIndex (FindRequest.java); a short page ends the read.
    assert [r.json["startIndex"] for r in t.sent] == [0, 2, 4, 6]
    assert all("startObjectIndex" not in r.json for r in t.sent)
    r = t.sent[0]
    assert r.url == "https://acme.macmms.com/api/" and r.params["appKey"] == "app" and r.params["accessKey"] == "access"
    assert list(r.params) == ["action", "service", "accessKey", "appKey", "timestamp", "signatureVersion",
                              "signatureMethod"]                    # the official client's order
    assert r.params["action"] == "FindRequest" and r.params["timestamp"] == "1700000000000"
    assert r.headers["Content-Type"] == "text/plain"
    assert r.json["className"] == "Asset" and "strCode" in r.json["fields"] and "intKind" in r.json["fields"]


def test_fiix_signature_is_hmac_of_the_uri_actually_sent():
    import hashlib
    import hmac
    import urllib.parse

    c, t, _ = fx()
    c.read_pages("MaintenanceType")
    r = t.sent[0]
    sent_uri = r.url + "?" + urllib.parse.urlencode(dict(r.params), doseq=True)   # what UrllibTransport sends
    want = hmac.new(b"s3cret", sent_uri.split("://", 1)[1].encode(), hashlib.sha256).hexdigest()
    assert r.headers["Authorization"] == want and re.fullmatch(r"[0-9a-f]{64}", want)


def test_fiix_snapshot_splits_places_parts_and_machines_and_joins_work_orders():
    c, t, _ = fx()
    s = c.snapshot(since={"work_orders": "2026-11-01T00:00:00Z"})
    assert [x["strName"] for x in s.locations] == ["Packaging hall", "Line 1"]
    assert [a["strCode"] for a in s.assets] == ["FX-100", "FX-101", ""]          # the tool (intKind 3) is not a machine
    assert [p["strCode"] for p in s.parts] == ["1769-PA4"]                         # parts are assets with intKind 4
    assert "Part" not in {r.json["className"] for r in t.sent}                     # there is no Part class
    assert len(s.work_orders) == 2 and len(s.extra["work_order_assets"]) == 2
    wo = [r for r in t.sent if r.json["className"] == "WorkOrder"][0]
    assert wo.json["filters"] == [{"ql": "intUpdated >= ?", "parameters": [1793491200000]}]
    assert s.cursor["work_orders"] == "2026-11-25T06:00:00+00:00"


def test_fiix_skips_joins_when_no_work_order_changed():
    c, t, _ = fx()
    s = c.snapshot(since={"work_orders": "2027-01-01T00:00:00Z"})
    assert s.work_orders == [] and "work_order_assets" not in s.extra
    assert "WorkOrderAsset" not in {r.json["className"] for r in t.sent}


class _FiixError:
    """Fiix answers errors as HTTP 200 with an `error` object (API reference, error responses)."""

    def __init__(self, errors):
        self.errors = list(errors)
        self.sent = []

    def send(self, request):
        from parser.cmms import HttpResponse
        check_read_only(request)
        self.sent.append(request)
        if self.errors:
            return HttpResponse(200, {}, {"_maCn": "FindResponse", "error": self.errors.pop(0)})
        return HttpResponse(200, {}, {"_maCn": "FindResponse", "objects": [], "totalObjects": 0})


def _fiix_with(errors, **kw):
    t = _FiixError(errors)
    sleeps: list[float] = []
    return FiixClient("acme.macmms.com", "app", "access", "s3cret", t, sleep=sleeps.append, **kw), t, sleeps


def test_fiix_error_inside_a_200_is_not_read_as_empty():
    c, _, _ = _fiix_with([{"leg": "SERVER_REQUEST_PROCESS", "code": 32, "message": "Invalid signature for appKey"}])
    with pytest.raises(CmmsAuthError) as e:
        c.list_assets()
    assert "Invalid signature" not in str(e.value) and e.value.details == {"fiix_code": 32}
    c, _, _ = _fiix_with([{"code": 7, "message": "Unknown class"}])
    with pytest.raises(CmmsRequestError):
        c.list_assets()


def test_fiix_throttle_waits_the_advised_time_then_retries():
    throttled = {"code": 1100, "message": "throttled", "object": {"P_CLIENT_AUTO_RETRY_WAIT_ADVISORY_MS": 2500}}
    c, t, sleeps = _fiix_with([throttled, throttled])
    assert c.list_assets() == [] and sleeps == [2.5, 2.5] and len(t.sent) == 3
    c, _, _ = _fiix_with([throttled] * 9, retry=RetryPolicy(max_retries=2))
    with pytest.raises(CmmsRateLimited):
        c.list_assets()


def test_maintainx_multi_org_key_sends_the_organization_header():
    c = make_client("maintainx", " k ", {"organization_id": "4242"}, transport=RecordedTransport(MX))
    c.list_locations()
    assert c._transport.sent[0].headers["x-organization-id"] == "4242"
    assert c._transport.sent[0].headers["Authorization"] == "Bearer k"
    with pytest.raises(CmmsRequestError):
        make_client("maintainx", "k", {"organization_id": "acme"})
    with pytest.raises(CmmsRequestError):
        make_client("fiix", "a:b:c", {"base_url": "acme.macmms.com", "organization_id": "1"})


class _Once:
    def __init__(self, status, body, headers=None):
        self.status, self.body, self.headers, self.sent = status, body, headers or {}, []

    def send(self, request):
        from parser.cmms import HttpResponse
        self.sent.append(request)
        if len(self.sent) == 1:
            return HttpResponse(self.status, self.headers, self.body)
        return HttpResponse(200, {}, {"locations": [], "nextCursor": None})


def test_maintainx_missing_organization_is_named():
    c = MaintainXClient("k", _Once(400, {"error": "Missing x-organization-id header."}))
    with pytest.raises(CmmsRequestError) as e:
        c.list_locations()
    assert e.value.details == {"status": 400, "reason": "needs_organization"}


def test_maintainx_429_honours_x_rate_limit_reset():
    sleeps: list[float] = []
    t = _Once(429, {}, {"X-Rate-Limit-Limit": "100", "X-Rate-Limit-Remaining": "0", "X-Rate-Limit-Reset": "12"})
    MaintainXClient("k", t, sleep=sleeps.append).list_locations()
    assert sleeps == [12.0]


def test_maintainx_without_criticality_access_still_syncs():
    rec = {k: v for k, v in MX.items() if k != "/assetcriticalities"}
    s = MaintainXClient("k", RecordedTransport(rec)).snapshot()
    assert s.extra["criticalities"] == [] and s.counts()["assets"] == 4


# ---- backoff, errors ----------------------------------------------------------------------

def test_rate_limit_honours_retry_after_then_succeeds():
    c, t, sleeps = mx(fail=[429, 429], retry_after="7")
    assert len(c.list_locations()) == 2
    assert sleeps == [7.0, 7.0] and len(t.sent) == 3


def test_server_errors_back_off_exponentially():
    c, _, sleeps = mx(fail=[503, 500, 502], retry=RetryPolicy(base_s=0.5))
    c.list_locations()
    assert sleeps == [0.5, 1.0, 2.0]


def test_retries_are_bounded():
    c, t, sleeps = mx(fail=[429] * 10, retry=RetryPolicy(max_retries=3))
    with pytest.raises(CmmsRateLimited) as e:
        c.list_locations()
    assert e.value.retryable and len(t.sent) == 4 and len(sleeps) == 3
    c, *_ = mx(fail=[500] * 10, retry=RetryPolicy(max_retries=2))
    with pytest.raises(CmmsUnavailable):
        c.list_locations()


def test_retry_after_is_capped():
    assert RetryPolicy(max_retry_after_s=60).delay(0, "86400") == 60
    assert RetryPolicy(base_s=1, cap_s=10).delay(8) == 10
    assert RetryPolicy().delay(1, "not-a-number") == 2


def test_other_client_errors_are_not_retried():
    c, t, sleeps = mx(fail=[404])
    with pytest.raises(CmmsRequestError):
        c.list_locations()
    assert len(t.sent) == 1 and sleeps == []


class _Dead:
    def __init__(self):
        self.calls = 0

    def send(self, request):
        self.calls += 1
        raise CmmsUnavailable("down")


def test_connection_failures_retry_then_raise():
    t = _Dead()
    c = MaintainXClient("k", t, sleep=lambda s: None, retry=RetryPolicy(max_retries=2))
    with pytest.raises(CmmsUnavailable):
        c.list_assets()
    assert t.calls == 3


def test_wrong_shapes_are_invalid_responses():
    c = MaintainXClient("k", RecordedTransport({"/assets": [{"assets": "nope", "nextCursor": None}]}))
    with pytest.raises(CmmsInvalidResponse):
        c.list_assets()
    c = MaintainXClient("k", RecordedTransport({"/assets": [["not", "an", "object"]]}))
    with pytest.raises(CmmsInvalidResponse):
        c.list_assets()


def test_page_and_item_limits():
    pages = [{"assets": [{"id": i}], "nextCursor": f"c{i}"} for i in range(5)]
    pages[-1]["nextCursor"] = None
    c = MaintainXClient("k", RecordedTransport({"/assets": pages}), max_pages=3)
    with pytest.raises(CmmsLimitError) as e:
        c.list_assets()
    assert e.value.details["max_pages"] == 3
    c = MaintainXClient("k", RecordedTransport({"/assets": pages}), max_items=2)
    with pytest.raises(CmmsLimitError):
        c.list_assets()


def test_repeated_cursor_stops_paging():
    loop = [{"assets": [{"id": 1}], "nextCursor": "same"}, {"assets": [{"id": 2}], "nextCursor": "same"}]
    assert [a["id"] for a in MaintainXClient("k", RecordedTransport({"/assets": loop})).list_assets()] == [1, 2]


# ---- factory ------------------------------------------------------------------------------

def test_make_client():
    assert isinstance(make_client("maintainx", "k"), MaintainXClient)
    f = make_client("fiix", "a:b:c", {"base_url": "https://acme.macmms.com"})
    assert isinstance(f, FiixClient) and f.base_url == "https://acme.macmms.com/api/"
    with pytest.raises(CmmsAuthError):
        make_client("fiix", "only-one-part", {"base_url": "acme.macmms.com"})
    assert make_client("fiix", "a:b:c", {"base_url": "acme.macmms.com/api/"}).base_url == "https://acme.macmms.com/api/"
    with pytest.raises(CmmsRequestError):
        make_client("fiix", "a:b:c", {})
    with pytest.raises(CmmsRequestError):
        make_client("maximo", "k")


@pytest.mark.parametrize("kind,url", [
    ("maintainx", "https://evil.example.com/v1"),
    ("fiix", "https://acme.macmms.com.evil.example"),
    ("fiix", "http://acme.macmms.com"),
    ("fiix", "https://user@acme.macmms.com"),
    ("fiix", "https://acme.macmms.com:8443"),
    ("fiix", "https://acme.macmms.com/elsewhere"),
    ("fiix", "https://169.254.169.254"),
])
def test_keys_are_only_ever_sent_to_the_vendor(kind, url):
    with pytest.raises(CmmsRequestError):
        check_base_url(kind, url)
    with pytest.raises(CmmsRequestError):
        make_client(kind, "a:b:c", {"base_url": url})


def test_allowed_addresses():
    assert check_base_url("maintainx", None) is None
    assert check_base_url("maintainx", "https://api.getmaintainx.com/v1/") is None
    assert check_base_url("fiix", "ACME.macmms.com") == "https://acme.macmms.com"
