"""Operator rounds (brief 218): the due list, recording a finished round, tickets for abnormal findings, compliance.

A template is an approved `rounds` section of a line or machine book (store.line_book); only its published versions are
ever used. Answers are judged here (store.rounds_rules), never trusted from the phone. Read-only toward plant systems."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping, Optional, Sequence
from uuid import UUID

from . import line_book, routing, tickets
from . import rounds_rules as R
from ._sql import execute, one_or_none, require_visible, rows
from .errors import StoreInvalidInput, StoreNotFound
from .session import TenantSession
from .walkdowns import uuid7

Person = tuple[UUID, str]

MAX_ROUNDS = 100
MAX_PERIODS = 200
MAX_OFFLINE_DAYS = 14
FUTURE_SLACK = timedelta(minutes=5)
MAX_COMPLIANCE_DAYS = 90
MAX_FINDINGS = 2000


def _bad(message: str, **details: Any) -> StoreInvalidInput:
    return StoreInvalidInput(message, details={"round_code": "ROUND_INVALID", **details})


def _json(v: Any) -> Any:
    return json.loads(v) if isinstance(v, str) else v


# ---- templates and schedules ----------------------------------------------------------------------------------------

_TEMPLATES = """
select s.id, s.title, s.version, s.content, p.kind as page_kind, p.plant_id, p.machine_id,
       coalesce(p.line_id, m.line_id) as line_id, l.name as line_name,
       r.frequency, r.team_id, r.tz, r.created_at as scheduled_at
  from book_section s
  join book_page p on p.id = s.page_id
  left join machine m on m.id = p.machine_id
  left join line l on l.id = coalesce(p.line_id, m.line_id)
  left join round_schedule r on r.section_id = s.id
 where s.type = 'rounds' and s.archived_at is null and p.archived_at is null and s.version > 0 and p.kind in ('line', 'machine')
"""


def _machines(s: TenantSession, line_id: UUID) -> list[Any]:
    return rows(s, "select id, name from machine where line_id = :l order by name", l=line_id)


def _match_machine(name: str, template: Any, machines: Sequence[Any]) -> tuple[Optional[UUID], str]:
    """The machine a checkpoint is at. A machine page's checkpoints are all at that machine."""
    if template.machine_id:
        return template.machine_id, next((m.name for m in machines if m.id == template.machine_id), name)
    hit = next((m for m in machines if m.name.strip().lower() == name.strip().lower()), None)
    return (hit.id, hit.name) if hit else (None, name)


def _template_rows(s: TenantSession, where: str = "", **params: Any) -> list[Any]:
    return rows(s, _TEMPLATES + where + " order by l.name, s.title limit :_lim", _lim=MAX_ROUNDS, **params)


def _checkpoint_dicts(s: TenantSession, t: Any, content: Mapping[str, Any]) -> list[dict[str, Any]]:
    machines = _machines(s, t.line_id)
    out = []
    for cp in R.checkpoints(content):
        mid, mname = _match_machine(cp.machine, t, machines)
        out.append({"id": cp.id, "label": cp.label, "type": cp.kind, "machine_id": mid, "machine_name": mname, "area": cp.area,
                    "unit": cp.unit, "min": cp.min, "max": cp.max, "choices": list(cp.choices), "normal": list(cp.normal),
                    "good_photo": cp.good_photo or None})
    return out


def _shifts(s: TenantSession, plant_id: UUID) -> list[dict[str, str]]:
    r = one_or_none(s, "select shifts from routing_setting where plant_id = :p", p=plant_id)
    return _json(r.shifts) if r else routing.DEFAULT_SHIFTS


def _periods(s: TenantSession, t: Any, since: datetime, until: datetime) -> list[R.Period]:
    """Periods of a scheduled template. Nothing before the schedule was made counts against anyone."""
    since = max(since, t.scheduled_at)
    if since >= until:
        return []
    return R.periods(t.frequency, _shifts(s, t.plant_id), t.tz, since, until)


def _finished(s: TenantSession, section_id: UUID, since: datetime) -> dict[datetime, datetime]:
    """period start -> when it was first finished."""
    got = rows(s, "select period_start, min(finished_at) as at from round_run where section_id = :i "
                  "and period_start >= :since group by period_start", i=section_id, since=since)
    return {r.period_start: r.at for r in got}


def list_rounds(s: TenantSession, plant_id: UUID, *, line_id: Optional[UUID] = None,
                now: Optional[datetime] = None) -> dict[str, Any]:
    """Every approved round of the plant (or line) with its checkpoints and the periods a phone needs for two days."""
    require_visible(s, "plant", plant_id)
    now = now or datetime.now(timezone.utc)
    teams = [{"id": t["id"], "name": t["name"]} for t in routing.config(s, plant_id)["teams"]]
    where, params = " and p.plant_id = :p", {"p": plant_id}
    if line_id:
        where += " and coalesce(p.line_id, m.line_id) = :l"
        params["l"] = line_id
    out = []
    for t in _template_rows(s, where, **params):
        cps = _checkpoint_dicts(s, t, _json(t.content))
        if not cps:
            continue
        periods = []
        if t.frequency:
            back = now - R.GRACE[t.frequency]
            done = _finished(s, t.id, back - timedelta(days=8))
            periods = [{"start": p.start, "end": p.end, "late_until": p.late_until, "finished_at": done.get(p.start)}
                       for p in _periods(s, t, back, now + timedelta(hours=48))]
        ids = sorted({c["machine_id"] for c in cps if c["machine_id"]}, key=str)
        out.append({"section_id": t.id, "title": t.title, "version": t.version, "page_kind": t.page_kind,
                    "line_id": t.line_id, "line_name": t.line_name, "machine_ids": ids,
                    "schedule": {"frequency": t.frequency, "team_id": t.team_id, "tz": t.tz} if t.frequency else None,
                    "checkpoints": cps, "periods": periods})
    return {"teams": teams, "rounds": out}


def set_schedule(s: TenantSession, section_id: UUID, *, frequency: str, team_id: Optional[UUID], tz: str) -> dict[str, Any]:
    if frequency not in R.FREQUENCIES:
        raise _bad("A round is done every shift, daily or weekly.")
    if R.zone(tz) is None:
        raise _bad("That time zone is not known.", tz=tz)
    got = _template_rows(s, " and s.id = :i", i=section_id)
    if not got:
        raise StoreNotFound(f"round {section_id} not found", details={"table": "book_section"})
    plant_id = got[0].plant_id
    if team_id and one_or_none(s, "select 1 as x from team where id = :t and plant_id = :p", t=team_id, p=plant_id) is None:
        raise _bad("That team is not in this plant.")
    execute(s, "insert into round_schedule (section_id, tenant_id, plant_id, frequency, team_id, tz) "
               "values (:s, :t, :p, :f, :tm, :tz) on conflict (section_id) do update set frequency = excluded.frequency, "
               "team_id = excluded.team_id, tz = excluded.tz, updated_at = now()",
            s=section_id, t=s.tenant_id, p=plant_id, f=frequency, tm=team_id, tz=tz)
    return {"frequency": frequency, "team_id": team_id, "tz": tz}


# ---- a finished round -----------------------------------------------------------------------------------------------

def _open_ticket(s: TenantSession, section_id: UUID, checkpoint_id: str, machine_id: Optional[UUID]) -> Optional[UUID]:
    """The ticket already open for this checkpoint, so a round done every shift does not make a ticket every shift."""
    r = one_or_none(s, "select f.ticket_id from round_finding f join ticket t on t.id = f.ticket_id "
                       "where f.section_id = :s and f.checkpoint_id = :c and f.machine_id is not distinct from cast(:m as uuid) "
                       "and t.status <> all(:closed) and not t.restricted order by f.found_at desc limit 1",
                    s=section_id, c=checkpoint_id, m=machine_id, closed=list(tickets.CLOSED))
    return r.ticket_id if r else None


def _ticket_for(s: TenantSession, t: Any, cp: R.Checkpoint, machine_id: Optional[UUID], machine_name: str,
                judged: R.Judged, note: str, by: Person, at: datetime) -> tuple[UUID, int, bool]:
    where = machine_name or cp.area or t.title
    limits = (f"Limits: {'' if cp.min is None else f'{cp.min:g}'} to {'' if cp.max is None else f'{cp.max:g}'} {cp.unit}".strip()
              if cp.kind == "reading" else "")
    said = "\n".join(x for x in (f"Round: {t.title}", f"Check: {cp.label}", f"Found: {judged.answer}", limits,
                                 f"Note: {note}" if note else "") if x)
    have = _open_ticket(s, t.id, cp.id, machine_id)
    if have is not None:
        got = tickets.add_comment(s, have, by, f"Found again on a round.\n{said}")
        return have, got["number"], False
    made = tickets.create(
        s, t.plant_id, title=f"{where}: {cp.label} ({judged.answer})"[:200], by=by, owner=by, description=said,
        line_id=t.line_id, machine_id=machine_id, source_label=f"Round: {t.title}"[:120],
        source={"kind": "round", "id": str(t.id), "label": f"Round: {t.title}"[:120], "href": f"/lines/{t.line_id}/rounds"})
    routing.route_ticket(s, made["id"], by, now=at)
    return made["id"], made["number"], True


def record_run(s: TenantSession, *, section_id: UUID, version: int, client_id: str, started_at: datetime,
               finished_at: datetime, period_start: Optional[datetime], scanned: bool,
               answers: Mapping[str, Mapping[str, Any]], by: Person, now: Optional[datetime] = None) -> dict[str, Any]:
    """Store one finished round and make (or add to) a ticket for every abnormal answer. A retry changes nothing."""
    now = now or datetime.now(timezone.utc)
    have = one_or_none(s, "select id from round_run where client_id = :c", c=client_id)
    if have is not None:
        return {"status": "duplicate", "run_id": have.id, "findings": []}
    got = _template_rows(s, " and s.id = :i", i=section_id)
    if not got:
        raise StoreNotFound(f"round {section_id} not found", details={"table": "book_section"})
    t = got[0]
    content = line_book.get_version(s, section_id, version)["content"]     # the version the phone used
    if finished_at > now + FUTURE_SLACK or finished_at < now - timedelta(days=MAX_OFFLINE_DAYS):
        raise _bad(f"The phone's clock or the queue is off: a round must be sent within {MAX_OFFLINE_DAYS} days.")
    try:
        checked = R.check_round(R.checkpoints(content), answers)
    except R.RoundAnswerError as e:
        raise _bad(str(e), checkpoint_id=e.checkpoint_id) from None
    period = None
    if t.frequency:
        period = R.period_for(_periods(s, t, finished_at - timedelta(days=9), finished_at + timedelta(seconds=1)),
                              period_start, finished_at)
    run_id = uuid7()
    execute(s, "insert into round_run (id, tenant_id, plant_id, section_id, version, period_start, team_id, client_id, started_at, "
               "finished_at, scanned, done_by, done_by_name, answers) values (:id, :t, :p, :s, :v, :ps, :tm, :c, :sa, :fa, :sc, "
               ":u, :un, cast(:a as jsonb))", id=run_id, t=s.tenant_id, p=t.plant_id, s=section_id, v=version,
            ps=period.start if period else None, tm=t.team_id, c=client_id, sa=min(started_at, finished_at), fa=finished_at,
            sc=scanned, u=by[0], un=by[1], a=json.dumps(dict(answers), default=str))
    machines = _machines(s, t.line_id)
    findings = []
    for cp, answer, judged in checked:
        if not judged.abnormal:
            continue
        mid, mname = _match_machine(cp.machine, t, machines)
        note = str(answer.get("note") or "").strip()[:R.MAX_NOTE]
        ticket_id, number, created = _ticket_for(s, t, cp, mid, mname, judged, note, by, finished_at)
        fid = uuid7()
        execute(s, "insert into round_finding (id, tenant_id, run_id, section_id, machine_id, checkpoint_id, label, answer, note, "
                   "photo_ref, ticket_id, found_at) values (:id, :t, :r, :s, :m, :c, :l, :a, :n, :ph, :tk, :at)",
                id=fid, t=s.tenant_id, r=run_id, s=section_id, m=mid, c=cp.id, l=cp.label, a=judged.answer, n=note or None,
                ph=answer.get("photo_ref"), tk=ticket_id, at=finished_at)
        findings.append({"id": fid, "checkpoint_id": cp.id, "label": cp.label, "ticket_id": ticket_id, "ticket_number": number,
                         "ticket_created": created, "photo_ref": answer.get("photo_ref")})
    return {"status": "saved", "run_id": run_id, "findings": findings}


# ---- compliance -----------------------------------------------------------------------------------------------------

def compliance(s: TenantSession, plant_id: UUID, *, line_id: Optional[UUID] = None, days: int = 14,
               now: Optional[datetime] = None, only_rounds: Optional[set] = None, holds: Any = None) -> dict[str, Any]:
    """Done, late and skipped per round and per team, and the abnormal findings per machine and checkpoint."""
    require_visible(s, "plant", plant_id)
    now = now or datetime.now(timezone.utc)
    days = max(1, min(days, MAX_COMPLIANCE_DAYS))
    since = now - timedelta(days=days)
    names = {r.id: r.name for r in rows(s, "select id, name from team where plant_id = :p", p=plant_id)}
    where, params = " and p.plant_id = :p", {"p": plant_id}
    if line_id:
        where += " and coalesce(p.line_id, m.line_id) = :l"
        params["l"] = line_id
    templates = _template_rows(s, where, **params)
    if only_rounds is not None:                       # the area filter (brief 346)
        templates = [t for t in templates if t.id in only_rounds]
    rounds, by_team = [], {}
    for t in templates:
        if not t.frequency:
            continue
        done = _finished(s, t.id, since - timedelta(days=8))
        hist = [{"start": p.start, "status": R.status(p, done.get(p.start), now), "finished_at": done.get(p.start)}
                for p in _periods(s, t, since, now)][-MAX_PERIODS:]
        statuses = [h["status"] for h in hist]
        team = names.get(t.team_id, "No team")
        by_team.setdefault(team, []).extend(statuses)
        rounds.append({"section_id": t.id, "title": t.title, "line_id": t.line_id, "line_name": t.line_name,
                       "frequency": t.frequency, "team_name": team, "totals": R.totals(statuses), "history": hist})
    ids = [t.id for t in templates]
    found = rows(s, "select f.section_id, f.checkpoint_id, f.machine_id, m.name as machine_name, f.label, f.answer, f.found_at, "
                    "f.ticket_id, k.number as ticket_number, k.status as ticket_status from round_finding f "
                    "left join machine m on m.id = f.machine_id left join ticket k on k.id = f.ticket_id "
                    "where f.section_id = any(:ids) and f.found_at >= :since order by f.found_at desc limit :n",
                 ids=ids, since=since, n=MAX_FINDINGS) if ids else []
    if holds is not None:
        found = [f for f in found if holds(f.machine_id)]
    links = rows(s, "select l.section_id, l.checkpoint_id, l.machine_id, l.ticket_id, l.project_id, k.number as ticket_number, "
                    "pr.title as project_title from round_trend_link l left join ticket k on k.id = l.ticket_id "
                    "left join project pr on pr.id = l.project_id where l.section_id = any(:ids) order by l.created_at",
                 ids=ids) if ids else []
    trends: dict[tuple[UUID, str, Optional[UUID]], dict[str, Any]] = {}
    for f in found:                                                   # newest first
        key = (f.section_id, f.checkpoint_id, f.machine_id)
        tr = trends.get(key)
        if tr is None:
            tr = trends[key] = {"section_id": f.section_id, "checkpoint_id": f.checkpoint_id, "machine_id": f.machine_id,
                                "machine_name": f.machine_name or "No machine", "label": f.label, "count": 0,
                                "last_answer": f.answer, "last_at": f.found_at, "weeks": [0] * ((days + 6) // 7),
                                "ticket_id": f.ticket_id, "ticket_number": f.ticket_number, "ticket_status": f.ticket_status,
                                "links": [{"ticket_id": x.ticket_id, "ticket_number": x.ticket_number,
                                           "project_id": x.project_id, "project_title": x.project_title}
                                          for x in links if (x.section_id, x.checkpoint_id, x.machine_id) == key]}
        tr["count"] += 1
        ago = min(len(tr["weeks"]) - 1, max(0, (now - f.found_at).days // 7))
        tr["weeks"][len(tr["weeks"]) - 1 - ago] += 1                  # oldest week first
    return {"days": days, "rounds": rounds,
            "teams": [{"team_name": n, "totals": R.totals(v)} for n, v in sorted(by_team.items())],
            "trends": sorted(trends.values(), key=lambda x: (-x["count"], x["machine_name"], x["label"]))}


def link_trend(s: TenantSession, *, section_id: UUID, checkpoint_id: str, machine_id: Optional[UUID],
               ticket_id: Optional[UUID], project_id: Optional[UUID], by: Person) -> None:
    if (ticket_id is None) == (project_id is None):
        raise _bad("Link a ticket or a project.")
    require_visible(s, "book_section", section_id)
    if machine_id:
        require_visible(s, "machine", machine_id)
    if ticket_id:
        tickets.get(s, ticket_id)          # 404 for a ticket the caller may not open
    else:
        require_visible(s, "project", project_id)
    execute(s, "insert into round_trend_link (id, tenant_id, section_id, machine_id, checkpoint_id, ticket_id, project_id, created_by) "
               "values (:id, :t, :s, :m, :c, :tk, :pj, :u)", id=uuid7(), t=s.tenant_id, s=section_id, m=machine_id,
            c=checkpoint_id, tk=ticket_id, pj=project_id, u=by[0])
