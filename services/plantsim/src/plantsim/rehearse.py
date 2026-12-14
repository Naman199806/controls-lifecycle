"""Go-live rehearsal (brief 207): before real equipment is connected, play ONE simulated shift on the plant's own line
setup (the same stations and the same mapped tags) and report what would and would not come through.

Pure: the setup goes in, a report comes out. No network, no clock, same seed -> same shift. The report is always
labelled SIMULATED: a pass means the mapping carries what the simulator did. It says nothing about the plant's network,
PLC program or tag names, and it is never validation on a real plant. Read-only: nothing is ever written to a plant.

setup = {"plant_id", "plant_name", "stations": [{"name", "machines": [..], "tags": [{"address", "role", "machine"}]}]}
        (the API's GET /go-live/plants/{id}/rehearsal-setup)
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from plantsim.line import LineSpec, simulate

ROLES = ("run_state", "good_count", "reject_count", "fault_code", "speed")
LABEL = "SIMULATED TEST: a simulated shift on this plant's own stations and tags, not validation on a real plant"
MAX_DETAIL = 480


def _cut(text: str) -> str:
    return text if len(text) <= MAX_DETAIL else text[: MAX_DETAIL - 1] + "…"


def _names(items: list[str], limit: int = 5) -> str:
    more = f" and {len(items) - limit} more" if len(items) > limit else ""
    return ", ".join(items[:limit]) + more


def _found_stops(gt) -> tuple[int, int]:
    """What a mapped run-state tag would show: stops and their minutes, read from the state events the PLC publishes."""
    states = [e for e in gt.events if e.kind == "state"]
    stops, minutes = 0, 0.0
    for e, nxt in zip(states, states[1:] + [None]):
        if e.state_code == 1:
            continue
        end = nxt.ts if nxt is not None else gt.end
        stops += 1
        minutes += (end - e.ts).total_seconds() / 60.0
    return stops, minutes


def rehearse(setup: dict[str, Any], *, seed: int = 1, hours: float = 8.0) -> dict[str, Any]:
    stations = list(setup.get("stations") or [])
    gt = simulate(LineSpec(seed=seed, hours=hours))
    truth_stops = len(gt.stops)
    truth_minutes = round(sum(s.seconds for s in gt.stops) / 60.0)

    all_tags = [(st.get("name", "?"), t) for st in stations for t in (st.get("tags") or [])]
    problems: list[str] = []
    seen: set[str] = set()
    for station, t in all_tags:
        addr, role = (t.get("address") or "").strip(), t.get("role")
        if not addr:
            problems.append(f"{station}: a {role or 'tag'} with an empty address")
            continue
        if addr in seen:
            problems.append(f"{addr} is mapped twice")
        seen.add(addr)
        if role not in ROLES:
            problems.append(f"{addr} has role {role!r}, which the simulator does not play")
    valued = len(all_tags) - len(problems)

    rows = []
    for st in stations:
        tags = st.get("tags") or []
        roles = {t.get("role") for t in tags}
        name = st.get("name", "?")
        if not tags:
            rows.append({"name": name, "tags": 0, "ok": False, "detail": "No tag is mapped to this station's machines"})
        elif "run_state" not in roles:
            rows.append({"name": name, "tags": len(tags), "ok": False, "detail": "No run_state tag: its stops cannot be seen"})
        elif "good_count" not in roles:
            rows.append({"name": name, "tags": len(tags), "ok": False, "detail": "No good_count tag: output cannot be counted"})
        else:
            rows.append({"name": name, "tags": len(tags), "ok": True, "detail": f"{len(tags)} of {len(tags)} mapped tags sent values"})

    has_state = any(t.get("role") == "run_state" for _, t in all_tags)
    has_code = any(t.get("role") == "fault_code" for _, t in all_tags)
    has_good = any(t.get("role") == "good_count" for _, t in all_tags)
    found_stops, found_minutes = _found_stops(gt) if has_state else (0, 0.0)
    found_minutes = round(found_minutes)

    checks = [
        {"name": "The line has stations with mapped tags", "ok": bool(stations) and bool(all_tags),
         "detail": f"{len(stations)} stations, {len(all_tags)} mapped tags" if stations and all_tags
         else "No stations with mapped tags: set up the line and map its signals first"},
        {"name": "Every mapped tag sent a value", "ok": bool(all_tags) and not problems,
         "detail": _cut(f"{valued} of {len(all_tags)} mapped tags" + (f". Problems: {_names(problems)}" if problems else ""))},
        {"name": "Stops found match the simulated shift", "ok": has_state and found_stops == truth_stops,
         "detail": f"{found_stops} stops found, {truth_stops} simulated" if has_state
         else f"No run state mapped on any station, so 0 of {truth_stops} simulated stops can be seen"},
        {"name": "Downtime minutes match", "ok": has_state and found_minutes == truth_minutes,
         "detail": f"{found_minutes} min found, {truth_minutes} min simulated"},
        {"name": "Output can be counted", "ok": has_good,
         "detail": f"{gt.totals['good']} good parts in the simulated shift" if has_good else "No good_count tag on any station"},
        {"name": "Fault stops carry a fault code", "ok": has_code,
         "detail": "A fault code is mapped" if has_code else "No fault_code tag: faulted stops will have no reason"},
    ]
    return {
        "label": LABEL, "simulated": True, "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "plant_id": str(setup.get("plant_id", "")), "stations": rows, "checks": checks,
        "passed": sum(1 for c in checks if c["ok"]), "total": len(checks),
        "shift": {"hours": hours, "stops": truth_stops, "downtime_minutes": truth_minutes, "good_count": gt.totals["good"]},
    }


def to_markdown(rep: dict[str, Any]) -> str:
    out = ["# Go-live rehearsal", "", f"> **{rep['label']}.**", "",
           f"Generated {rep['generated_at']} · {rep['passed']} of {rep['total']} checks passed · simulated shift of "
           f"{rep['shift']['hours']:g} h: {rep['shift']['stops']} stops, {rep['shift']['downtime_minutes']} min downtime.", "",
           "| | Check | What was found |", "|---|---|---|"]
    out += [f"| {'PASS' if c['ok'] else '**FAIL**'} | {c['name']} | {c['detail'].replace('|', '/')} |" for c in rep["checks"]]
    out += ["", "| | Station | Tags | What was found |", "|---|---|---|---|"]
    out += [f"| {'PASS' if s['ok'] else '**FAIL**'} | {s['name']} | {s['tags']} | {s['detail'].replace('|', '/')} |" for s in rep["stations"]]
    out += ["", "A pass means the mapping carries what the simulator did. It says nothing about the plant's own network, PLC program or tag names.", ""]
    return "\n".join(out)


__all__ = ["LABEL", "ROLES", "rehearse", "to_markdown"]
