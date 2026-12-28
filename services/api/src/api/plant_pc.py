"""The plant PC's own facts, their rules and our notices (brief 367).

The heartbeat's ``pc`` block is checked against ``rules.plant_pc`` and kept per site with its open problems. Our side is
told once per problem through the ops alert sinks (and once more when it is fixed); the plant's admins are told by the
worker's alert step, from the same rows. Read-only toward the plant.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Literal, Optional

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field
from rules import plant_pc as rules

from .core.telemetry_rules import PAGE, WARN, Alert

STALE_AFTER = timedelta(minutes=10)          # older than this says nothing about "fine"
FORGET_AFTER = timedelta(days=7)             # a PC silent this long was most likely taken out

_BYTES = Field(None, ge=0, le=2**62)


class PlantPcStartIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    at: AwareDatetime
    why: Literal["update", "power", "crash", "restart", "first"]


class PlantPcIn(BaseModel):
    """About the PC and our collector only. Every field is listed in docs/security/data-flow.md, with why."""
    model_config = ConfigDict(extra="forbid")
    disk_free_bytes: Optional[int] = _BYTES
    disk_shrink_bytes_per_day: Optional[float] = Field(None, allow_inf_nan=False, ge=0, le=2**62)
    memory_bytes: Optional[int] = _BYTES
    starts: Optional[list[PlantPcStartIn]] = Field(None, max_length=100)
    windows_up_s: Optional[int] = Field(None, ge=0, le=10**10)
    restart_pending: Optional[bool] = None
    service_start: Optional[Literal["automatic", "delayed", "manual", "disabled", "not_installed"]] = None
    utc_offset_min: int = Field(0, ge=-840, le=840)


class PlantPcProblemOut(BaseModel):
    kind: Literal["disk", "restarts", "service"]
    code: str
    urgent: bool
    message: str
    values: dict[str, Any]
    since: datetime


class PlantPcOut(BaseModel):
    site: str
    state: Literal["not_reported", "ok", "problem"]
    reported_at: Optional[datetime]
    problems: list[PlantPcProblemOut]


def facts_of(data: dict[str, Any]) -> rules.PcFacts:
    """The stored (JSON) facts as the rules take them."""
    starts = data.get("starts")
    return rules.PcFacts(**{**data, "starts": None if starts is None else tuple(
        rules.Start(datetime.fromisoformat(x["at"]), x["why"]) for x in starts)})


def view(row: Any, now: datetime) -> PlantPcOut:
    """What both pages show for one site. A PC that stopped reporting is never "ok"."""
    if now - row.reported_at > FORGET_AFTER:
        return PlantPcOut(site=row.site, state="not_reported", reported_at=None, problems=[])
    problems = [PlantPcProblemOut(kind=kind, code=k["code"], urgent=k["urgent"], values=k["values"],
                                  message=rules.message(rules.as_problem(kind, k)), since=k["opened_at"])
                for kind, k in sorted(row.problems.items(), key=lambda kv: (not kv[1]["urgent"], kv[0]))]
    if problems:
        state = "problem"
    elif now - row.reported_at <= STALE_AFTER and rules.measured(facts_of(row.facts)):
        state = "ok"
    else:
        state = "not_reported"
    return PlantPcOut(site=row.site, state=state, reported_at=row.reported_at, problems=problems)


def _alert(tenant_id: str, site: str, p: rules.Problem, now: datetime) -> Alert:
    return Alert(f"plant_pc:{tenant_id}:{site}:{p.kind}", f"plant_pc_{p.kind}", PAGE if p.urgent else WARN,
                 f"Site {site} plant PC: {rules.message(p)}", tenant_id=tenant_id, site=site, since=now)


def record(store: Any, session: Any, tenant_id: str, site: str, body: PlantPcIn,
           now: datetime) -> list[tuple[Alert, str]]:
    """Keep the facts and track the problems. Returns what to send our side, after the transaction committed."""
    row = store.lock(session, site, at=now)
    if row is None:
        return []
    facts = body.model_dump(mode="json", exclude_none=True)
    got = rules.track(row.problems, facts_of(facts), now)
    store.save(session, site, reported_at=now, facts=facts, problems=got.open)
    return ([(_alert(tenant_id, site, p, now), "firing") for p in got.tell]
            + [(_alert(tenant_id, site, p, now), "resolved") for p in got.cleared])
