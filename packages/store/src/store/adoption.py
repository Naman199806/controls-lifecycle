"""Adoption signals (brief 148): read-only queries over records we already keep. No table of its own, no writes.

For one line and a window this reads:

* stops: unplanned `downtime_event` rows of the line (the plant's own stop log, brief 75);
* uses, each with a channel, a kind, the person (when known) and the machine:
    - `answer_record` (troubleshooting opened / a question answered): `voice` -> phone, any other feature -> app;
    - `answer_feedback` (an answer confirmed or rejected): app;
    - `incident` opened and `incident_event` written by a person (troubleshooting, or a fix when the event is an
      action / part used / has a result): app;
    - `floor_log` (a fix or note logged at the machine from the floor app): floor tablet;
    - `chat_log` (a question in a Slack / Teams channel mapped to the line): chat, with no person (the log keeps a
      display name only, which is not matched to anyone). A `failed` or `unmapped` question is a channel failure;
* members: the line list (`line_member`) with role and the day each person was added, contractors past their end
  date left out;
* who on the list used Racklore before the window, whether the line has a Slack / Teams channel, the line's shift
  calendar, and whether the caller may see the coaching view (`line_can_manage`: company owners/admins and the
  line's owners).

Every query runs inside the caller's tenant (RLS) and is bounded by `MAX_ROWS` per source. Read-only toward the plant.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Optional
from uuid import UUID

from ._sql import require_visible, rows
from .session import TenantSession

MAX_ROWS = 20_000            # per source and window: a line logs far fewer stops / uses in 92 days


@dataclass(frozen=True)
class StopRec:
    id: str                  # "downtime:<uuid>"
    started_at: datetime
    ended_at: Optional[datetime]
    machine_id: Optional[str]


@dataclass(frozen=True)
class UseRec:
    id: str                  # "<source>:<uuid>", e.g. "answer:...", "floor:...", "chat:..."
    at: datetime
    kind: str                # troubleshoot | answer_rated | fix_logged
    channel: str             # app | phone | chat | floor
    user_id: Optional[str]
    machine_id: Optional[str]
    ok: bool = True


@dataclass(frozen=True)
class MemberRec:
    user_id: str
    display_name: str
    role: str
    joined_at: datetime


@dataclass(frozen=True)
class LineAdoptionData:
    line_id: UUID
    stops: list[StopRec]
    uses: list[UseRec]
    members: list[MemberRec]
    ever_used: set[str]              # members with any use before the uses window
    chat_channel: bool
    calendar_tz: Optional[str]
    calendar_shifts: Optional[list[dict[str, Any]]]
    can_coach: bool


def _s(v: Any) -> Optional[str]:
    return None if v is None else str(v)


_MACHINES = "select id from machine where line_id = :l"

_USES_SQL = f"""
  select * from (
    select 'answer:' || a.id::text as id, a.created_at as at, 'troubleshoot' as kind,
           case when a.feature = 'voice' then 'phone' else 'app' end as channel,
           a.created_by as user_id, a.machine_id, true as ok
      from answer_record a
     where (a.line_id = :l or a.machine_id in ({_MACHINES})) and a.created_at >= :a and a.created_at < :b
    union all
    select 'feedback:' || f.id::text, f.updated_at, 'answer_rated', 'app', f.created_by, a.machine_id, true
      from answer_feedback f join answer_record a on a.id = f.answer_id
     where (a.line_id = :l or a.machine_id in ({_MACHINES})) and f.updated_at >= :a and f.updated_at < :b
    union all
    select 'incident:' || i.id::text, i.created_at, 'troubleshoot', 'app', i.opened_by, i.machine_id, true
      from incident i
     where i.line_id = :l and i.opened_by is not null and i.created_at >= :a and i.created_at < :b
    union all
    select 'incident_event:' || e.id::text, e.ts,
           case when e.kind in ('action', 'part_used') or e.result is not null then 'fix_logged' else 'troubleshoot' end,
           'app', e.author_id, i.machine_id, true
      from incident_event e join incident i on i.tenant_id = e.tenant_id and i.id = e.incident_id
     where i.line_id = :l and e.author_id is not null and e.kind <> 'ai_suggestion' and e.ts >= :a and e.ts < :b
    union all
    select 'floor:' || f.id::text, f.logged_at, 'fix_logged', 'floor', f.logged_by, f.machine_id, true
      from floor_log f
     where f.machine_id in ({_MACHINES}) and f.conflict_of is null and f.logged_at >= :a and f.logged_at < :b
    union all
    select 'chat:' || c.id::text, c.created_at, 'troubleshoot', 'chat', null::uuid, c.machine_id,
           c.status not in ('failed', 'unmapped')
      from chat_log c
     where c.line_id = :l and c.created_at >= :a and c.created_at < :b
  ) u
  order by at, id
  limit :n"""

_EVER_SQL = f"""
  select distinct u from (
    select created_by as u from answer_record where created_by = any(:users) and created_at < :a
    union all select created_by from answer_feedback where created_by = any(:users) and updated_at < :a
    union all select opened_by from incident where opened_by = any(:users) and created_at < :a
    union all select author_id from incident_event where author_id = any(:users) and ts < :a
    union all select logged_by from floor_log where logged_by = any(:users) and logged_at < :a
  ) x"""


def line_data(s: TenantSession, line_id: UUID, *, since: datetime, until: datetime, uses_since: datetime,
              uses_until: datetime) -> LineAdoptionData:
    """Stops started in [since, until), uses in [uses_since, uses_until), and the line's members and settings."""
    require_visible(s, "line", line_id)
    stops = [StopRec(id=f"downtime:{r.id}", started_at=r.started_at, ended_at=r.ended_at, machine_id=_s(r.machine_id))
             for r in rows(s, """select id, started_at, ended_at, machine_id from downtime_counted
                                  where line_id = :l and not planned and started_at >= :a and started_at < :b
                                  order by started_at, id limit :n""", l=line_id, a=since, b=until, n=MAX_ROWS)]
    uses = [UseRec(id=r.id, at=r.at, kind=r.kind, channel=r.channel, user_id=_s(r.user_id),
                   machine_id=_s(r.machine_id), ok=bool(r.ok))
            for r in rows(s, _USES_SQL, l=line_id, a=uses_since, b=uses_until, n=MAX_ROWS)]
    members = [MemberRec(user_id=str(r.user_id), display_name=r.display_name, role=r.role, joined_at=r.created_at)
               for r in rows(s, """select user_id, display_name, role, created_at from line_member
                                    where line_id = :l and (until is null or until >= current_date)
                                    order by display_name, user_id""", l=line_id)]
    ever: set[str] = set()
    if members:
        ever = {str(r.u) for r in rows(s, _EVER_SQL, users=[UUID(m.user_id) for m in members], a=uses_since)}
    chat = bool(rows(s, """select 1 from chat_install ci, jsonb_each(ci.channel_lines) e
                            where ci.status = 'active' and e.value->>'line_id' = :l limit 1""", l=str(line_id)))
    cal = rows(s, "select tz, shifts from line_shift_calendar where line_id = :l", l=line_id)
    shifts = None
    if cal:
        shifts = cal[0].shifts if not isinstance(cal[0].shifts, str) else json.loads(cal[0].shifts)
    coach = bool(rows(s, "select line_can_manage(:t, :l) as ok", t=s.tenant_id, l=line_id)[0].ok)
    return LineAdoptionData(line_id=line_id, stops=stops, uses=uses, members=members, ever_used=ever,
                            chat_channel=chat, calendar_tz=cal[0].tz if cal else None, calendar_shifts=shifts,
                            can_coach=coach)


__all__ = ["LineAdoptionData", "MAX_ROWS", "MemberRec", "StopRec", "UseRec", "line_data"]
