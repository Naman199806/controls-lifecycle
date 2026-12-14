"""Notifications that reach people (brief 204): digests.

* Daily per person (07:00 local): open, overdue, waiting for you, line book changes you must acknowledge. In the inbox
  for everyone with something in it; by email for people whose email mode is "digest only" or "assigned".
* Per team per shift (at each shift start): what the team carries into the shift. To the team's Teams/Slack channel,
  and by email to members whose email mode is "digest only". Restricted tickets are left out of team digests.
Empty digests are not sent. Counts come from the tickets table; no model words anything.
"""
from __future__ import annotations

from datetime import time
from typing import Any, Sequence

from store import notification_rules as R
from store.notification_events import Modes
from store.notifications import parse_schedule

from .events import _record_and_send, team_webhook, unsubscribe_link
from .timing import due, local_date

PERSON_AT = parse_schedule("line_daily", "daily 07:00")
EMAIL_DIGEST_MODES = ("digest", "assigned")


def _data(d: R.Digest, **extra: Any) -> dict[str, Any]:
    return {**d.data, **extra, "figures": [], "summary": [{"text": d.body.split("\n")[1] if "\n" in d.body else d.subject}]}


def person_digests(t: Any, recipients: Sequence[Any]) -> None:
    hits = {r.user_id: due(PERSON_AT, r.prefs.tz, t.now) for r in recipients}
    if not any(hits.values()):
        return
    tickets = t.events.open_tickets()
    signoffs = t.events.open_signoffs_by_team()
    teams_of = t.events.member_teams()
    modes = t.events.modes()
    live = t.configs()
    for r in recipients:
        hit = hits[r.user_id]
        if hit is None:
            continue
        _, period = hit
        today = local_date(t.now, r.prefs.tz)
        waiting_signoffs = sum(signoffs.get(tid, 0) for tid in teams_of.get(r.user_id, ()))
        extra = list(t.events.line_book_to_acknowledge(r.user_id))
        dig = R.build_person_digest(r.user_id, tickets, today, signoffs_waiting=waiting_signoffs, line_book=extra,
                                    app_url=t.app_url)
        if dig.empty:
            continue
        m = modes.get(r.user_id) or Modes()
        for ch in ("in_app", "email"):
            if ch == "email" and (ch not in live or R.mode_for(m.modes, "email") not in EMAIL_DIGEST_MODES):
                continue
            unsub = unsubscribe_link(t, t.tenant_id, r.user_id, "email") if ch == "email" else None
            body = dig.body + (f"\n\nStop these emails: {unsub}" if unsub else "")
            _record_and_send(t, kind="digest", ev_key=f"digest:person:{period}:{r.user_id}:{ch}", channel=ch,
                             user_id=r.user_id, subject=dig.subject, body=body, data=_data(dig, link="/tickets"),
                             status="sent" if ch == "in_app" else "pending", to=r.email if ch == "email" else None,
                             cfg=live.get(ch), unsub=unsub)


def _shift_start(shift: dict[str, Any]) -> str | None:
    s = str(shift.get("start") or "")
    try:
        h, m = s.split(":")
        time(int(h), int(m))
        return f"{int(h):02d}:{int(m):02d}"
    except ValueError:
        return None


def team_digests(t: Any, recipients: Sequence[Any]) -> None:
    teams = t.events.teams_with_shifts()
    plan = []
    for team in teams:
        for shift in team.shifts:
            start = _shift_start(shift)
            hit = due(parse_schedule("line_daily", f"daily {start}"), team.tz, t.now) if start else None
            if hit:
                plan.append((team, shift, hit[1]))
    if not plan:
        return
    tickets = [x for x in t.events.open_tickets() if not x.restricted]       # nothing restricted in a team message
    live = t.configs()
    modes = t.events.modes()
    by_user = {r.user_id: r for r in recipients}
    today_by_tz: dict[str, Any] = {}
    for team, shift, period in plan:
        today = today_by_tz.setdefault(team.tz, local_date(t.now, team.tz))
        mine = [x for x in tickets if x.team_id == team.id]
        dig = R.build_team_digest(team.name, str(shift.get("label") or shift.get("id") or "shift"), mine, today, t.app_url)
        if dig.empty:
            continue
        base = f"digest:team:{period}:{team.id}:{shift.get('id')}"
        for ch in R.TEAM_CHANNELS:
            cfg = live.get(ch)
            if cfg is not None:
                _record_and_send(t, kind="digest", ev_key=f"{base}:{ch}", channel=ch, user_id=None, subject=dig.subject,
                                 body=dig.body, data=_data(dig, link="/tickets", team_id=str(team.id)),
                                 status="pending", to=None, cfg=cfg, webhook_url=team_webhook(cfg, team.id))
        if "email" in live:
            for uid in team.members:
                r = by_user.get(uid)
                if r is None or R.mode_for((modes.get(uid) or Modes()).modes, "email") != "digest":
                    continue
                unsub = unsubscribe_link(t, t.tenant_id, uid, "email")
                body = dig.body + (f"\n\nStop these emails: {unsub}" if unsub else "")
                _record_and_send(t, kind="digest", ev_key=f"{base}:email:{uid}", channel="email", user_id=uid,
                                 subject=dig.subject, body=body, data=_data(dig, link="/tickets"), status="pending",
                                 to=r.email, cfg=live["email"], unsub=unsub)


__all__ = ["person_digests", "team_digests"]
