"""The identity a connection's source reports (brief 377): what the collector sends, what is kept, what is shown.

``rules.source_identity`` cleans and compares, ``rules.known_simulators`` names the simulators. It is what the device
claims, not a proof. A change is only noted: no value is held back and nothing is blocked. The identity (the serial
number above all) is plant data and is never logged.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Annotated, Any, Literal, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

#: two plant PCs that disagree would report a change each way every minute: a change straight back within this is not
#: told again
FLAP = timedelta(minutes=10)

_Text = Optional[Annotated[str, Field(max_length=2000)]]
_List = Annotated[list[Annotated[str, Field(max_length=2000)]], Field(max_length=200)]


class SourceIdentityIn(BaseModel):
    """As the source said it. Unknown fields are left aside, so a newer collector is never refused for them."""
    model_config = ConfigDict(extra="ignore")
    manufacturer: _Text = None
    product: _Text = None
    product_uri: _Text = None
    version: _Text = None
    serial: _Text = None
    certificate: _Text = None
    broker: _Text = None
    namespaces: _List = Field(default_factory=list)
    nodes: _List = Field(default_factory=list)


class SourceIdentityOut(BaseModel):
    """In the source's own words, as plain text."""
    manufacturer: Optional[str] = None
    product: Optional[str] = None
    product_uri: Optional[str] = None
    version: Optional[str] = None
    serial: Optional[str] = None
    certificate: Optional[str] = Field(default=None, description="SHA-256 of the server's own certificate")
    broker: Optional[str] = None
    namespaces: list[str] = Field(default_factory=list)
    nodes: list[str] = Field(default_factory=list)


class SimulatorOut(BaseModel):
    name: str
    source: str = Field(description="Where the simulator's own words are shown")


class IdentityChangeOut(BaseModel):
    kind: Literal["another_device", "software_updated", "certificate", "changed"]
    fields: list[str]
    at: datetime
    before: SourceIdentityOut


class ConnectionIdentityOut(BaseModel):
    reported: bool = Field(description="False: the collector has sent no identity (not yet, or an older collector)")
    identity: SourceIdentityOut
    first_seen: Optional[datetime] = None
    last_seen: Optional[datetime] = None
    simulator: Optional[SimulatorOut] = None
    change: Optional[IdentityChangeOut] = None


def _repo() -> Any:
    from store import source_identity
    return source_identity


def take(s: Any, connection_id: UUID, sent: SourceIdentityIn, now: datetime) -> None:
    """Keep what a heartbeat carried. A source that offers nothing is a normal answer and is kept as that."""
    from rules import source_identity as rule

    repo = _repo()
    new = rule.tidy(sent.model_dump())
    old = repo.get(s, connection_id)
    if old is None or not old.identity:
        repo.save(s, repo.Identity(connection_id, new, now if old is None or new else old.first_seen, now))
        return
    if not new:                                          # refused or late this time: what was known stands
        return
    change = rule.compare(old.identity, new)
    if change is None:
        repo.save(s, repo.Identity(connection_id, rule.merged(old.identity, new), old.first_seen, now, old.previous,
                                   old.changed_at, old.change_kind))
        return
    back = old.previous is not None and rule.compare(old.previous, new) is None and now - old.first_seen < FLAP
    repo.save(s, repo.Identity(connection_id, new, now, now, old.identity, old.changed_at if back else now,
                               change.kind))


def shown(identity: Optional[dict[str, Any]]) -> SourceIdentityOut:
    return SourceIdentityOut(**(identity or {}))


def simulator_of(identity: Optional[dict[str, Any]]) -> Optional[SimulatorOut]:
    from rules import known_simulators

    sim = known_simulators.match(identity)
    return None if sim is None else SimulatorOut(name=sim.name, source=sim.source)


def current(s: Any, connection_id: UUID) -> Optional[Any]:
    return _repo().get(s, connection_id)


def out(s: Any, connection_id: UUID) -> ConnectionIdentityOut:
    from rules import source_identity as rule

    row = current(s, connection_id)
    if row is None:
        return ConnectionIdentityOut(reported=False, identity=SourceIdentityOut())
    change = None
    if row.changed_at is not None and row.previous is not None:
        found = rule.compare(row.previous, row.identity)
        change = IdentityChangeOut(kind=row.change_kind, fields=list(found.fields) if found else [],
                                   at=row.changed_at, before=shown(row.previous))
    return ConnectionIdentityOut(reported=True, identity=shown(row.identity), first_seen=row.first_seen,
                                 last_seen=row.last_seen, simulator=simulator_of(row.identity), change=change)


__all__ = ["ConnectionIdentityOut", "SourceIdentityIn", "SourceIdentityOut", "current", "out", "shown",
           "simulator_of", "take"]
