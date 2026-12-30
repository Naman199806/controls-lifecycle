"""What was found in the values stays (brief 380). Raw values go after the company's setting; a changeover found in them
is stored once it can no longer change, with the rule used and the values it came from, so it is still there afterwards.
The detection itself is ``rules.changeovers``; this says which stretch is read, what is stored and what the page reads.

The store is passed in (``store.changeovers``): the API and the worker read and write the same way.

* The hourly job stores a day at a time, from where it got to. Its first run works out what the raw values still show.
* Before the daily job removes values, the stretch they cover is worked out once more, with the stops and reasons of
  that day (``settle``).
* A late upload, a corrected clock or new settings move "complete up to" back; a changeover reason given to a stop of
  the last two weeks is noticed by comparing the stops. From there on the page reads the values again.
* Nothing that starts before the removal line is ever replaced.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Mapping, Optional, Sequence
from uuid import UUID

from . import changeovers as rules
from . import source_clock

STEP = timedelta(days=1)                  # one transaction's worth of the job
CONTEXT = timedelta(hours=24)             # read before a stretch: the output that ran up to its first changeover
NOTICE = timedelta(days=14)               # stops compared for a reason given after the changeover was stored
MAX_STEPS = 400                           # more than a raw setting can hold
END_RULE = ("Starts at the last good part of the old product; ends at the first good part of the new product made at "
            "{pct:g}% or more of the ideal rate, held for {sustain:g} minutes.")


def rule_text(setting: Optional[Mapping[str, Any]]) -> str:
    st = setting or {}
    return END_RULE.format(pct=st.get("target_pct") or 90, sustain=st.get("sustain_minutes") or 5)


def config(setting: Optional[Mapping[str, Any]]) -> rules.Settings:
    if not setting:
        return rules.Settings(ideal_rate_per_min=1)
    return rules.Settings(ideal_rate_per_min=setting["ideal_rate_per_min"], target_pct=setting["target_pct"],
                          sustain_minutes=setting["sustain_minutes"], ideal_by_product=setting["ideal_by_product"])


def _events(products: Sequence[tuple[datetime, Any]]) -> list[rules.ProductEvent]:
    return [rules.ProductEvent(t, str(int(v)) if isinstance(v, float) and v.is_integer() else str(v))
            for t, v in products if v is not None]


def _counts(counts: Sequence[tuple[datetime, Any]]) -> list[rules.Sample]:
    return [rules.Sample(t, float(v)) for t, v in counts if isinstance(v, (int, float))]


def detect(data: Mapping[str, Any], now: datetime) -> list[rules.Changeover]:
    st = data.get("setting")
    stops = [rules.ChangeStop(x["id"], x["start"], x["end"]) for x in data.get("stops", [])]
    # without a setting there is no rate, so stop-only changeovers cannot be timed (counts stay empty)
    return rules.detect(_events(data.get("products", [])), _counts(data.get("counts", [])) if st else [], stops,
                        config(st), now=now)


def settled_at(c: rules.Changeover, cfg: rules.Settings) -> datetime:
    """When this changeover can no longer change: its end, or the longest one may last when it has none."""
    return c.end if c.status == "done" else c.start + timedelta(hours=cfg.max_hours)


def came_from(c: rules.Changeover, data: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The values a changeover's times and products were worked out from: the product tag's last value before it and
    its changes during it, and the counter either side of the start and of the end."""
    until = c.end or c.start + timedelta(hours=config(data.get("setting")).max_hours)
    events = sorted(_events(data.get("products", [])), key=lambda e: e.ts)
    product = [e for e in events if e.ts < c.start][-1:]
    for e in events:
        if c.start <= e.ts <= until and (not product or product[-1].product != e.product):
            product.append(e)
    counts = sorted(_counts(data.get("counts", [])), key=lambda x: x.ts) if data.get("setting") else []
    used = [x for x in counts if x.ts <= c.start][-2:]
    if c.end is not None:
        held = c.end + timedelta(minutes=data["setting"]["sustain_minutes"])
        at_rate = [x for x in counts if c.end <= x.ts <= held]
        used += at_rate[:1] + at_rate[1:][-1:]           # where it began to run at rate, and where that had held
    return ([{"signal": "product", "at": e.ts.isoformat(), "value": e.product} for e in product[:6]]
            + [{"signal": "count", "at": x.ts.isoformat(), "value": f"{x.value:g}"} for x in used])


def as_found(c: rules.Changeover, data: Mapping[str, Any]) -> dict[str, Any]:
    """One detected changeover in the shape a stored row is read back in."""
    return {"from_product": c.from_product, "to_product": c.to_product, "started_at": c.start, "ended_at": c.end,
            "settled_at": settled_at(c, config(data.get("setting"))), "status": c.status, "trigger_kind": c.trigger,
            "stop_ids": list(c.stop_ids), "rule": rule_text(data.get("setting")), "came_from": came_from(c, data)}


def hour_of(ts: datetime) -> datetime:
    return ts.replace(minute=0, second=0, microsecond=0)


def _reach(cfg: rules.Settings) -> timedelta:
    return timedelta(hours=cfg.max_hours + 1)


# ---- reading --------------------------------------------------------------------------------------------------------

def _values(db: Any, s: Any, cid: UUID, address: Optional[str], fix: Any, since: datetime, until: datetime,
            every: bool) -> list[tuple[datetime, Any]]:
    """One tag's values in [since, until) and the one in force before them, in the time the stops are shown in."""
    if not address:
        return []
    c = source_clock.of(fix)
    reach = timedelta(seconds=abs(c.seconds)) if c else timedelta(0)
    got = list(db.signals(s, cid, address, since - reach, until + reach, every=every))
    before = db.value_before(s, cid, address, since - reach)
    if before is not None:
        got.insert(0, before)
    if c is None:
        return got
    return sorted(((c.apply(t), v) for t, v in got), key=lambda x: x[0])


def read(db: Any, s: Any, line: Mapping[str, Any], line_id: UUID, setting: Mapping[str, Any], fix: Any,
         since: datetime, until: datetime, *, every: bool = True) -> dict[str, Any]:
    """What detection needs for [since, until)."""
    cid = UUID(str(setting["connection_id"]))
    return {"setting": dict(setting),
            "products": _values(db, s, cid, setting.get("product_address"), fix, since, until, every),
            "counts": _values(db, s, cid, setting.get("count_address"), fix, since, until, every),
            "stops": db.changeover_stops(s, line_id, line["plant_id"], since, until)}


def marks(db: Any, s: Any, line: Mapping[str, Any], line_id: UUID, upto: datetime,
          floor: Optional[datetime]) -> list[list[Any]]:
    """The changeover stops of the two weeks before `upto`: [id, start, end]."""
    since = max(upto - NOTICE, floor) if floor else upto - NOTICE
    return [[x["id"], x["start"].isoformat(), x["end"].isoformat() if x["end"] else None]
            for x in db.changeover_stops(s, line_id, line["plant_id"], since, upto) if since <= x["start"] < upto]


def complete_upto(db: Any, s: Any, line: Mapping[str, Any], line_id: UUID, upto: Optional[datetime],
                  stored: Sequence[Sequence[Any]], floor: Optional[datetime]) -> Optional[datetime]:
    """`upto`, moved back when a changeover stop before it is not as it was when the rows were stored."""
    if upto is None:
        return None
    if floor is not None and upto <= floor:
        return floor
    now_ = {tuple(x) for x in marks(db, s, line, line_id, upto, floor)}
    since = max(upto - NOTICE, floor) if floor else upto - NOTICE
    then = {tuple(x) for x in stored if since <= datetime.fromisoformat(x[1]) < upto}   # it may have moved back since
    changed = [datetime.fromisoformat(x[1]) for x in now_ ^ then]
    if not changed:
        return upto
    back = hour_of(min(changed) - timedelta(hours=config(None).max_hours))
    return min(upto, max(back, floor) if floor else back)


def _overlaps(c: Mapping[str, Any], row: Mapping[str, Any]) -> bool:
    return c["started_at"] <= (row["ended_at"] or row["started_at"]) and (c["ended_at"] or c["started_at"]) >= row["started_at"]


def page(db: Any, s: Any, line: Mapping[str, Any], line_id: UUID, setting: Mapping[str, Any], since: datetime,
         now: datetime) -> list[dict[str, Any]]:
    """The changeovers from `since`: the stored ones, and what the values held show after them. Each says whether the
    raw readings around it are still there (``raw_removed``)."""
    fix, floor = db.clock(s, UUID(str(setting["connection_id"])))
    upto, then = db.found_state(s, line_id)
    upto = complete_upto(db, s, line, line_id, upto, then, floor)
    out = db.stored(s, line_id, since, upto)
    cfg = config(setting)
    tail = upto is not None and upto > since
    data = read(db, s, line, line_id, setting, fix, upto - _reach(cfg) - CONTEXT if tail else since, now, every=tail)
    for c in detect(data, now):
        got = as_found(c, data)
        if (c.start < since or (tail and got["settled_at"] < upto) or (floor and got["settled_at"] < floor)
                or any(_overlaps(got, row) for row in out if not tail or not row.get("held", True))):
            continue
        out.append(got)
    seen: dict[datetime, dict[str, Any]] = {}
    for x in out:
        seen.setdefault(x["started_at"], x)
    return [{**x, "raw_removed": floor is not None and x["started_at"] < floor} for _, x in sorted(seen.items())]


# ---- storing --------------------------------------------------------------------------------------------------------

def _store_stretch(db: Any, s: Any, tenant_id: UUID, line: Mapping[str, Any], line_id: UUID,
                   setting: Mapping[str, Any], fix: Any, floor: Optional[datetime], since: datetime, until: datetime,
                   upto: datetime, now: datetime) -> None:
    """Store what settled in [since, until); the rows are then complete up to `upto`."""
    cfg = config(setting)
    data = read(db, s, line, line_id, setting, fix, since - _reach(cfg) - CONTEXT, until + _reach(cfg))
    items = [x for x in (as_found(c, data) for c in detect(data, now)) if since <= x["settled_at"] < until]
    db.replace_found(s, tenant_id, line_id, UUID(str(setting["connection_id"])), since, until, items,
                     marks(db, s, line, line_id, upto, floor))
    if upto != until:
        db.keep_upto(s, line_id, upto)


def _start(db: Any, s: Any, setting: Mapping[str, Any], floor: Optional[datetime]) -> Optional[datetime]:
    if floor is not None:
        return floor
    tags = [a for a in (setting.get("product_address"), setting.get("count_address")) if a]
    first = db.oldest_value(s, UUID(str(setting["connection_id"])), tags) if tags else None
    return None if first is None else hour_of(first)


def step(db: Any, s: Any, tenant_id: UUID, line_id: UUID, now: datetime) -> bool:
    """Store the next day of a line's changeovers. True while there is more to do; the caller commits each step."""
    setting = db.get_setting(s, line_id)
    if not setting or not setting.get("connection_id"):
        return False
    line = db.line_ref(s, line_id)
    upto, then = db.lock_state(s, tenant_id, line_id)
    fix, floor = db.clock(s, UUID(str(setting["connection_id"])))
    end = hour_of(now)
    since = complete_upto(db, s, line, line_id, upto, then, floor) or _start(db, s, setting, floor)
    if since is None or since >= end:
        return False
    until = min(since + STEP, end)
    _store_stretch(db, s, tenant_id, line, line_id, setting, fix, floor, since, until, until, now)
    return until < end


def settle(db: Any, s: Any, tenant_id: UUID, line_id: UUID, removing: datetime, now: datetime) -> None:
    """Before the values older than `removing` (the source's time) go: work out once more everything that needs them."""
    setting = db.get_setting(s, line_id)
    if not setting or not setting.get("connection_id"):
        return
    line = db.line_ref(s, line_id)
    upto, _then = db.lock_state(s, tenant_id, line_id)
    fix, floor = db.clock(s, UUID(str(setting["connection_id"])))
    since = _start(db, s, setting, floor)
    if since is None:
        return
    c = source_clock.of(fix)
    cfg = config(setting)
    end = min((c.apply(removing) if c else removing) + _reach(cfg), hour_of(now))
    for _ in range(MAX_STEPS):
        if since >= end:
            break
        until = min(since + STEP, end)
        upto = until if upto is None else max(upto, until)
        _store_stretch(db, s, tenant_id, line, line_id, setting, fix, floor, since, until, upto, now)
        since = until


__all__ = ["END_RULE", "as_found", "came_from", "complete_upto", "config", "detect", "page", "read", "rule_text",
           "settle", "settled_at", "step"]
