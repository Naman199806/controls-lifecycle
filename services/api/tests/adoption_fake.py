"""In-memory stand-in for store.adoption (brief 148): the same LineAdoptionData shape, filtered by the same windows.
Shared by the route and e2e tests. The real queries are covered in packages/store/tests/test_adoption_db.py."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Optional
from uuid import UUID

from store import adoption as real
from store.errors import StoreNotFound


@dataclass
class FakeLine:
    stops: list = field(default_factory=list)
    uses: list = field(default_factory=list)
    members: list = field(default_factory=list)
    chat_channel: bool = False
    calendar_tz: Optional[str] = None
    calendar_shifts: Optional[list] = None
    coaches: set = field(default_factory=set)        # user ids that may see the coaching view


class FakeAdoption:
    LineAdoptionData = real.LineAdoptionData
    StopRec, UseRec, MemberRec = real.StopRec, real.UseRec, real.MemberRec

    def __init__(self):
        self.lines: dict[tuple[str, str], FakeLine] = {}      # (tenant, line) -> data

    def line(self, tenant, line_id) -> FakeLine:
        return self.lines.setdefault((str(tenant), str(line_id)), FakeLine())

    def line_data(self, s, line_id: UUID, *, since: datetime, until: datetime, uses_since: datetime,
                  uses_until: datetime) -> real.LineAdoptionData:
        got = self.lines.get((str(s.tenant_id), str(line_id)))
        if got is None:
            raise StoreNotFound(f"line {line_id} not found", details={"table": "line", "id": str(line_id)})
        ever = {u.user_id for u in got.uses if u.ok and u.user_id and u.at < uses_since}
        return real.LineAdoptionData(
            line_id=line_id, stops=[x for x in got.stops if since <= x.started_at < until],
            uses=[u for u in got.uses if uses_since <= u.at < uses_until], members=list(got.members),
            ever_used={m.user_id for m in got.members} & ever, chat_channel=got.chat_channel,
            calendar_tz=got.calendar_tz, calendar_shifts=got.calendar_shifts,
            can_coach=str(s.user_id) in {str(c) for c in got.coaches})


def stop(n: int, at: datetime, machine: str = "m1", minutes: int = 20) -> real.StopRec:
    return real.StopRec(id=f"downtime:{n}", started_at=at, ended_at=at + timedelta(minutes=minutes), machine_id=machine)


def use(n: str, at: datetime, *, user: Optional[str] = "u-ana", channel: str = "app", kind: str = "troubleshoot",
        machine: Optional[str] = "m1", ok: bool = True) -> real.UseRec:
    return real.UseRec(id=f"{channel}:{n}", at=at, kind=kind, channel=channel, user_id=user, machine_id=machine, ok=ok)


def member(user: str, name: str, role: str, joined: datetime) -> real.MemberRec:
    return real.MemberRec(user_id=user, display_name=name, role=role, joined_at=joined)
