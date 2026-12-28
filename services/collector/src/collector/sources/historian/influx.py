"""InfluxDB v2 history and live source. Read-only: the only POST is the query API, and only our own fixed Flux shapes go in it.

    POST /api/v2/query?org=<org>   body {"query": "<flux>", "type": "flux"}   -> annotated CSV
    GET  /health                   connection test

Three locks. (1) The site's read-only API token (a token with read permission on one bucket cannot write). (2) The transport
refuses every request except GET and a POST to exactly `/api/v2/query`. (3) The Flux text is built here from escaped parts and
checked before it is sent: only read functions are on the allow list, so `to()`, `http.post()`, `sql.to()` and `import` are
refused (there is no way to say them). An Influx address is `measurement/field`; the tag set is merged (one series per field).
"""
from __future__ import annotations

import asyncio
import csv
import io
import json
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping, Optional, Sequence

import httpx

from collector.errors import CollectorError
from collector.sources.base import MAX_BROWSE, Node, Source, Value, now, utc
from collector.sources.historian.reader import HistorianTag, HistoryReader
from collector.sources.http import ReadOnlyViolation, SourceUnavailable

QUERY_PATH = "/api/v2/query"
ALLOWED_FUNCTIONS = frozenset({"from", "range", "filter", "group", "sort", "limit", "first", "last", "keep"})
_STRING = re.compile(r'"(?:[^"\\]|\\.)*"')
_CALL = re.compile(r"([A-Za-z_][A-Za-z0-9_.]*)\s*\(")
_ARROW_FN = re.compile(r"\(\s*r\s*\)\s*=>")
_BAD_CHARS = re.compile(r"[\x00-\x1f\x7f]")
MAX_CSV_BYTES = 8_000_000


class FluxNotReadOnly(CollectorError):
    code = "COLLECTOR_SOURCE_READ_ONLY"


def flux_string(text: str) -> str:
    """A Flux string literal for plain text (quotes, backslashes and `${` interpolation escaped)."""
    if _BAD_CHARS.search(text):
        raise ValueError("control characters are not allowed in a name")
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"').replace("$", "\\$") + '"'


def assert_read_only_flux(flux: str) -> str:
    """Only allow-listed read functions, no imports. Strings are masked first, so `"to("` as data is fine."""
    masked = _STRING.sub('""', flux)
    if "import" in re.findall(r"[A-Za-z_]+", masked):
        raise FluxNotReadOnly("imports are not allowed in a read-only query")
    if not masked.lstrip().startswith("from("):
        raise FluxNotReadOnly("a query must start with from()")
    for name in _CALL.findall(_ARROW_FN.sub("", masked)):
        if name not in ALLOWED_FUNCTIONS:
            raise FluxNotReadOnly(f"{name}() is not allowed in a read-only query", details={"function": name})
    return flux


def _only_reads(request: httpx.Request) -> None:
    if request.method == "GET":
        return
    if request.method == "POST" and request.url.path.endswith(QUERY_PATH):
        return
    raise ReadOnlyViolation(f"plant sources are read-only: refusing {request.method} {request.url.path}")


class InfluxReadOnlyHttp:
    """GET anything, POST only to the query API. The token is a header, never logged."""

    __slots__ = ("_c", "base_url", "org")

    def __init__(self, base_url: str, *, org: str, token: Optional[str] = None, verify: Any = True, timeout: float = 30.0,
                 transport: Optional[httpx.BaseTransport] = None) -> None:
        self.base_url = base_url.rstrip("/")
        self.org = org
        headers = {"Authorization": f"Token {token}"} if token else {}
        self._c = httpx.Client(base_url=self.base_url, headers=headers, verify=verify, timeout=timeout, transport=transport,
                               event_hooks={"request": [_only_reads]}, follow_redirects=False)

    def health(self) -> None:
        self._check(self._send("GET", "/health"))

    def run_flux(self, flux: str) -> str:
        """Run one read-only Flux query and return the annotated CSV text."""
        assert_read_only_flux(flux)
        r = self._send("POST", QUERY_PATH, params={"org": self.org}, content=json.dumps({"query": flux, "type": "flux"}),
                       headers={"Content-Type": "application/json", "Accept": "application/csv"})
        self._check(r)
        if len(r.content) > MAX_CSV_BYTES:
            raise SourceUnavailable("plant source answered with too much data", details={"base_url": self.base_url})
        return r.text

    def _send(self, method: str, path: str, **kw: Any) -> httpx.Response:
        try:
            return self._c.send(self._c.build_request(method, path, **kw))
        except httpx.HTTPError as e:
            raise SourceUnavailable(f"plant source unreachable: {type(e).__name__}", details={"base_url": self.base_url}) from e

    def _check(self, r: httpx.Response) -> None:
        if r.status_code >= 400:
            raise SourceUnavailable(f"plant source answered HTTP {r.status_code}",
                                    details={"base_url": self.base_url, "status": r.status_code})

    def close(self) -> None:
        self._c.close()


# ---- annotated CSV ----------------------------------------------------------------------------------------------

def _typed(raw: str, dtype: str) -> Any:
    if raw == "":
        return None
    if dtype in ("double",):
        return float(raw)
    if dtype in ("long", "unsignedLong"):
        return int(raw)
    if dtype == "boolean":
        return raw.strip().lower() == "true"
    return raw


def parse_annotated_csv(text: str) -> list[dict[str, Any]]:
    """Rows of every table as dicts, values typed from the `#datatype` annotation. An error table raises SourceUnavailable."""
    rows: list[dict[str, Any]] = []
    dtypes: list[str] = []
    header: Optional[list[str]] = None
    for rec in csv.reader(io.StringIO(text)):
        if not rec or all(c == "" for c in rec):
            header = None
            continue
        if rec[0].startswith("#"):
            if rec[0] == "#datatype":
                dtypes = rec[1:]
            continue
        if header is None:
            header = rec[1:]
            continue
        if header[:1] == ["error"]:
            raise SourceUnavailable("the historian rejected the query", details={"error": str(rec[1])[:200]})
        vals = rec[1:]
        rows.append({h: _typed(vals[i], dtypes[i] if i < len(dtypes) else "string") for i, h in enumerate(header) if i < len(vals)})
    return rows


def split_address(address: str) -> tuple[str, str]:
    measurement, sep, field = address.rpartition("/")
    if not sep or not measurement or not field:
        raise ValueError(f"an InfluxDB address is 'measurement/field', got {address!r}")
    return measurement, field


def _rfc3339(ts: datetime) -> str:
    return ts.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def history_flux(bucket: str, address: str, start: datetime, end: datetime, limit: int) -> str:
    m, f = split_address(address)
    return (f"from(bucket: {flux_string(bucket)}) |> range(start: {_rfc3339(start)}, stop: {_rfc3339(end)}) "
            f'|> filter(fn: (r) => r["_measurement"] == {flux_string(m)} and r["_field"] == {flux_string(f)}) '
            f'|> group() |> sort(columns: ["_time"]) |> limit(n: {int(limit)})')


def tags_flux(bucket: str, days: int) -> str:
    return (f"from(bucket: {flux_string(bucket)}) |> range(start: -{int(days)}d) |> first() "
            f'|> keep(columns: ["_measurement", "_field", "_value"]) |> limit(n: {MAX_BROWSE})')


def _values(address: str, rows: Sequence[Mapping[str, Any]]) -> list[Value]:
    out = []
    for r in rows:
        ts = utc(r.get("_time"))
        if ts is not None and "_value" in r:
            out.append(Value(address=address, value=r["_value"], ts=ts, good=r["_value"] is not None))
    return sorted(out, key=lambda v: v.ts)


def _tag_list(rows: Sequence[Mapping[str, Any]]) -> list[HistorianTag]:
    seen: dict[str, HistorianTag] = {}
    for r in rows:
        m, f = r.get("_measurement"), r.get("_field")
        if not m or not f or "/" in str(f):
            continue
        v = r.get("_value")
        dtype = ("Boolean" if isinstance(v, bool) else "Float" if isinstance(v, float) else "Int" if isinstance(v, int) else None)
        seen.setdefault(f"{m}/{f}", HistorianTag(address=f"{m}/{f}", name=f"{m}.{f}", data_type=dtype))
    return sorted(seen.values(), key=lambda t: t.address)[:MAX_BROWSE]


class InfluxHistory(HistoryReader):
    kind = "influx"

    def __init__(self, http: InfluxReadOnlyHttp, *, bucket: str, discover_days: int = 30) -> None:
        self._http = http
        self.bucket = bucket
        self.discover_days = discover_days

    def tags(self) -> list[HistorianTag]:
        return _tag_list(parse_annotated_csv(self._http.run_flux(tags_flux(self.bucket, self.discover_days))))

    def read_page(self, address: str, start: datetime, end: datetime, limit: int) -> list[Value]:
        text = self._http.run_flux(history_flux(self.bucket, address, start, end, limit))
        return [v for v in _values(address, parse_annotated_csv(text)) if start <= v.ts < end][:limit]

    def close(self) -> None:
        self._http.close()


class InfluxSource(Source):
    """Live polling of an InfluxDB v2 bucket (new points since the last one seen)."""

    kind = "influx"

    def __init__(self, http: InfluxReadOnlyHttp, *, bucket: str, poll_seconds: float = 10.0, discover_days: int = 30,
                 lookback: timedelta = timedelta(minutes=10)) -> None:
        super().__init__()
        self._h = InfluxHistory(http, bucket=bucket, discover_days=discover_days)
        self._http = http
        self.poll_seconds = poll_seconds
        self.lookback = lookback

    async def connect(self) -> None:
        await asyncio.to_thread(self._http.health)

    async def close(self) -> None:
        await self.unsubscribe()
        self._http.close()

    async def browse(self, path: Optional[str] = None) -> list[Node]:
        return [Node(address=t.address, name=t.name) for t in await asyncio.to_thread(self._h.tags)]

    def _latest(self, address: str) -> Value:
        end = now() + timedelta(seconds=1)
        got = self._h.read_page(address, end - timedelta(days=1), end, 100_000)
        return got[-1] if got else Value(address=address, value=None, ts=now(), good=False)

    async def read(self, addresses: Sequence[str]) -> list[Value]:
        return [await asyncio.to_thread(self._latest, a) for a in addresses]

    def _newer(self, address: str, since: datetime) -> list[Value]:
        end = now() + timedelta(seconds=1)
        return self._h.read_page(address, since + timedelta(microseconds=1), end, 10_000)

    def _covers(self, resumed: bool) -> bool:
        return True              # the historian recorded it all; the next poll asks from where the last one ended

    async def _changes(self, addresses: Sequence[str], since: dict[str, datetime]) -> list[Value]:
        out: list[Value] = []
        for a in addresses:
            start = since.get(a) or (now() - self.lookback)
            out.extend(v for v in await asyncio.to_thread(self._newer, a, start) if v.good)
        return out


__all__ = ["FluxNotReadOnly", "InfluxHistory", "InfluxReadOnlyHttp", "InfluxSource", "assert_read_only_flux", "flux_string",
           "history_flux", "parse_annotated_csv", "split_address", "tags_flux"]
