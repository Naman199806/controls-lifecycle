"""Management-of-change routing (brief 125): who must approve a change to a line. Deterministic, no LLM.

A change request (PLC edit, parameter change, mechanical change, part substitution, procedure change) is routed
by fixed rules to named approver *slots*. Each slot must be filled by a different person, and the requester never
approves their own change.

* ``MOC-ROUTE-1``: every change needs the line owner; while the owner is away (``away_from`` .. ``away_until``,
  inclusive) the backup who is present covers, then a reviewer. With nobody present the change waits ("unrouted").
* ``MOC-SAFETY-1``: a change that touches safety (flagged by the requester, or whole-word hits such as lockout,
  guarding, interlock, e-stop, light curtain in the title, reason or risk notes) also needs a steward marked as
  a safety reviewer. Nobody else may stand in for that slot.
* ``MOC-PLC-1``: a PLC change also needs a controls engineer (the company's designated list).

Sources: ISO 9001:2015 clause 8.5.6 (control of changes) and IATF 16949:2016 clause 8.5.6.1 (control of changes;
approval before implementation); safety content per OSHA 29 CFR 1910.147, 1910.212 and ISO 13850 (see
``rules.review_routing.safety_content``). The rules decide who may approve; they never say a change is safe.
"""
from __future__ import annotations

from datetime import date
from itertools import permutations
from typing import Literal, Optional, Sequence

from pydantic import BaseModel, ConfigDict, Field

from .review_routing import SAFETY_SOURCE, Steward, check_stewards, is_away, safety_content

ROUTING_VERSION = "moc-routing-1.0.0"
CHANGE_SOURCE = "ISO 9001:2015 8.5.6 (control of changes), IATF 16949:2016 8.5.6.1 (control of changes)"
ROUTING_SOURCE = f"MOC routing {ROUTING_VERSION} (packages/rules/src/rules/moc_routing.py); {CHANGE_SOURCE}"
KINDS = ("plc", "parameter", "mechanical", "part_substitution", "procedure")
SlotKey = Literal["line_owner", "safety_reviewer", "controls_engineer"]
SLOT_LABEL = {"line_owner": "Line owner (or cover)", "safety_reviewer": "Safety reviewer",
              "controls_engineer": "Controls engineer"}
_ROLE_RANK = {"owner": 0, "backup": 1, "reviewer": 2}


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class Engineer(_Frozen):
    user_id: str
    display_name: str = ""
    away_from: Optional[date] = None
    away_until: Optional[date] = None


class Slot(_Frozen):
    key: SlotKey
    label: str
    rule: str
    source: str
    candidates: list[str]
    covering: Optional[str] = Field(default=None, description="The backup covering for an owner who is away")


class MocRouting(_Frozen):
    state: Literal["routed", "unrouted"]
    safety: bool
    safety_matched: list[str]
    slots: list[Slot]
    rules: list[str]
    reasons: list[str]
    warnings: list[str]
    source: str = ROUTING_SOURCE


class Decision(_Frozen):
    user_id: str
    decision: Literal["approve", "reject", "comment"]


class Evaluation(_Frozen):
    state: Literal["pending", "approved", "rejected", "blocked"]
    satisfied: dict[str, str]
    pending: list[str]


def _away(p: Steward | Engineer, today: date) -> bool:
    return is_away(Steward(user_id=p.user_id, role="reviewer", away_from=p.away_from, away_until=p.away_until), today)


def _order(stewards: Sequence[Steward]) -> list[Steward]:
    return sorted(stewards, key=lambda s: (_ROLE_RANK[s.role], s.display_name.lower(), s.user_id))


def _assign(slots: Sequence[Slot]) -> Optional[dict[str, str]]:
    """One different person per slot, if that is possible (at most three slots)."""
    pools = [s.candidates for s in slots]
    people = sorted({p for pool in pools for p in pool})
    if any(not pool for pool in pools):
        return None
    for combo in permutations(people, len(slots)):
        if all(c in pool for c, pool in zip(combo, pools)):
            return {s.key: c for s, c in zip(slots, combo)}
    return None


def route_moc(stewards: Sequence[Steward], *, requester_id: str, kind: str, title: str = "", reason: str = "",
              risk_notes: str = "", safety: bool = False, controls_engineers: Sequence[Engineer] = (),
              today: date) -> MocRouting:
    """The approver slots for one change request, and who may fill each today."""
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {', '.join(KINDS)}")
    ordered = _order(stewards)
    warnings = check_stewards(ordered)
    reasons: list[str] = []
    rules = ["MOC-ROUTE-1"]
    hit = safety_content("safety" if safety else kind, title, f"{reason}\n{risk_notes}")
    is_safety = safety or (hit.safety and not hit.matched == [f"kind:{kind}"])
    matched = [m for m in hit.matched if not m.startswith("kind:")] + (["flagged by requester"] if safety else [])

    owner = next((s for s in ordered if s.role == "owner"), None)
    present = [s for s in ordered if not _away(s, today) and s.user_id != requester_id]
    if owner is not None and owner in present:
        owner_pool, cover = [owner.user_id], None
    else:
        others = [s for s in present if s.role != "owner"]
        owner_pool = [s.user_id for s in others]
        cover = others[0].user_id if others and owner is not None and _away(owner, today) else None
        if owner is not None and _away(owner, today):
            who = f"{others[0].display_name or others[0].user_id} covers." if others else "No backup is available."
            reasons.append(f"Owner {owner.display_name or owner.user_id} is away until "
                           f"{(owner.away_until or today).isoformat()}. {who}")
        elif owner is not None and owner.user_id == requester_id:
            reasons.append("The line owner asked for this change: a backup or reviewer approves it.")
        if not owner_pool:
            reasons.append("Nobody on the steward list can approve today: add a backup or a reviewer.")
    slots = [Slot(key="line_owner", label=SLOT_LABEL["line_owner"], rule="MOC-ROUTE-1", source=CHANGE_SOURCE,
                  candidates=owner_pool, covering=cover)]

    if is_safety:
        rules.append("MOC-SAFETY-1")
        pool = [s.user_id for s in present if s.safety_reviewer]
        slots.append(Slot(key="safety_reviewer", label=SLOT_LABEL["safety_reviewer"], rule="MOC-SAFETY-1",
                          source=f"{CHANGE_SOURCE}; {SAFETY_SOURCE}", candidates=pool))
        reasons.append("Touches safety: needs the line owner and a safety reviewer."
                       if pool else "Touches safety: needs a safety reviewer; none is available. It waits.")
    if kind == "plc":
        rules.append("MOC-PLC-1")
        pool = [e.user_id for e in controls_engineers if e.user_id != requester_id and not _away(e, today)]
        slots.append(Slot(key="controls_engineer", label=SLOT_LABEL["controls_engineer"], rule="MOC-PLC-1",
                          source=CHANGE_SOURCE, candidates=list(dict.fromkeys(pool))))
        reasons.append("PLC change: needs a controls engineer." if pool else
                       "PLC change: needs a controls engineer; none is designated or available. It waits.")

    assigned = _assign(slots)
    if assigned is None and all(s.candidates for s in slots):
        reasons.append("The approvals must come from different people; the people available cannot cover every slot.")
    return MocRouting(state="routed" if assigned is not None else "unrouted", safety=is_safety,
                      safety_matched=matched[:20], slots=slots, rules=rules, reasons=reasons, warnings=warnings)


def can_decide(routing: MocRouting, user_id: str) -> bool:
    return routing.state == "routed" and any(user_id in s.candidates for s in routing.slots)


def evaluate(routing: MocRouting, decisions: Sequence[Decision]) -> Evaluation:
    """Where approval stands. Each person's latest approve/reject counts (comments don't); a reject by an approver
    stops the request; otherwise every slot needs a different approving person."""
    if routing.state != "routed":
        return Evaluation(state="blocked", satisfied={}, pending=[s.key for s in routing.slots])
    latest: dict[str, str] = {}
    for d in decisions:
        if d.decision != "comment" and any(d.user_id in s.candidates for s in routing.slots):
            latest[d.user_id] = d.decision
    if "reject" in latest.values():
        return Evaluation(state="rejected", satisfied={}, pending=[s.key for s in routing.slots])
    approvers = [u for u, d in latest.items() if d == "approve"]
    best: dict[str, str] = {}
    for combo in permutations([*approvers, *([None] * len(routing.slots))], len(routing.slots)):
        got = {s.key: c for s, c in zip(routing.slots, combo) if c is not None and c in s.candidates}
        if len(got) > len(best):
            best = got
        if len(best) == len(routing.slots):
            break
    pending = [s.key for s in routing.slots if s.key not in best]
    return Evaluation(state="approved" if not pending else "pending", satisfied=best, pending=pending)
