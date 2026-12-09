"""Floor app (brief 110): QR labels on machines, the machine card, and work logged at the machine.

* Labels: a machine has at most one live ``machine_tag``; its random token is what the QR code carries (never an
  id). ``print_line`` issues a tag for every machine of a line that has none and stamps ``printed_at``; ``revoke``
  kills a lost label and the next print issues a new token. ``resolve`` turns a token into its machine (RLS: only
  inside the caller's tenant); a revoked token resolves to nothing.
* Card: what maintenance needs at the machine, in one bounded read: open faults, the last three fixes, spares with
  shelf stock (``store.availability`` counting rule), approved SOPs and the newest logs.
* Logs: made on the phone, maybe offline for hours, synced in batches. The same (client_id, content) again is a
  duplicate; the same client_id with other content is a conflict, kept as a second row (``conflict_of``) and never
  overwriting the first. Parts used decrement nothing: they become a stock change proposed for review.

Nothing here decides whether a part is compatible or safe to install. Read-only toward PLCs, MES and CMMS.
"""
from __future__ import annotations

import hashlib
import json
import re
import secrets
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional, Sequence
from uuid import UUID

from parser import normalize_catalog_number

from . import availability, line_members
from ._sql import one_or_none, paged_by_id, require_visible, rows
from .errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from .pagination import Page
from .session import TenantSession
from .walkdowns import uuid7

TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{22,64}$")
MAX_LINE_MACHINES = 500
MAX_BATCH = 100
MAX_NOTE = 4000
MAX_CAPTION = 500
MAX_PARTS = 20
MAX_QTY = 1000
MAX_MINUTES = 1440
MAX_SPARES = 30
MAX_CARD_MAIN = 20
PHOTO_TYPES = ("image/png", "image/jpeg", "image/webp")
STOCK_DECISIONS = ("accepted", "rejected")


# ---- types ----------------------------------------------------------------------------------

@dataclass(frozen=True)
class Tag:
    id: UUID
    machine_id: UUID
    machine_name: str
    token: str
    printed_at: Optional[datetime]
    revoked: bool
    revoked_at: Optional[datetime]
    created_at: datetime


@dataclass(frozen=True)
class Resolved:
    tag_id: UUID
    machine_id: UUID
    machine_name: str
    line_id: UUID
    line_name: str
    plant_id: UUID
    plant_name: str


@dataclass(frozen=True)
class MachineRef:
    id: UUID
    name: str
    line_id: UUID
    line_name: str
    plant_id: UUID
    plant_name: str


@dataclass(frozen=True)
class Fault:
    id: UUID
    title: str
    status: str
    severity: int
    fault_code: Optional[str]
    started_at: datetime


@dataclass(frozen=True)
class Fix:
    source: str                     # incident | work_order
    id: UUID
    title: str
    fix: str
    fault_code: Optional[str]
    done_at: Optional[datetime]


@dataclass(frozen=True)
class Spare:
    catalog_number: str
    series: Optional[str]
    raw_catalog_number: str
    installed: int                  # devices of this part on the machine
    on_shelf: int                   # counted by the availability rule (same base, compatible series)
    locations: list[tuple[str, Optional[str]]] = field(default_factory=list)   # (storeroom, bin) with stock


@dataclass(frozen=True)
class SopRef:
    id: UUID
    title: str
    kind: str
    fault_code: Optional[str]
    version: int


@dataclass(frozen=True)
class LogIn:
    client_id: UUID
    machine_id: UUID
    logged_at: datetime
    note: Optional[str] = None
    voice_text: Optional[str] = None
    photo_ref: Optional[str] = None
    photo_media_type: Optional[str] = None
    photo_caption: Optional[str] = None
    parts_used: list[dict[str, Any]] = field(default_factory=list)
    minutes: Optional[int] = None
    started_at: Optional[datetime] = None
    tag_id: Optional[UUID] = None


@dataclass(frozen=True)
class Log:
    id: UUID
    client_id: UUID
    machine_id: UUID
    conflict_of: Optional[UUID]
    tag_id: Optional[UUID]
    note: Optional[str]
    voice_text: Optional[str]
    photo_ref: Optional[str]
    photo_media_type: Optional[str]
    photo_caption: Optional[str]
    parts_used: list[dict[str, Any]]
    minutes: Optional[int]
    started_at: Optional[datetime]
    logged_at: datetime
    stock_status: str
    stock_note: Optional[str]
    stock_decided_by: Optional[UUID]
    stock_decided_at: Optional[datetime]
    logged_by: Optional[UUID]
    created_at: datetime


@dataclass(frozen=True)
class Card:
    machine: MachineRef
    open_faults: list[Fault]
    fixes: list[Fix]
    spares: list[Spare]
    sops: list[SopRef]
    recent_logs: list[Log]
    line_main: list[Any] = field(default_factory=list)   # brief 128: line_members.card_sources (main first, own drafts)


@dataclass(frozen=True)
class SyncResult:
    accepted: list[Log]
    duplicates: list[UUID]          # client ids already stored with the same content
    conflicts: list[Log]            # stored as a second entry (conflict_of names the first)


# ---- pure helpers ---------------------------------------------------------------------------

def _bad(name: str, message: str, **details: Any) -> StoreInvalidInput:
    return StoreInvalidInput(message, details={"field": name, **details})


def new_token() -> str:
    """128 random bits, URL safe (22 characters)."""
    return secrets.token_urlsafe(16)


def _text(v: Optional[str], name: str, limit: int) -> Optional[str]:
    if v is None:
        return None
    t = v.strip()
    if not t:
        return None
    if len(t) > limit:
        raise _bad(name, f"{name} is longer than {limit} characters", limit=limit)
    return t


def _aware(v: Optional[datetime], name: str) -> Optional[datetime]:
    if v is None:
        return None
    if v.tzinfo is None:
        raise _bad(name, f"{name} needs a time zone (UTC)")
    return v.astimezone(timezone.utc)


def clean_parts(parts: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """Normalize catalog numbers (base + series) and check quantities. Order kept."""
    if len(parts) > MAX_PARTS:
        raise _bad("parts_used", f"at most {MAX_PARTS} parts per log", limit=MAX_PARTS)
    out = []
    for p in parts:
        raw = str(p.get("catalog_number") or "").strip()
        if not raw or len(raw) > 100:
            raise _bad("parts_used", "each part needs a catalog number (up to 100 characters)")
        base, series = normalize_catalog_number(raw)
        if not base:
            raise _bad("parts_used", f"not a catalog number: {raw}")
        q = p.get("quantity")
        if not isinstance(q, int) or isinstance(q, bool) or not 1 <= q <= MAX_QTY:
            raise _bad("parts_used", f"quantity must be a whole number from 1 to {MAX_QTY}")
        out.append({"catalog_number": base, "series": series, "raw": raw, "quantity": q})
    return out


def _cleaned(p: LogIn) -> dict[str, Any]:
    d = {
        "machine_id": p.machine_id,
        "note": _text(p.note, "note", MAX_NOTE),
        "voice_text": _text(p.voice_text, "voice_text", MAX_NOTE),
        "photo_ref": _text(p.photo_ref, "photo_ref", 200),
        "photo_media_type": p.photo_media_type if p.photo_ref else None,
        "photo_caption": _text(p.photo_caption, "photo_caption", MAX_CAPTION),
        "parts_used": clean_parts(p.parts_used or []),
        "minutes": p.minutes,
        "started_at": _aware(p.started_at, "started_at"),
        "logged_at": _aware(p.logged_at, "logged_at"),
        "tag_id": p.tag_id,
    }
    if d["photo_ref"] and d["photo_media_type"] not in PHOTO_TYPES:
        raise _bad("photo_media_type", "a photo must be PNG, JPEG or WebP", allowed=list(PHOTO_TYPES))
    if d["minutes"] is not None and (isinstance(d["minutes"], bool) or not 0 <= d["minutes"] <= MAX_MINUTES):
        raise _bad("minutes", f"minutes must be from 0 to {MAX_MINUTES}")
    if d["logged_at"] is None:
        raise _bad("logged_at", "logged_at is required")
    if not any(d[k] is not None for k in ("note", "voice_text", "photo_ref", "minutes")) and not d["parts_used"]:
        raise _bad("log", "a log needs a note, a voice note, a photo, parts used or time on the job")
    return d


def validate_log(p: LogIn) -> None:
    _cleaned(p)


def _hash(d: dict[str, Any]) -> str:
    def enc(v: Any) -> Any:
        if isinstance(v, datetime):
            return v.astimezone(timezone.utc).isoformat()
        if isinstance(v, UUID):
            return str(v)
        return v
    body = {k: enc(v) for k, v in d.items()}
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def content_hash(p: LogIn) -> str:
    """What the log says (not its client id): equal content gives an equal hash."""
    return _hash(_cleaned(p))


# ---- labels ---------------------------------------------------------------------------------

_TAG = ("t.id, t.machine_id, m.name as machine_name, t.token, t.printed_at, t.revoked, t.revoked_at, t.created_at")


def _tag(r: Any) -> Tag:
    return Tag(id=r.id, machine_id=r.machine_id, machine_name=r.machine_name, token=r.token, printed_at=r.printed_at,
               revoked=r.revoked, revoked_at=r.revoked_at, created_at=r.created_at)


def _live_tag(s: TenantSession, machine_id: UUID) -> Optional[Tag]:
    r = one_or_none(s, f"select {_TAG} from machine_tag t join machine m on m.id = t.machine_id "
                       "where t.machine_id = :m and not t.revoked", m=machine_id)
    return _tag(r) if r else None


def _insert_tag(s: TenantSession, machine_id: UUID) -> None:
    one_or_none(s, "insert into machine_tag (id, tenant_id, machine_id, token, created_by) "
                   "values (:i, :t, :m, :k, :u) returning id",
                i=uuid7(), t=s.tenant_id, m=machine_id, k=new_token(), u=s.user_id)


def issue(s: TenantSession, machine_id: UUID) -> Tag:
    """The machine's live tag, made when it has none."""
    require_visible(s, "machine", machine_id)
    tag = _live_tag(s, machine_id)
    if tag is None:
        _insert_tag(s, machine_id)
        tag = _live_tag(s, machine_id)
    assert tag is not None
    return tag


def list_for_line(s: TenantSession, line_id: UUID) -> list[Tag]:
    """Live tags of a line's machines, by machine name."""
    require_visible(s, "line", line_id)
    return [_tag(r) for r in rows(
        s, f"select {_TAG} from machine_tag t join machine m on m.id = t.machine_id "
           "where m.line_id = :l and not t.revoked order by m.name, m.id limit :lim",
        l=line_id, lim=MAX_LINE_MACHINES)]


def print_line(s: TenantSession, line_id: UUID, machine_ids: Optional[Sequence[UUID]] = None) -> list[Tag]:
    """Tags for a sheet of labels: every machine of the line (or the ones named) gets its live tag, issued when
    missing, and ``printed_at`` is stamped. Sorted by machine name."""
    require_visible(s, "line", line_id)
    ms = rows(s, "select id from machine where line_id = :l order by name, id limit :lim",
              l=line_id, lim=MAX_LINE_MACHINES + 1)
    if len(ms) > MAX_LINE_MACHINES:
        raise _bad("line_id", f"a line has more than {MAX_LINE_MACHINES} machines; print them in parts")
    ids = [r.id for r in ms]
    if machine_ids is not None:
        wanted = {UUID(str(x)) for x in machine_ids}
        if not wanted <= set(ids):
            raise _bad("machine_ids", "every machine must be on this line")
        ids = [i for i in ids if i in wanted]
    have = {r.machine_id for r in rows(s, "select machine_id from machine_tag where machine_id = any(:ids) "
                                          "and not revoked", ids=ids)} if ids else set()
    for mid in ids:
        if mid not in have:
            _insert_tag(s, mid)
    if ids:
        rows(s, "update machine_tag set printed_at = clock_timestamp() where machine_id = any(:ids) and not revoked "
                "returning id", ids=ids)
    got = {r.machine_id: _tag(r) for r in rows(
        s, f"select {_TAG} from machine_tag t join machine m on m.id = t.machine_id "
           "where t.machine_id = any(:ids) and not t.revoked", ids=ids)} if ids else {}
    return [got[i] for i in ids]


def revoke(s: TenantSession, tag_id: UUID) -> Tag:
    """Kill a label: its token resolves to nothing from now on."""
    r = one_or_none(s, f"select {_TAG} from machine_tag t join machine m on m.id = t.machine_id where t.id = :i",
                    i=tag_id)
    if r is None:
        raise StoreNotFound(f"machine_tag {tag_id} not found", details={"table": "machine_tag", "id": str(tag_id)})
    if r.revoked:
        raise StoreInvalidTransition("this label is already revoked", details={"id": str(tag_id)})
    rows(s, "update machine_tag set revoked = true, revoked_at = now(), revoked_by = :u where id = :i returning id",
         i=tag_id, u=s.user_id)
    r = one_or_none(s, f"select {_TAG} from machine_tag t join machine m on m.id = t.machine_id where t.id = :i",
                    i=tag_id)
    return _tag(r)


def reissue(s: TenantSession, machine_id: UUID) -> Tag:
    """Revoke the machine's live label (if any) and issue a new one."""
    require_visible(s, "machine", machine_id)
    old = _live_tag(s, machine_id)
    if old is not None:
        revoke(s, old.id)
    return issue(s, machine_id)


def resolve(s: TenantSession, token: str) -> Resolved:
    """Token from a scanned label -> its machine. Unknown, other tenant's and revoked tokens are not found."""
    tok = (token or "").strip()
    if not TOKEN_RE.fullmatch(tok):
        raise StoreNotFound("label not found", details={"reason": "unknown"})
    r = one_or_none(s, """
        select t.id as tag_id, t.revoked, m.id as machine_id, m.name as machine_name, l.id as line_id,
               l.name as line_name, p.id as plant_id, p.name as plant_name
        from machine_tag t join machine m on m.id = t.machine_id join line l on l.id = m.line_id
        join plant p on p.id = l.plant_id
        where t.token = :k""", k=tok)
    if r is None:
        raise StoreNotFound("label not found", details={"reason": "unknown"})
    if r.revoked:
        raise StoreNotFound("this label was revoked; print a new one from the line's labels page",
                            details={"reason": "revoked"})
    return Resolved(tag_id=r.tag_id, machine_id=r.machine_id, machine_name=r.machine_name, line_id=r.line_id,
                    line_name=r.line_name, plant_id=r.plant_id, plant_name=r.plant_name)


# ---- card -----------------------------------------------------------------------------------

_FIXES_SQL = """
select * from (
  select 'incident' as source, id, title, fix_text as fix, fault_code, resolved_at as done_at
  from incident where machine_id = :m and status in ('resolved', 'closed') and fix_text is not null
  union all
  select 'work_order' as source, id, coalesce(external_id, 'Work order') as title, description as fix,
         failure_code as fault_code, closed_at as done_at
  from work_order where machine_id = :m and closed_at is not null and wo_type = 'corrective'
    and description is not null
) x
order by done_at desc nulls last, id desc
limit 3
"""


def _spares(s: TenantSession, machine_id: UUID) -> list[Spare]:
    installed: dict[tuple[str, Optional[str]], list[str]] = {}
    for r in rows(s, "select raw_catalog_number from device where machine_id = :m order by id limit 2000",
                  m=machine_id):
        raw = (r.raw_catalog_number or "").strip()
        base, series = normalize_catalog_number(raw)
        if base:
            installed.setdefault((base, series), []).append(raw)
    keys = sorted(installed)[:MAX_SPARES]
    if not keys:
        return []
    stock = {(x.key.catalog_number, x.key.series): x
             for x in availability.for_catalog_numbers(s, [installed[k][0] for k in keys])}
    out = []
    for k in keys:
        st = stock.get(k)
        shelf = [r for r in (st.shelf if st else ()) if r.quantity > 0]
        out.append(Spare(catalog_number=k[0], series=k[1], raw_catalog_number=installed[k][0],
                         installed=len(installed[k]), on_shelf=sum(r.quantity for r in shelf),
                         locations=[(r.storeroom_name, r.bin) for r in shelf]))
    return out


def card(s: TenantSession, machine_id: UUID) -> Card:
    m = one_or_none(s, """
        select m.id, m.name, l.id as line_id, l.name as line_name, p.id as plant_id, p.name as plant_name
        from machine m join line l on l.id = m.line_id join plant p on p.id = l.plant_id where m.id = :m""",
                    m=machine_id)
    if m is None:
        raise StoreNotFound(f"machine {machine_id} not found", details={"table": "machine", "id": str(machine_id)})
    faults = [Fault(id=r.id, title=r.title, status=r.status, severity=r.severity, fault_code=r.fault_code,
                    started_at=r.started_at)
              for r in rows(s, "select id, title, status, severity, fault_code, started_at from incident "
                               "where machine_id = :m and status in ('open', 'monitoring') "
                               "order by severity, started_at desc, id limit 10", m=machine_id)]
    fixes = [Fix(source=r.source, id=r.id, title=r.title, fix=r.fix, fault_code=r.fault_code, done_at=r.done_at)
             for r in rows(s, _FIXES_SQL, m=machine_id)]
    sop_refs = [SopRef(id=r.id, title=r.title, kind=r.kind, fault_code=r.fault_code, version=r.version)
                for r in rows(s, "select id, title, kind, fault_code, version from sop where status = 'approved' "
                                 "and (machine_id = :m or (line_id = :l and machine_id is null)) "
                                 "order by machine_id nulls last, title, id limit 10", m=machine_id, l=m.line_id)]
    return Card(machine=MachineRef(id=m.id, name=m.name, line_id=m.line_id, line_name=m.line_name,
                                   plant_id=m.plant_id, plant_name=m.plant_name),
                open_faults=faults, fixes=fixes, spares=_spares(s, machine_id), sops=sop_refs,
                recent_logs=list_logs(s, machine_id, limit=5),
                line_main=line_members.card_sources(s, machine_id, limit=MAX_CARD_MAIN))


# ---- logs -----------------------------------------------------------------------------------

_LOG = ("id, client_id, machine_id, conflict_of, tag_id, note, voice_text, photo_ref, photo_media_type, "
        "photo_caption, parts_used, minutes, started_at, logged_at, stock_status, stock_note, stock_decided_by, "
        "stock_decided_at, logged_by, created_at")


def _log(r: Any) -> Log:
    parts = r.parts_used if isinstance(r.parts_used, list) else json.loads(r.parts_used or "[]")
    return Log(id=r.id, client_id=r.client_id, machine_id=r.machine_id, conflict_of=r.conflict_of, tag_id=r.tag_id,
               note=r.note, voice_text=r.voice_text, photo_ref=r.photo_ref, photo_media_type=r.photo_media_type,
               photo_caption=r.photo_caption, parts_used=parts, minutes=r.minutes, started_at=r.started_at,
               logged_at=r.logged_at, stock_status=r.stock_status, stock_note=r.stock_note,
               stock_decided_by=r.stock_decided_by, stock_decided_at=r.stock_decided_at, logged_by=r.logged_by,
               created_at=r.created_at)


def get_log(s: TenantSession, log_id: UUID) -> Log:
    r = one_or_none(s, f"select {_LOG} from floor_log where id = :i", i=log_id)
    if r is None:
        raise StoreNotFound(f"floor_log {log_id} not found", details={"table": "floor_log", "id": str(log_id)})
    return _log(r)


def list_logs(s: TenantSession, machine_id: UUID, *, limit: int = 50) -> list[Log]:
    """Newest logs of a machine first (conflict copies included: nothing is hidden)."""
    n = max(1, min(int(limit), 200))
    return [_log(r) for r in rows(s, f"select {_LOG} from floor_log where machine_id = :m "
                                     "order by logged_at desc, id desc limit :n", m=machine_id, n=n)]


def record_logs(s: TenantSession, logs: Sequence[LogIn]) -> SyncResult:
    """Store a batch from the phone's queue. Safe to retry; conflicts are kept as a second entry."""
    if len(logs) > MAX_BATCH:
        raise _bad("logs", f"at most {MAX_BATCH} logs per sync", limit=MAX_BATCH)
    prepared: list[tuple[LogIn, dict[str, Any], str]] = []
    seen: set[tuple[UUID, str]] = set()
    for p in logs:
        d = _cleaned(p)
        h = _hash(d)
        if (p.client_id, h) in seen:
            continue
        seen.add((p.client_id, h))
        prepared.append((p, d, h))
    machine_ids = sorted({d["machine_id"] for _, d, _ in prepared}, key=str)
    if machine_ids:
        visible = {r.id for r in rows(s, "select id from machine where id = any(:ids)", ids=machine_ids)}
        for mid in machine_ids:
            if mid not in visible:
                raise StoreNotFound(f"machine {mid} not found", details={"table": "machine", "id": str(mid)})
    accepted: list[Log] = []
    duplicates: list[UUID] = []
    conflicts: list[Log] = []
    for p, d, h in prepared:
        existing = rows(s, "select id, content_hash from floor_log where client_id = :c order by created_at, id",
                        c=p.client_id)
        if any(r.content_hash == h for r in existing):
            duplicates.append(p.client_id)
            continue
        conflict_of = existing[0].id if existing else None
        r = one_or_none(s, f"""
            insert into floor_log (id, tenant_id, machine_id, client_id, content_hash, conflict_of, tag_id, note,
                                   voice_text, photo_ref, photo_media_type, photo_caption, parts_used, minutes,
                                   started_at, logged_at, stock_status, logged_by)
            values (:id, :t, :machine_id, :client_id, :h, :conflict_of, :tag_id, :note, :voice_text, :photo_ref,
                    :photo_media_type, :photo_caption, cast(:parts as jsonb), :minutes, :started_at, :logged_at,
                    :stock, :u)
            on conflict (tenant_id, client_id, content_hash) do nothing
            returning {_LOG}""",
                        id=uuid7(), t=s.tenant_id, client_id=p.client_id, h=h, conflict_of=conflict_of,
                        parts=json.dumps(d["parts_used"]), stock="proposed" if d["parts_used"] else "none",
                        u=s.user_id, **{k: v for k, v in d.items() if k != "parts_used"})
        if r is None:                       # a concurrent sync stored the same entry first
            duplicates.append(p.client_id)
        elif conflict_of is None:
            accepted.append(_log(r))
        else:
            conflicts.append(_log(r))
    return SyncResult(accepted=accepted, duplicates=duplicates, conflicts=conflicts)


def stock_proposals(s: TenantSession, *, status: str = "proposed", cursor: Optional[str] = None,
                    limit: Optional[int] = None) -> Page[Log]:
    """Logs whose parts used wait for a person to accept or reject the stock change (oldest first)."""
    if status not in ("proposed", *STOCK_DECISIONS):
        raise _bad("status", "status must be proposed, accepted or rejected")
    return paged_by_id(s, "floor_stock", f"select {_LOG} from floor_log", ["stock_status = :st"], {"st": status},
                       cursor, limit, _log)


def decide_stock(s: TenantSession, log_id: UUID, decision: str, *, note: Optional[str] = None) -> Log:
    """Record a person's decision on a proposed stock change. Writes no stock: the storeroom import stays the
    source of the counts, so the decision is the record that someone checked."""
    if decision not in STOCK_DECISIONS:
        raise _bad("decision", "decision must be accepted or rejected", allowed=list(STOCK_DECISIONS))
    cur = get_log(s, log_id)
    if cur.stock_status != "proposed":
        raise StoreInvalidTransition(f"no proposed stock change on this log (status {cur.stock_status})",
                                     details={"id": str(log_id), "status": cur.stock_status})
    r = one_or_none(s, f"""
        update floor_log set stock_status = :d, stock_note = :n, stock_decided_by = :u, stock_decided_at = now()
        where id = :i and stock_status = 'proposed' returning {_LOG}""",
                    d=decision, n=_text(note, "note", MAX_CAPTION), u=s.user_id, i=log_id)
    if r is None:
        raise StoreInvalidTransition("this stock change was decided meanwhile", details={"id": str(log_id)})
    return _log(r)


__all__ = [
    "MAX_BATCH", "PHOTO_TYPES", "STOCK_DECISIONS", "TOKEN_RE", "Card", "Fault", "Fix", "Log", "LogIn", "MachineRef",
    "Resolved", "SopRef", "Spare", "SyncResult", "Tag", "card", "clean_parts", "content_hash", "decide_stock",
    "get_log", "issue", "list_for_line", "list_logs", "new_token", "print_line", "record_logs", "reissue", "resolve",
    "revoke", "stock_proposals", "validate_log",
]
