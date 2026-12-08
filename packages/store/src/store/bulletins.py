"""Service bulletins matched to the installed base (brief 108). Tables from db/migrations/0041_service_bulletins.sql.

A ``service_bulletin`` is an OEM notice a company knows about. It arrives three ways: copied from a bulletin the
OEM published on the portal (``sync_from_oem``, brief 100), imported from a CSV / JSON list (``import_rows``) or
added by hand (``create``). It names the OEM and model, the part numbers it affects, the fault codes it fixes and
the firmware revision that fixes them.

The nightly job (worker.tasks.bulletins) calls ``run_match``: every bulletin is compared with every machine
(same OEM and model) and every device on a machine (an affected part number, normalized with
``parser.normalize_catalog_number``). Each new hit is a ``bulletin_match``: the alert on that machine
("Bulletin: firmware 2.1 fixes fault F214") until a person acknowledges or dismisses it. Matching is a fixed rule
(``find_matches``, pure); rerunning it never raises the same alert twice.

Tenant isolation is Postgres RLS. Read-only toward the plant: nothing here writes to a PLC, MES or CMMS.
"""
from __future__ import annotations

import builtins
import csv
import io
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Iterable, Mapping, Optional, Sequence
from uuid import UUID

from parser import normalize_catalog_number

from ._sql import execute, one_or_none, rows
from .errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from .pagination import Page, clamp_limit, decode_cursor, encode_cursor
from .session import TenantSession
from .walkdowns import uuid7

SOURCES = ("oem", "import", "manual")
SEVERITIES = ("info", "advisory", "urgent")
STATUSES = ("open", "acknowledged", "dismissed")
DECISIONS = ("acknowledged", "dismissed")
MAX_PARTS = 200
MAX_CODES = 200
MAX_IMPORT_ROWS = 2000
MAX_IMPORT_BYTES = 2 * 1024 * 1024
MAX_MATCH_MACHINES = 50_000
MAX_MATCH_DEVICES = 200_000
MAX_SYNC = 2000
MAX_ALERT = 300

_FIRMWARE_RE = re.compile(r"\bfirmware\s+(?:rev(?:ision)?\.?\s*|version\s+|v)?([0-9]+(?:\.[0-9A-Za-z]+)*)", re.I)
_FAULT_RE = re.compile(r"\b(?:fault|alarm|error)(?:\s+code)?s?\s+([A-Z]{0,3}-?\s?[0-9]{1,5}[A-Z]?)\b", re.I)


# ---- types ---------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class BulletinIn:
    oem: str
    title: str
    model: Optional[str] = None
    summary: Optional[str] = None
    action: Optional[str] = None
    url: Optional[str] = None
    severity: str = "advisory"
    published_on: Optional[date] = None
    firmware_fix: Optional[str] = None
    part_numbers: Sequence[str] = ()
    fault_codes: Sequence[str] = ()


@dataclass(frozen=True)
class Bulletin:
    id: UUID
    source: str
    oem_publication_id: Optional[UUID]
    oem: str
    model: Optional[str]
    title: str
    summary: Optional[str]
    action: Optional[str]
    url: Optional[str]
    severity: str
    published_on: Optional[date]
    firmware_fix: Optional[str]
    part_numbers: tuple[str, ...]
    fault_codes: tuple[str, ...]
    created_at: datetime
    alert_text: str = ""


@dataclass(frozen=True)
class Match:
    id: UUID
    bulletin: Bulletin
    machine_id: UUID
    machine_name: str
    line_id: Optional[UUID]
    matched_on: str
    catalog_number: Optional[str]
    device_id: Optional[UUID]
    alert_text: str
    status: str
    decided_at: Optional[datetime]
    created_at: datetime


@dataclass(frozen=True)
class MachineFact:
    id: str
    name: str
    oem: Optional[str]
    model: Optional[str]


@dataclass(frozen=True)
class DeviceFact:
    id: str
    machine_id: str
    catalog_number: str                      # base, normalized


@dataclass(frozen=True)
class MatchIn:
    bulletin_id: str
    machine_id: str
    matched_on: str                          # "model" | "part"
    catalog_number: Optional[str]
    device_id: Optional[str]
    alert_text: str


@dataclass(frozen=True)
class ImportResult:
    created: list[Bulletin] = field(default_factory=list)
    errors: list[tuple[int, str]] = field(default_factory=list)      # (1-based row, message)


@dataclass(frozen=True)
class MatchRun:
    synced: int
    bulletins: int
    machines: int
    created: list[Match]


# ---- pure helpers --------------------------------------------------------------------------------------------

def _bad(name: str, message: str, **details: Any) -> StoreInvalidInput:
    return StoreInvalidInput(message, details={"field": name, **details})


def _text(v: Any, name: str, limit: int, *, required: bool = False) -> Optional[str]:
    if v is None or (isinstance(v, str) and not v.strip()):
        if required:
            raise _bad(name, f"{name} is required")
        return None
    if not isinstance(v, str):
        raise _bad(name, f"{name} must be text")
    t = " ".join(v.split()) if limit <= 300 else v.strip()
    if len(t) > limit:
        raise _bad(name, f"{name} is longer than {limit} characters")
    return t


def code_key(raw: Optional[str]) -> Optional[str]:
    """Same rule as store.oem.code_key and rules.fault_rank.code_key: "f-214" -> "F214"."""
    if raw is None:
        return None
    k = re.sub(r"[^A-Z0-9]", "", str(raw).upper())
    return re.sub(r"(?<!\d)0+(?=\d)", "", k) or None


def part_key(raw: Optional[str]) -> Optional[str]:
    """Base catalog number (series dropped): a bulletin about a part covers every series of it."""
    if raw is None or not str(raw).strip():
        return None
    base, _series = normalize_catalog_number(str(raw))
    return base or None


def _list(v: Any, name: str, limit: int, key) -> list[str]:
    if v is None:
        return []
    if isinstance(v, str):
        v = [x for x in re.split(r"[;,|\n]", v)]
    if not isinstance(v, (builtins.list, tuple)):
        raise _bad(name, f"{name} must be a list")
    out: list[str] = []
    for x in v:
        k = key(x) if isinstance(x, str) else None
        if k is None:
            if isinstance(x, str) and not x.strip():
                continue
            raise _bad(name, f"{name} has an empty or unreadable entry")
        if len(k) > 100:
            raise _bad(name, f"{name} entries are at most 100 characters")
        if k not in out:
            out.append(k)
    if len(out) > limit:
        raise _bad(name, f"at most {limit} {name}")
    return out


def _https(v: Any) -> Optional[str]:
    t = _text(v, "url", 2000)
    if t is not None and not re.match(r"^https://[^\s]+$", t, re.I):
        raise _bad("url", "url must be an https link")
    return t


def _date(v: Any) -> Optional[date]:
    if v is None or v == "":
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    try:
        return date.fromisoformat(str(v).strip()[:10])
    except ValueError as e:
        raise _bad("published_on", "published_on must be a date (YYYY-MM-DD)") from e


def clean(b: BulletinIn) -> dict[str, Any]:
    """Validate and normalize one bulletin (mirrors the 0041 CHECK constraints). Pure."""
    sev = (b.severity or "advisory").strip().lower()
    if sev not in SEVERITIES:
        raise _bad("severity", "unknown severity", allowed=builtins.list(SEVERITIES))
    out = {
        "oem": _text(b.oem, "oem", 200, required=True), "model": _text(b.model, "model", 200),
        "title": _text(b.title, "title", 300, required=True), "summary": _text(b.summary, "summary", 4000),
        "action": _text(b.action, "action", 2000), "url": _https(b.url), "severity": sev,
        "published_on": _date(b.published_on), "firmware_fix": _text(b.firmware_fix, "firmware_fix", 60),
        "part_numbers": _list(builtins.list(b.part_numbers) if not isinstance(b.part_numbers, str) else b.part_numbers,
                              "part_numbers", MAX_PARTS, part_key),
        "fault_codes": _list(builtins.list(b.fault_codes) if not isinstance(b.fault_codes, str) else b.fault_codes,
                             "fault_codes", MAX_CODES, code_key),
    }
    if out["model"] is None and not out["part_numbers"]:
        raise _bad("model", "a bulletin names the model or the part numbers it affects")
    return out


def facts_from_text(*texts: Optional[str]) -> tuple[Optional[str], list[str]]:
    """Firmware revision and fault codes an OEM bulletin's own words name ("firmware 2.1 fixes fault F214").
    A fixed pattern, no AI; what it does not find stays empty."""
    joined = " ".join(t for t in texts if t)
    fw = _FIRMWARE_RE.search(joined)
    codes: list[str] = []
    for m in _FAULT_RE.finditer(joined):
        k = code_key(m.group(1))
        if k and any(c.isdigit() for c in k) and k not in codes:
            codes.append(k)
    return (fw.group(1) if fw else None), codes[:MAX_CODES]


def alert_text(b: Bulletin | Mapping[str, Any]) -> str:
    """The one line shown on an affected machine. "Bulletin: firmware 2.1 fixes fault F214"."""
    get = (lambda k: b.get(k)) if isinstance(b, Mapping) else (lambda k: getattr(b, k))
    codes = builtins.list(get("fault_codes") or [])
    fw = get("firmware_fix")
    title = get("title") or "Service bulletin"
    if codes:
        shown = ", ".join(codes[:3]) + (f" +{len(codes) - 3} more" if len(codes) > 3 else "")
        word = "fault" if len(codes) == 1 else "faults"
        lead = f"firmware {fw}" if fw else title
        text = f"Bulletin: {lead} fixes {word} {shown}"
    elif fw:
        text = f"Bulletin: firmware {fw} · {title}"
    else:
        text = f"Bulletin: {title}"
    return text if len(text) <= MAX_ALERT else text[: MAX_ALERT - 1] + "…"


def find_matches(bulletins: Sequence[Bulletin], machines: Sequence[MachineFact],
                 devices: Sequence[DeviceFact]) -> list[MatchIn]:
    """Which bulletins apply to which machines. A fixed rule, pure: same OEM and model (case and outer spaces
    ignored), or a device on the machine whose base catalog number is an affected part. One match per bulletin,
    machine and reason (the first device by catalog number, then id, names the part)."""
    by_model: dict[tuple[str, str], list[MachineFact]] = {}
    for m in machines:
        if m.oem and m.model:
            by_model.setdefault((m.oem.strip().lower(), m.model.strip().lower()), []).append(m)
    by_part: dict[str, list[DeviceFact]] = {}
    for d in devices:
        by_part.setdefault(d.catalog_number, []).append(d)
    out: dict[tuple[str, str, str], MatchIn] = {}
    for b in bulletins:
        text = b.alert_text or alert_text(b)
        if b.model:
            for m in by_model.get((b.oem.strip().lower(), b.model.strip().lower()), ()):
                out.setdefault((str(b.id), m.id, "model"), MatchIn(str(b.id), m.id, "model", None, None, text))
        hits = sorted((d for p in b.part_numbers for d in by_part.get(p, ())),
                      key=lambda d: (d.catalog_number, d.id))
        for d in hits:
            out.setdefault((str(b.id), d.machine_id, "part"),
                           MatchIn(str(b.id), d.machine_id, "part", d.catalog_number, d.id, text))
    return sorted(out.values(), key=lambda x: (x.bulletin_id, x.machine_id, x.matched_on))


def parse_csv(data: str | bytes) -> builtins.list[dict[str, Any]]:
    """Rows of a bulletin CSV: oem, model, title, summary, action, url, severity, published_on, firmware_fix,
    part_numbers and fault_codes (each a list separated by ; or |). Header names are case-insensitive."""
    if isinstance(data, bytes):
        if len(data) > MAX_IMPORT_BYTES:
            raise _bad("file", f"a bulletin file is at most {MAX_IMPORT_BYTES // (1024 * 1024)} MB")
        data = data.decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(data))
    if not reader.fieldnames:
        raise _bad("file", "the file has no header row")
    out = []
    for i, r in enumerate(reader):
        if i >= MAX_IMPORT_ROWS:
            raise _bad("file", f"at most {MAX_IMPORT_ROWS} bulletins per file")
        out.append({(k or "").strip().lower(): (v or "").strip() for k, v in r.items() if k})
    return out


def _bulletin_in(r: Mapping[str, Any]) -> BulletinIn:
    return BulletinIn(oem=r.get("oem") or "", title=r.get("title") or "", model=r.get("model") or None,
                      summary=r.get("summary") or None, action=r.get("action") or None, url=r.get("url") or None,
                      severity=r.get("severity") or "advisory", published_on=r.get("published_on") or None,
                      firmware_fix=r.get("firmware_fix") or None, part_numbers=r.get("part_numbers") or (),
                      fault_codes=r.get("fault_codes") or ())


# ---- repository ----------------------------------------------------------------------------------------------

_B_COLS = ("b.id, b.source, b.oem_publication_id, b.oem, b.model, b.title, b.summary, b.action, b.url, b.severity, "
           "b.published_on, b.firmware_fix, b.part_numbers, b.fault_codes, b.created_at")


def _map(r: Any, prefix: str = "") -> Bulletin:
    g = (lambda k: getattr(r, prefix + k))
    b = Bulletin(id=g("id"), source=g("source"), oem_publication_id=g("oem_publication_id"), oem=g("oem"),
                 model=g("model"), title=g("title"), summary=g("summary"), action=g("action"), url=g("url"),
                 severity=g("severity"), published_on=g("published_on"), firmware_fix=g("firmware_fix"),
                 part_numbers=tuple(g("part_numbers") or ()), fault_codes=tuple(g("fault_codes") or ()),
                 created_at=g("created_at"))
    return Bulletin(**{**b.__dict__, "alert_text": alert_text(b)})


def _insert(s: TenantSession, c: dict[str, Any], source: str, publication_id: Optional[UUID] = None) -> Bulletin:
    r = one_or_none(
        s, f"insert into service_bulletin as b (id, tenant_id, source, oem_publication_id, oem, model, title, summary, "
           "action, url, severity, published_on, firmware_fix, part_numbers, fault_codes, created_by) values "
           "(:id, :t, :src, :pub, :oem, :model, :title, :summary, :action, :url, :sev, :pon, :fw, "
           "cast(:parts as text[]), cast(:codes as text[]), :by) "
           f"returning {_B_COLS}",
        id=uuid7(), t=s.tenant_id, src=source, pub=publication_id, oem=c["oem"], model=c["model"], title=c["title"],
        summary=c["summary"], action=c["action"], url=c["url"], sev=c["severity"], pon=c["published_on"],
        fw=c["firmware_fix"], parts=c["part_numbers"], codes=c["fault_codes"], by=s.user_id)
    return _map(r)


def create(s: TenantSession, b: BulletinIn, *, source: str = "manual") -> Bulletin:
    """Add one bulletin by hand (``manual``) or from an import (``import``)."""
    if source not in ("import", "manual"):
        raise _bad("source", "bulletins from the OEM portal come from sync_from_oem", allowed=["import", "manual"])
    return _insert(s, clean(b), source)


def import_rows(s: TenantSession, data: Sequence[Mapping[str, Any]]) -> ImportResult:
    """Import a list of bulletins (CSV rows or JSON objects). Every row is checked first: one bad row and nothing
    is written, and the result names each bad row."""
    if len(data) > MAX_IMPORT_ROWS:
        raise _bad("rows", f"at most {MAX_IMPORT_ROWS} bulletins per import")
    cleaned, errors = [], []
    for i, r in enumerate(data, start=1):
        if not isinstance(r, Mapping):
            errors.append((i, "each bulletin is an object"))
            continue
        try:
            cleaned.append(clean(_bulletin_in(r)))
        except StoreInvalidInput as e:
            errors.append((i, e.message if hasattr(e, "message") else str(e)))
    if errors:
        return ImportResult(created=[], errors=errors)
    return ImportResult(created=[_insert(s, c, "import") for c in cleaned], errors=[])


def get(s: TenantSession, bulletin_id: UUID) -> Bulletin:
    r = one_or_none(s, f"select {_B_COLS} from service_bulletin b where b.id = :id", id=bulletin_id)
    if r is None:
        raise StoreNotFound("bulletin not found", details={"table": "service_bulletin", "id": str(bulletin_id)})
    return _map(r)


def list(s: TenantSession, *, cursor: Optional[str] = None, limit: Optional[int] = None) -> Page[Bulletin]:  # noqa: A001
    """Newest first."""
    n = clamp_limit(limit)
    after = decode_cursor("service_bulletin", cursor)
    got = rows(s, f"select {_B_COLS} from service_bulletin b where (cast(:a as uuid) is null or b.id < cast(:a as uuid)) "
                  "order by b.id desc limit :n", a=after[0] if after else None, n=n + 1)
    items = [_map(r) for r in got[:n]]
    nxt = encode_cursor("service_bulletin", [items[-1].id]) if len(got) > n else None
    return Page(items=items, next_cursor=nxt)


def sync_from_oem(s: TenantSession, *, limit: int = MAX_SYNC) -> int:
    """Copy the OEM bulletins published for this company's machines (matched like brief 100: OEM name and model)
    into ``service_bulletin``, once each; a newer version updates the copy. Returns how many were added or changed."""
    from .oem import _MATCH

    got = rows(s, f"select distinct on (p.id) p.id as pub_id, p.title, p.severity, p.published_at, o.name as oem_name, "
                  f"pr.model, v.body {_MATCH} join oem_publication p on p.product_id = pr.id and p.status = 'published' "
                  "and p.kind = 'service_bulletin' join oem_publication_version v on v.publication_id = p.id "
                  "and v.version = p.current_version order by p.id limit :n", n=max(1, min(int(limit), MAX_SYNC)))
    changed = 0
    for r in got:
        body = dict(r.body or {})
        fw, codes = facts_from_text(r.title, body.get("summary"), body.get("action"))
        try:
            c = clean(BulletinIn(oem=r.oem_name, model=r.model, title=r.title, summary=body.get("summary"),
                                 action=body.get("action"), url=body.get("url"), severity=r.severity or "advisory",
                                 published_on=r.published_at.date() if r.published_at else None, firmware_fix=fw,
                                 fault_codes=codes))
        except StoreInvalidInput:
            continue                                      # an OEM row this table cannot hold: skipped, never fatal
        hit = one_or_none(
            s, "insert into service_bulletin (id, tenant_id, source, oem_publication_id, oem, model, title, summary, "
               "action, url, severity, published_on, firmware_fix, part_numbers, fault_codes) values "
               "(:id, :t, 'oem', :pub, :oem, :model, :title, :summary, :action, :url, :sev, :pon, :fw, '{}', "
               "cast(:codes as text[])) on conflict (tenant_id, oem_publication_id) where oem_publication_id is not null "
               "do update set title = excluded.title, summary = excluded.summary, action = excluded.action, "
               "url = excluded.url, severity = excluded.severity, firmware_fix = excluded.firmware_fix, "
               "fault_codes = excluded.fault_codes, updated_at = now() "
               "where (service_bulletin.title, service_bulletin.summary, service_bulletin.action, service_bulletin.url, "
               "service_bulletin.severity, service_bulletin.firmware_fix, service_bulletin.fault_codes) is distinct from "
               "(excluded.title, excluded.summary, excluded.action, excluded.url, excluded.severity, "
               "excluded.firmware_fix, excluded.fault_codes) returning id",
            id=uuid7(), t=s.tenant_id, pub=r.pub_id, oem=c["oem"], model=c["model"], title=c["title"],
            summary=c["summary"], action=c["action"], url=c["url"], sev=c["severity"], pon=c["published_on"],
            fw=c["firmware_fix"], codes=c["fault_codes"])
        changed += hit is not None
    return changed


def match_facts(s: TenantSession) -> tuple[builtins.list[Bulletin], builtins.list[MachineFact], builtins.list[DeviceFact]]:
    """Everything ``find_matches`` reads, bounded."""
    bulletins = [_map(r) for r in rows(s, f"select {_B_COLS} from service_bulletin b order by b.id limit 10000")]
    machines = [MachineFact(str(r.id), r.name, r.oem, r.model) for r in rows(
        s, "select id, name, oem, model from machine order by id limit :n", n=MAX_MATCH_MACHINES)]
    wanted = sorted({p for b in bulletins for p in b.part_numbers})
    devices: builtins.list[DeviceFact] = []
    if wanted:
        for r in rows(s, "select d.id, d.machine_id, d.raw_catalog_number, p.catalog_number as part_catalog "
                         "from device d left join catalog_part p on p.id = d.catalog_part_id "
                         "where d.machine_id is not null order by d.id limit :n", n=MAX_MATCH_DEVICES):
            base = r.part_catalog or part_key(r.raw_catalog_number)
            if base in wanted:
                devices.append(DeviceFact(str(r.id), str(r.machine_id), base))
    return bulletins, machines, devices


_M_SELECT = (f"select m.id, m.machine_id, mc.name as machine_name, mc.line_id, m.matched_on, m.catalog_number, "
             f"m.device_id, m.alert_text, m.status, m.decided_at, m.created_at, "
             f"{', '.join(f'b.{c.strip()[2:]} as b_{c.strip()[2:]}' for c in _B_COLS.split(','))} "
             "from bulletin_match m join service_bulletin b on b.id = m.bulletin_id "
             "join machine mc on mc.id = m.machine_id")


def _map_match(r: Any) -> Match:
    return Match(id=r.id, bulletin=_map(r, "b_"), machine_id=r.machine_id, machine_name=r.machine_name,
                 line_id=r.line_id, matched_on=r.matched_on, catalog_number=r.catalog_number, device_id=r.device_id,
                 alert_text=r.alert_text, status=r.status, decided_at=r.decided_at, created_at=r.created_at)


def record_matches(s: TenantSession, found: Iterable[MatchIn]) -> builtins.list[Match]:
    """Insert the matches not seen before; returns only the new ones (the alerts raised by this run)."""
    new_ids: builtins.list[UUID] = []
    for x in found:
        r = one_or_none(
            s, "insert into bulletin_match (id, tenant_id, bulletin_id, machine_id, matched_on, catalog_number, "
               "device_id, alert_text) values (:id, :t, :b, :m, :on, :cat, :d, :txt) "
               "on conflict (tenant_id, bulletin_id, machine_id, matched_on) do nothing returning id",
            id=uuid7(), t=s.tenant_id, b=UUID(x.bulletin_id), m=UUID(x.machine_id), on=x.matched_on,
            cat=x.catalog_number, d=UUID(x.device_id) if x.device_id else None, txt=x.alert_text[:MAX_ALERT])
        if r is not None:
            new_ids.append(r.id)
    if not new_ids:
        return []
    return [_map_match(r) for r in rows(s, f"{_M_SELECT} where m.id = any(:ids) order by m.id", ids=new_ids)]


def run_match(s: TenantSession) -> MatchRun:
    """What the nightly job does for one company: copy new OEM bulletins, then match all bulletins to machines."""
    one_or_none(s, "select pg_advisory_xact_lock(hashtextextended('bulletins:' || :t, 0))", t=str(s.tenant_id))
    synced = sync_from_oem(s)
    bulletins, machines, devices = match_facts(s)
    created = record_matches(s, find_matches(bulletins, machines, devices))
    return MatchRun(synced=synced, bulletins=len(bulletins), machines=len(machines), created=created)


def for_machine(s: TenantSession, machine_id: UUID, *, status: Optional[str] = "open",
                fault_code: Optional[str] = None) -> builtins.list[Match]:
    """Bulletins on one machine (open ones by default), urgent first, newest first. With ``fault_code``, only
    bulletins that name that code as fixed."""
    if one_or_none(s, "select 1 from machine where id = :m", m=machine_id) is None:
        raise StoreNotFound("machine not found", details={"table": "machine", "id": str(machine_id)})
    if status is not None and status not in STATUSES:
        raise _bad("status", "unknown status", allowed=builtins.list(STATUSES))
    key = code_key(fault_code) if fault_code else None
    got = rows(s, f"{_M_SELECT} where m.machine_id = :m and (cast(:st as text) is null or m.status = :st) "
                  "and (cast(:k as text) is null or cast(:k as text) = any(b.fault_codes)) "
                  "order by case b.severity when 'urgent' then 0 when 'advisory' then 1 else 2 end, m.id desc limit 200",
               m=machine_id, st=status, k=key)
    return [_map_match(r) for r in got]


def list_matches(s: TenantSession, *, status: Optional[str] = "open", cursor: Optional[str] = None,
                 limit: Optional[int] = None) -> Page[Match]:
    """Bulletin alerts across the company, newest first."""
    if status is not None and status not in STATUSES:
        raise _bad("status", "unknown status", allowed=builtins.list(STATUSES))
    n = clamp_limit(limit)
    after = decode_cursor("bulletin_match", cursor)
    got = rows(s, f"{_M_SELECT} where (cast(:st as text) is null or m.status = :st) "
                  "and (cast(:a as uuid) is null or m.id < cast(:a as uuid)) order by m.id desc limit :n",
               st=status, a=after[0] if after else None, n=n + 1)
    items = [_map_match(r) for r in got[:n]]
    return Page(items=items, next_cursor=encode_cursor("bulletin_match", [items[-1].id]) if len(got) > n else None)


def decide(s: TenantSession, match_id: UUID, status: str) -> Match:
    """A person acknowledges (read, will act) or dismisses (does not apply here) a bulletin alert. Once."""
    if status not in DECISIONS:
        raise _bad("status", "acknowledge or dismiss", allowed=builtins.list(DECISIONS))
    cur = one_or_none(s, "select status from bulletin_match where id = :id", id=match_id)
    if cur is None:
        raise StoreNotFound("bulletin alert not found", details={"table": "bulletin_match", "id": str(match_id)})
    if cur.status != "open":
        raise StoreInvalidTransition(f"this bulletin alert is already {cur.status}",
                                     details={"from": cur.status, "to": status})
    execute(s, "update bulletin_match set status = :st, decided_by = :u, decided_at = now() where id = :id",
            st=status, u=s.user_id, id=match_id)
    return _map_match(one_or_none(s, f"{_M_SELECT} where m.id = :id", id=match_id))


__all__ = ["Bulletin", "BulletinIn", "DECISIONS", "DeviceFact", "ImportResult", "MachineFact", "Match", "MatchIn",
           "MatchRun", "SEVERITIES", "SOURCES", "STATUSES", "alert_text", "clean", "code_key", "create", "decide",
           "facts_from_text", "find_matches", "for_machine", "get", "import_rows", "list", "list_matches",
           "match_facts", "parse_csv", "part_key", "record_matches", "run_match", "sync_from_oem"]
