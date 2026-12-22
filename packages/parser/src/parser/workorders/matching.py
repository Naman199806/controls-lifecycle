"""Match work orders to machines (asset name) and devices (catalog number). Deterministic.

Machine, in order: the CMMS asset ID the asset register import kept, then exact name, then normalised name (case, punctuation and leading zeros
ignored: "PRESS-LINE-01" == "Press Line 1"), then token match (Jaccard similarity of the
word/number tokens) at or above a threshold with a single best candidate. Ties are never guessed.

Device: same normalised base catalog number, on the matched machine when there is one;
narrowed by series when the work order names one. More than one candidate is left for review.
No LLM, no randomness: same inputs, same matches, whatever the candidate order.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable, Literal, Optional

from .model import WorkOrder

DEFAULT_THRESHOLD = 0.75

MachineMethod = Literal["exact", "normalized", "token", "via_device", "manual"]
DeviceMethod = Literal["catalog_series", "catalog", "manual"]


@dataclass(frozen=True)
class MachineCandidate:
    id: str
    name: str
    asset_id: Optional[str] = None   # the CMMS asset ID, when the machine came from an asset register


@dataclass(frozen=True)
class DeviceCandidate:
    id: str
    machine_id: Optional[str]
    name: str
    catalog_number: str          # normalised base
    series: Optional[str]


@dataclass(frozen=True)
class WorkOrderMatch:
    machine_id: Optional[str]
    device_id: Optional[str]
    machine_method: Optional[MachineMethod]
    device_method: Optional[DeviceMethod]
    machine_score: Optional[float]
    reason: str

    @property
    def matched(self) -> bool:
        return self.machine_id is not None or self.device_id is not None


def tokens(name: str) -> tuple[str, ...]:
    """Lower-case word and number tokens; numbers lose leading zeros ("01" -> "1")."""
    out = []
    for t in re.findall(r"[a-z]+|\d+", name.lower()):
        out.append(str(int(t)) if t.isdigit() else t)
    return tuple(out)


def normalised(name: str) -> str:
    return "".join(tokens(name))


def _jaccard(a: frozenset[str], b: frozenset[str]) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


class WorkOrderMatcher:
    """Index machines and devices once, then match many work orders."""

    def __init__(self, machines: Iterable[MachineCandidate], devices: Iterable[DeviceCandidate],
                 threshold: float = DEFAULT_THRESHOLD):
        if not 0 < threshold <= 1:
            raise ValueError("threshold must be in (0, 1]")
        self.threshold = threshold
        ms = sorted(machines, key=lambda m: m.id)  # candidate order never changes a result
        self._exact: dict[str, list[str]] = {}
        self._norm: dict[str, list[str]] = {}
        self._tokens: list[tuple[str, frozenset[str]]] = []
        self._asset_ids: dict[str, list[str]] = {}
        for m in ms:
            if m.asset_id and m.asset_id.strip():
                self._asset_ids.setdefault(m.asset_id.strip().casefold(), []).append(m.id)
            self._exact.setdefault(m.name.strip(), []).append(m.id)
            self._norm.setdefault(normalised(m.name), []).append(m.id)
            self._tokens.append((m.id, frozenset(tokens(m.name))))
        self._by_catalog: dict[str, list[DeviceCandidate]] = {}
        for d in sorted(devices, key=lambda d: d.id):
            self._by_catalog.setdefault(d.catalog_number, []).append(d)

    def _machine(self, asset: Optional[str]) -> tuple[Optional[str], Optional[MachineMethod], Optional[float], str]:
        if not asset:
            return None, None, None, "no asset reference"
        owners = self._asset_ids.get(asset.strip().casefold(), [])
        if len(owners) == 1:
            return owners[0], "exact", 1.0, f"asset {asset!r} is a machine's asset ID"
        if owners:
            return None, None, None, f"asset {asset!r} is the asset ID of {len(owners)} machines"
        hits = self._exact.get(asset.strip(), [])
        if len(hits) == 1:
            return hits[0], "exact", 1.0, f"asset {asset!r} matches a machine name exactly"
        norm = normalised(asset)
        nhits = self._norm.get(norm, []) if norm else []
        if len(hits) > 1 or len(nhits) > 1:
            return None, None, None, f"asset {asset!r} matches {max(len(hits), len(nhits))} machines"
        if len(nhits) == 1:
            return nhits[0], "normalized", 1.0, f"asset {asset!r} matches a machine name ignoring case and punctuation"
        want = frozenset(tokens(asset))
        scored = sorted(((_jaccard(want, toks), mid) for mid, toks in self._tokens), reverse=True)
        if not scored or scored[0][0] < self.threshold:
            best = scored[0][0] if scored else 0.0
            return None, None, None, f"no machine name close to asset {asset!r} (best token score {best:.2f})"
        if len(scored) > 1 and scored[1][0] == scored[0][0]:
            return None, None, None, f"asset {asset!r} is equally close to more than one machine"
        score, mid = scored[0]
        return mid, "token", round(score, 4), f"asset {asset!r} shares {score:.0%} of its name tokens with a machine"

    def match(self, order: WorkOrder) -> WorkOrderMatch:
        machine_id, m_method, m_score, m_reason = self._machine(order.asset_ref)
        device_id: Optional[str] = None
        d_method: Optional[DeviceMethod] = None
        reasons = [m_reason]
        if order.part_ref:
            cands = self._by_catalog.get(order.part_ref, [])
            if machine_id is not None:
                cands = [d for d in cands if d.machine_id == machine_id]
            method: DeviceMethod = "catalog"
            if order.part_series and len(cands) > 1:
                same = [d for d in cands if d.series == order.part_series]
                if same:
                    cands, method = same, "catalog_series"
            elif order.part_series and len(cands) == 1 and cands[0].series == order.part_series:
                method = "catalog_series"
            where = " on the matched machine" if machine_id else ""
            if len(cands) == 1:
                device_id, d_method = cands[0].id, method
                reasons.append(f"part {order.part_ref} matches one installed device{where}")
                if machine_id is None and cands[0].machine_id is not None:
                    machine_id, m_method = cands[0].machine_id, "via_device"
            elif cands:
                reasons.append(f"part {order.part_ref} matches {len(cands)} devices{where}; pick one manually")
            else:
                reasons.append(f"part {order.part_ref} is not installed{where}")
        return WorkOrderMatch(machine_id=machine_id, device_id=device_id, machine_method=m_method,
                              device_method=d_method, machine_score=m_score, reason="; ".join(reasons))


def match_work_orders(orders: Iterable[WorkOrder], machines: Iterable[MachineCandidate],
                      devices: Iterable[DeviceCandidate], threshold: float = DEFAULT_THRESHOLD) -> list[WorkOrderMatch]:
    """One match per work order, in input order."""
    matcher = WorkOrderMatcher(machines, devices, threshold)
    return [matcher.match(o) for o in orders]
