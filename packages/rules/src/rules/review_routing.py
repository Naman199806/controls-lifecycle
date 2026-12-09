"""Review routing for line main (brief 121): who reviews a change, who covers an owner who is away. Deterministic.

Every line has stewards: one owner, at least one backup, optional reviewers. A change request to line main is
routed by fixed rules, never by an LLM:

* ``REVIEW-ROUTE-1``: the owner reviews. When the owner is away (``away_from`` .. ``away_until``, inclusive),
  the first backup who is not away covers; with no backup available, a reviewer. Anyone on the steward list who
  is not away may approve; the author never approves their own change.
* ``REVIEW-SAFETY-1``: content that touches safety (lockout/tagout, guarding, interlocks, e-stops, light curtains,
  safety relays, zero energy) always needs the line owner or a steward marked as a safety reviewer. A backup
  covering for the owner may approve it only if that backup is a safety reviewer. With nobody qualified and
  present, the change waits ("unrouted"); it is never approved by someone else.
* Warnings: a line with no backup ("reviews wait on one person") and a line with no owner.

``safety_content`` decides whether content touches safety from its kind, tags and whole words of its text
(sources: OSHA 29 CFR 1910.147 control of hazardous energy; 29 CFR 1910.212 machine guarding; ISO 13850
emergency stop). It errs on the side of "safety": a false hit only asks for the owner or a safety reviewer.
"""
from __future__ import annotations

import re
from datetime import date
from typing import Literal, Optional, Sequence

from pydantic import BaseModel, ConfigDict, Field

ROUTING_VERSION = "review-routing-1.0.0"
ROUTING_SOURCE = f"Review routing {ROUTING_VERSION} (packages/rules/src/rules/review_routing.py)"
SAFETY_SOURCE = ("OSHA 29 CFR 1910.147 (control of hazardous energy), 29 CFR 1910.212 (machine guarding), "
                 "ISO 13850 (emergency stop)")
NO_BACKUP = "No backup steward: reviews and questions wait on one person. Add a backup."
NO_OWNER = "No line owner: add an owner so changes have a named approver."
ROLES = ("owner", "backup", "reviewer")
_RANK = {r: i for i, r in enumerate(ROLES)}

SAFETY_KINDS = frozenset({"loto", "guarding", "safety"})
SAFETY_TAGS = frozenset({"loto", "lockout", "guarding", "safety", "e-stop", "interlock"})
_SAFETY_WORDS = re.compile(
    r"\b(loto|lock[\s-]?out|tag[\s-]?out|lockout/tagout|guard(?:s|ing|ed)?|guard door|interlock(?:s|ed)?|"
    r"e[\s-]?stop|emergency[\s-]stop|light[\s-]curtain|safety[\s-](?:relay|plc|circuit|function|mat|scanner)|"
    r"zero[\s-]energy|hazardous energy|safe torque off|sto)\b", re.IGNORECASE)

Role = Literal["owner", "backup", "reviewer"]


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class Steward(_Frozen):
    user_id: str
    role: Role
    display_name: str = ""
    away_from: Optional[date] = None
    away_until: Optional[date] = None
    safety_reviewer: bool = False


class SafetyHit(_Frozen):
    safety: bool
    matched: list[str] = Field(default_factory=list)
    rule: str = "SAFETY-CONTENT-1"
    source: str = SAFETY_SOURCE


class Routing(_Frozen):
    state: Literal["routed", "unrouted"]
    primary: Optional[str]
    covering: Optional[str] = Field(default=None, description="The backup covering for an owner who is away")
    approvers: list[str]
    safety: bool
    rule: str
    reasons: list[str]
    warnings: list[str]
    source: str = ROUTING_SOURCE


def safety_content(kind: str, title: str, body: str, *, tags: Sequence[str] = ()) -> SafetyHit:
    """Whether a guide, SOP or note touches safety: by kind, tag, or whole words of its title and text."""
    matched: list[str] = []
    if (kind or "").lower() in SAFETY_KINDS:
        matched.append(f"kind:{kind.lower()}")
    for t in tags or ():
        if t.lower() in SAFETY_TAGS:
            matched.append(f"tag:{t.lower()}")
    for m in _SAFETY_WORDS.finditer(f"{title or ''}\n{body or ''}"):
        w = " ".join(m.group(0).lower().split())
        if w not in matched:
            matched.append(w)
    return SafetyHit(safety=bool(matched), matched=matched[:20])


def is_away(s: Steward, today: date) -> bool:
    if s.away_from is None and s.away_until is None:
        return False
    start = s.away_from or date.min
    end = s.away_until or date.max
    return start <= today <= end


def _ordered(stewards: Sequence[Steward]) -> list[Steward]:
    return sorted(stewards, key=lambda s: (_RANK[s.role], s.display_name.lower(), s.user_id))


def _owner(stewards: Sequence[Steward]) -> Optional[Steward]:
    return next((s for s in _ordered(stewards) if s.role == "owner"), None)


def covering(stewards: Sequence[Steward], today: date) -> Optional[Steward]:
    """The backup covering today for an owner who is away (None when the owner is present or nobody can)."""
    owner = _owner(stewards)
    if owner is None or not is_away(owner, today):
        return None
    return next((s for s in _ordered(stewards) if s.role == "backup" and not is_away(s, today)), None)


def route_question(stewards: Sequence[Steward], today: date) -> Optional[Steward]:
    """Who to ask about the line today: the owner, or whoever covers while the owner is away."""
    owner = _owner(stewards)
    if owner is not None and not is_away(owner, today):
        return owner
    present = [s for s in _ordered(stewards) if s.role != "owner" and not is_away(s, today)]
    return present[0] if present else None


def check_stewards(stewards: Sequence[Steward]) -> list[str]:
    """Warnings for a steward list; raises ValueError for one that can't be saved."""
    owners = [s for s in stewards if s.role == "owner"]
    if len(owners) > 1:
        raise ValueError("a line has one owner")
    ids = [s.user_id for s in stewards]
    if len(set(ids)) != len(ids):
        raise ValueError("a person has one steward role per line")
    for s in stewards:
        if s.away_from and s.away_until and s.away_until < s.away_from:
            raise ValueError("away until is before away from")
    warnings: list[str] = []
    if not owners:
        warnings.append(NO_OWNER)
    if not any(s.role == "backup" for s in stewards):
        warnings.append(NO_BACKUP)
    return warnings


def route_review(stewards: Sequence[Steward], *, author_id: str, safety: bool, today: date) -> Routing:
    """Who may approve a change request to line main today, and who it goes to first."""
    ordered = _ordered(stewards)
    warnings = check_stewards(ordered)
    owner = _owner(ordered)
    owner_away = owner is not None and is_away(owner, today)
    present = [s for s in ordered if not is_away(s, today) and s.user_id != author_id]
    reasons: list[str] = []
    cover = covering(ordered, today)
    if owner_away and owner is not None:
        who = f"Backup covers: {cover.display_name or cover.user_id}." if cover else "No backup is available."
        reasons.append(f"Owner {owner.display_name or owner.user_id} is away until "
                       f"{(owner.away_until or today).isoformat()}. {who}")
    if safety:
        rule = "REVIEW-SAFETY-1"
        approvers = [s for s in present if s.role == "owner" or s.safety_reviewer]
        reasons.append("Touches safety: needs the line owner or a safety reviewer." if approvers else
                       "Touches safety: waits for the line owner or a safety reviewer; nobody qualified is available.")
    else:
        rule = "REVIEW-ROUTE-1"
        approvers = present
        if not approvers:
            reasons.append("Nobody on the steward list can review today: add a backup or a reviewer.")
    primary = approvers[0].user_id if approvers else None
    cov = cover.user_id if cover is not None and any(a.user_id == cover.user_id for a in approvers) else None
    return Routing(state="routed" if approvers else "unrouted", primary=primary, covering=cov,
                   approvers=[a.user_id for a in approvers], safety=safety, rule=rule, reasons=reasons,
                   warnings=warnings)


def can_approve(routing: Routing, user_id: str) -> bool:
    return routing.state == "routed" and user_id in routing.approvers
