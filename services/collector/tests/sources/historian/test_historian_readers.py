"""PI, Canary, Influx and Ignition history readers against recorded synthetic answers. GET only (Influx: the query API only)."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from collector.sql.allowlist import AllowList
from collector.sql.source import SqlSource, sqlite_readonly
from collector.sources import ReadOnlyHttp, SourceUnavailable
from collector.sources.historian import (CanaryHistory, FluxNotReadOnly, IgnitionGatewayHistory, IgnitionSqlHistory, InfluxHistory,
                                         InfluxReadOnlyHttp, InfluxSource, PiHistory, assert_read_only_flux, ignition_allow_list)
from collector.sources.historian.influx import flux_string, history_flux, parse_annotated_csv
from collector.sources.http import ReadOnlyViolation

UTC = timezone.utc
A = datetime(2026, 3, 10, 6, 0, tzinfo=UTC)
B = A + timedelta(hours=1)


def mock(handler, cls=ReadOnlyHttp, base="https://hist.synth.test/x", **kw):
    seen = []

    def h(r: httpx.Request):
        seen.append((r.method, r.url.path, dict(r.url.params)))
        return handler(r)
    return cls(base, transport=httpx.MockTransport(h), **kw), seen


# ---- PI ----------------------------------------------------------------------------------------------------------

def test_pi_history_page_and_tags():
    def h(r):
        if r.url.path.endswith("/dataservers"):
            return httpx.Response(200, json={"Items": [{"WebId": "DS", "Name": "SYN"}]})
        if r.url.path.endswith("/dataservers/DS/points"):
            return httpx.Response(200, json={"Items": [{"WebId": "P1", "Name": "Filler.State", "Path": "\\\\SYN\\Filler.State",
                                                        "Descriptor": "Run state", "EngineeringUnits": "", "PointType": "Int32"}]})
        assert r.url.path.endswith("/streams/P1/recorded")
        return httpx.Response(200, json={"Items": [
            {"Timestamp": "2026-03-10T06:10:00Z", "Value": 1, "Good": True},
            {"Timestamp": "2026-03-10T06:20:00Z", "Value": "bad", "Good": False},
            {"Timestamp": "2026-03-10T08:00:00Z", "Value": 3, "Good": True}]})   # outside the page: ignored
    http, seen = mock(h)
    pi = PiHistory(http)
    (tag,) = pi.tags()
    assert (tag.address, tag.name, tag.description, tag.data_type) == ("\\\\SYN\\Filler.State", "Filler.State", "Run state", "Int32")
    got = pi.read_page(tag.address, A, B, 100)
    assert [(v.ts.minute, v.good) for v in got] == [(10, True), (20, False)]
    rec = [q for _m, p, q in seen if p.endswith("/recorded")][0]
    assert rec["maxCount"] == "100" and rec["boundaryType"] == "Inside" and rec["endTime"].startswith("2026-03-10T07:00")
    assert {m for m, _p, _q in seen} == {"GET"}


def test_pi_refuses_a_write_at_the_transport():
    http, _ = mock(lambda r: httpx.Response(200, json={}))
    with pytest.raises(ReadOnlyViolation):
        http._c.post("/streams/x/value", json={"Value": 1})


# ---- Canary ------------------------------------------------------------------------------------------------------

def test_canary_history_page_sorted_and_quality_checked():
    def h(r):
        if r.url.path.endswith("/browseTags"):
            return httpx.Response(200, json={"tags": ["Plant.Line1.Filler.State"]})
        return httpx.Response(200, json={"data": {"Plant.Line1.Filler.State": [
            {"t": "2026-03-10T06:30:00Z", "v": 3, "q": 192}, {"t": "2026-03-10T06:10:00Z", "v": 1, "q": 192},
            {"t": "2026-03-10T06:20:00Z", "v": 9, "q": 0}]}})
    http, seen = mock(h)
    c = CanaryHistory(http, api_token="tok")
    assert [t.address for t in c.tags()] == ["Plant.Line1.Filler.State"]
    got = c.read_page("Plant.Line1.Filler.State", A, B, 2)
    assert [(v.ts.minute, v.good) for v in got] == [(10, True), (20, False)]
    q = [q for _m, p, q in seen if p.endswith("/getTagData")][0]
    assert q["maxSize"] == "2" and q["apiToken"] == "tok" and {m for m, _p, _q in seen} == {"GET"}


# ---- InfluxDB v2 -------------------------------------------------------------------------------------------------

CSV = ("#datatype,string,long,dateTime:RFC3339,long,string,string\r\n#group,false,false,false,false,true,true\r\n"
       "#default,_result,,,,,\r\n,result,table,_time,_value,_field,_measurement\r\n"
       ",,0,2026-03-10T06:10:00Z,1,State,Filler\r\n,,0,2026-03-10T06:20:00Z,3,State,Filler\r\n\r\n")


def influx(handler=None, **kw):
    return mock(handler or (lambda r: httpx.Response(200, text=CSV)), InfluxReadOnlyHttp, org="o", token="t", **kw)


def test_influx_history_page_builds_a_read_only_query_and_types_the_values():
    http, seen = influx()
    h = InfluxHistory(http, bucket="plant")
    got = h.read_page("Filler/State", A, B, 500)
    assert [(v.value, v.ts.minute) for v in got] == [(1, 10), (3, 20)] and isinstance(got[0].value, int)
    (m, path, params) = seen[0]
    assert (m, path, params) == ("POST", "/x/api/v2/query", {"org": "o"})


def test_influx_query_text_is_checked_before_it_is_sent():
    sent = []
    http, _ = influx(lambda r: sent.append(r) or httpx.Response(200, text=CSV))
    for bad in ('from(bucket: "b") |> range(start: -1h) |> to(bucket: "b2")', 'import "sql"\nfrom(bucket: "b")',
                'from(bucket: "b") |> range(start: -1h) |> http.post(url: "x")', 'buckets()'):
        with pytest.raises(FluxNotReadOnly):
            http.run_flux(bad)
    assert sent == []


def test_influx_flux_names_that_look_like_functions_are_just_data():
    flux = history_flux("my to(bucket)", "Fill\"er/State", A, B, 10)
    assert assert_read_only_flux(flux) == flux and r'\"' in flux
    assert flux_string("${x}") == '"\\${x}"'


def test_influx_transport_allows_only_the_query_post():
    http, _ = influx()
    for method, path in (("POST", "/api/v2/write"), ("DELETE", "/api/v2/delete"), ("PUT", "/api/v2/buckets"), ("POST", "/api/v2/buckets")):
        with pytest.raises(ReadOnlyViolation):
            http._c.send(http._c.build_request(method, path))


def test_influx_errors_become_source_unavailable():
    http, _ = influx(lambda r: httpx.Response(401, json={"code": "unauthorized"}))
    with pytest.raises(SourceUnavailable):
        http.run_flux(history_flux("b", "m/f", A, B, 1))
    err = ",result,table\r\n".replace(",result,table", ",error,reference") + ",bucket not found,404\r\n\r\n"
    with pytest.raises(SourceUnavailable):
        parse_annotated_csv("#datatype,string,string\r\n" + err)


def test_influx_csv_types_and_tables():
    text = ("#datatype,string,long,dateTime:RFC3339,double,boolean,string\r\n,result,table,_time,_value,ok,_field\r\n"
            ",,0,2026-03-10T06:10:00Z,1.5,true,a\r\n,,0,2026-03-10T06:11:00Z,,false,a\r\n\r\n"
            "#datatype,string,long,dateTime:RFC3339,string\r\n,result,table,_time,_value\r\n,,1,2026-03-10T06:12:00Z,hello\r\n")
    rows = parse_annotated_csv(text)
    assert [r["_value"] for r in rows] == [1.5, None, "hello"] and rows[0]["ok"] is True


def test_influx_tag_list_and_live_source_polls_new_points():
    tags_csv = ("#datatype,string,long,string,string,long\r\n,result,table,_measurement,_field,_value\r\n"
                ",,0,Filler,State,1\r\n,,1,Filler,GoodCount,0\r\n\r\n")

    def h(r):
        if r.url.path.endswith("/health"):
            return httpx.Response(200, json={"status": "pass"})
        return httpx.Response(200, text=tags_csv if "first()" in json.loads(r.content)["query"] else CSV)
    http, seen = influx(h)
    src = InfluxSource(http, bucket="plant")
    import asyncio
    run = lambda c: asyncio.run(asyncio.wait_for(c, 10))  # noqa: E731
    run(src.connect())
    nodes = run(src.browse())
    assert [(n.address, n.name) for n in nodes] == [("Filler/GoodCount", "Filler.GoodCount"), ("Filler/State", "Filler.State")]
    got = run(src._changes(["Filler/State"], {"Filler/State": datetime(2026, 3, 10, 6, 10, tzinfo=UTC)}))
    assert [v.ts.minute for v in got] == [20]            # strictly newer than the last point seen
    assert {m for m, _p, _q in seen} <= {"GET", "POST"}


# ---- Ignition ----------------------------------------------------------------------------------------------------

def test_ignition_gateway_history():
    def h(r):
        if r.url.path.endswith("/tags"):
            return httpx.Response(200, json={"tags": [{"path": "Line1/Filler/State", "description": "Run state", "dataType": "Int4"}]})
        ms = int(A.timestamp() * 1000)
        return httpx.Response(200, json={"records": [{"t": ms + 600_000, "v": 1, "q": 192}, {"t": ms + 700_000, "v": 2, "q": 0}]})
    http, seen = mock(h, base="https://gw.synth.test:8088")
    g = IgnitionGatewayHistory(http, project="racklore")
    assert g.tags()[0].address == "Line1/Filler/State"
    got = g.read_page("Line1/Filler/State", A, B, 50)
    assert [(v.ts.minute, v.good) for v in got] == [(10, True), (11, False)]
    assert seen[1][1] == "/system/webdev/racklore/history" and {m for m, _p, _q in seen} == {"GET"}
    with pytest.raises(ValueError):
        IgnitionGatewayHistory(http, project="../admin")


@pytest.fixture()
def ignition_db(tmp_path):
    p = tmp_path / "ign.sqlite"
    con = sqlite3.connect(p)
    con.execute("CREATE TABLE sqlth_te (id INTEGER, tagpath TEXT, retired INTEGER)")
    con.executemany("INSERT INTO sqlth_te VALUES (?,?,?)", [(1, "line1/filler/state", None), (2, "line1/filler/old", 5)])
    for ym in ("2026_02", "2026_03"):
        con.execute(f"CREATE TABLE sqlt_data_1_{ym} (tagid INTEGER, intvalue INTEGER, floatvalue REAL, stringvalue TEXT, "
                    "dataintegrity INTEGER, t_stamp INTEGER)")
    ms = lambda d: int(d.timestamp() * 1000)  # noqa: E731
    con.executemany("INSERT INTO sqlt_data_1_2026_03 VALUES (?,?,?,?,?,?)", [
        (1, 1, None, None, 192, ms(A + timedelta(minutes=10))), (1, None, 2.5, None, 192, ms(A + timedelta(minutes=20))),
        (1, None, None, None, 0, ms(A + timedelta(minutes=30))), (2, 9, None, None, 192, ms(A + timedelta(minutes=5)))])
    con.execute("INSERT INTO sqlt_data_1_2026_02 VALUES (1, 7, NULL, NULL, 192, ?)", (ms(A - timedelta(days=20)),))
    con.commit()
    con.close()
    return p


def test_ignition_sql_history_reads_through_the_allow_list(ignition_db):
    allow = AllowList.from_mapping(ignition_allow_list(A - timedelta(days=30), B, dialect="sqlite"))
    h = IgnitionSqlHistory(SqlSource(lambda: sqlite_readonly(ignition_db), allow, dialect="sqlite"))
    assert [t.address for t in h.tags()] == ["line1/filler/state"]                  # the retired tag is not offered
    got = h.read_page("line1/filler/state", A, B, 10)
    assert [(v.value, v.good) for v in got] == [(1, True), (2.5, True), (None, False)]
    older = h.read_page("line1/filler/state", A - timedelta(days=30), A, 10)         # the month before, via the UNION
    assert [v.value for v in older] == [7]
    assert len(h.read_page("line1/filler/state", A, B, 2)) == 2                       # LIMIT applies
    with pytest.raises(KeyError):
        h.read_page("nope", A, B, 1)


def test_ignition_allow_list_is_select_only_for_every_dialect():
    for dialect in ("sqlite", "postgres", "mysql", "mssql"):
        AllowList.from_mapping(ignition_allow_list(A, A + timedelta(days=70), driver_id=3, dialect=dialect))
    text = ignition_allow_list(A, A + timedelta(days=70))["ignition_data"]["sql"]
    assert text.count("UNION ALL") == 2 and "TOP (:n)" in text
    with pytest.raises(ValueError):
        ignition_allow_list(A, B, driver_id="1; drop table x")
