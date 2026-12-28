"""The plant PC warns before it fails (brief 367): fixed rules over the facts the collector measures. No AI, no guessing.

The facts are about the PC the collector runs on and about the collector itself; nothing about people, the network or
other programs. A cause is named only when it was measured. A fact that did not arrive is unknown, never fine.

``PLANT-PC-DISK``     full: under 1 GB free, where the collector's buffers stop growing (urgent).
                      filling: full in 14 days or less at the measured rate (urgent at 1 day or less).
                      low: under 5 GB free. An open disk problem clears only above 6 GB and more than 21 days.
``PLANT-PC-RESTART``  crash loop: 3 or more crashes within 1 hour (urgent).
                      restarts: 3 or more unclean starts (power cut or crash) within 7 days. A clean restart and an
                      update are not problems. "always near 2:00" only when every one is within 30 minutes of it.
``PLANT-PC-SERVICE``  the collector's Windows service is set to manual or disabled, or is not there.

Notices: one per problem, one more if it becomes urgent, none from 22:00 to 06:00 plant time unless urgent (data is
about to be lost or is not being read). A problem clears by itself when its rule no longer fires.
The policy is ours; there is no external standard for these limits, so the source cited is this module's version.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping, Optional, Sequence

PLANT_PC_VERSION = "plant-pc-1.0.0"
PLANT_PC_SOURCE = f"Plant PC rules {PLANT_PC_VERSION} (packages/rules/src/rules/plant_pc.py)"

GB = 1024**3
DISK_FULL_BYTES = 1 * GB              # the collector's free-disk floor (collector.space.FLOOR_BYTES)
DISK_LOW_BYTES = 5 * GB
DISK_CLEAR_BYTES = 6 * GB
FILL_WARN_DAYS = 14.0
FILL_CLEAR_DAYS = 21.0
FILL_URGENT_DAYS = 1.0
CRASH_LOOP_COUNT, CRASH_LOOP_WINDOW = 3, timedelta(hours=1)
RESTART_COUNT, RESTART_WINDOW = 3, timedelta(days=7)
SAME_TIME_MIN = 30
NIGHT_FROM, NIGHT_TO = 22, 6
UNCLEAN = ("power", "crash")

KINDS = ("disk", "restarts", "service")
CODES = ("disk_full", "disk_filling", "disk_low", "crash_loop", "restarts", "service_manual", "service_disabled",
         "service_missing")

_DISK_STEPS = (
    "On the plant PC, open Settings, then System, then Storage, and see what uses the disk.",
    "Free space: old installers, exports and logs the plant agrees to remove. Never delete the files in "
    "C:\\ProgramData\\ControlsLifecycle\\Collector\\state: they hold readings not yet sent.",
    "Check that this line clears within an hour. If the disk keeps shrinking, find the program or log that fills it "
    "or give the PC a larger disk.",
)
_POWER_STEPS = (
    "Check the PC's power: the plug, the cabinet's supply and, if there is one, the UPS.",
    "Open Event Viewer, Windows Logs, System, and look at the time of each restart.",
    "Fix what switches the PC off (timer, breaker, automatic reboot) or move the PC to a supply that stays on.",
)
_CRASH_STEPS = (
    "Run \"collector doctor\" on the plant PC as an administrator and follow what it says.",
    "Check that the PC has free disk and memory, and that no security software stops collector.exe.",
    "On the Collectors page choose Request diagnostics and send us the time it started.",
)


def _service_steps(first: str) -> tuple[str, str, str]:
    return (first,
            "Open Services, find Controls Lifecycle Collector, set Startup type to Automatic (Delayed Start) and "
            "press Start.",
            "Run \"collector doctor\", then check that this line clears within a few minutes.")


STEPS: dict[str, tuple[str, str, str]] = {
    "disk_full": _DISK_STEPS, "disk_filling": _DISK_STEPS, "disk_low": _DISK_STEPS,
    "crash_loop": _CRASH_STEPS, "restarts": _POWER_STEPS,
    "service_manual": _service_steps("Sign in to the plant PC as an administrator."),
    "service_disabled": _service_steps("Ask who disabled the service; a hardening policy may turn it off again."),
    "service_missing": _service_steps("Run the collector installer again as an administrator; the settings and the "
                                      "unsent readings are kept."),
}


@dataclass(frozen=True)
class Start:
    at: datetime                      # with the plant PC's offset, so a time of day is the plant's
    why: str                          # update | power | crash | restart | first


@dataclass(frozen=True)
class PcFacts:
    """None means not measured."""
    disk_free_bytes: Optional[int] = None
    disk_shrink_bytes_per_day: Optional[float] = None
    memory_bytes: Optional[int] = None
    starts: Optional[Sequence[Start]] = None
    windows_up_s: Optional[int] = None
    restart_pending: Optional[bool] = None
    service_start: Optional[str] = None          # automatic | delayed | manual | disabled | not_installed
    utc_offset_min: int = 0


@dataclass(frozen=True)
class Problem:
    kind: str
    code: str
    urgent: bool
    values: Mapping[str, Any] = field(default_factory=dict)


def _disk(f: PcFacts, was_open: bool) -> Optional[Problem]:
    free = f.disk_free_bytes
    if free is None:
        return None
    rate = f.disk_shrink_bytes_per_day
    days = free / rate if rate and rate > 0 else None
    values = {"free_gb": round(free / GB, 1), "days": None if days is None else round(days, 1)}
    if free < DISK_FULL_BYTES:
        return Problem("disk", "disk_full", True, values)
    if days is not None and days <= (FILL_CLEAR_DAYS if was_open else FILL_WARN_DAYS):
        return Problem("disk", "disk_filling", days <= FILL_URGENT_DAYS, values)
    if free < (DISK_CLEAR_BYTES if was_open else DISK_LOW_BYTES):
        return Problem("disk", "disk_low", False, values)
    return None


def _near(times: Sequence[datetime]) -> Optional[str]:
    """The quarter hour every start is within 30 minutes of, else None."""
    angles = [(t.hour * 60 + t.minute) / 1440 * 2 * math.pi for t in times]
    mean = math.atan2(sum(map(math.sin, angles)), sum(map(math.cos, angles))) / (2 * math.pi) * 1440 % 1440
    if any(abs((t.hour * 60 + t.minute - mean + 720) % 1440 - 720) > SAME_TIME_MIN for t in times):
        return None
    quarter = int(round(mean / 15) * 15) % 1440
    return f"{quarter // 60}:{quarter % 60:02d}"


def _restarts(f: PcFacts, now: datetime) -> Optional[Problem]:
    if f.starts is None:
        return None
    unclean = [s for s in f.starts if s.why in UNCLEAN and now - s.at < RESTART_WINDOW]
    looping = [s for s in unclean if s.why == "crash" and now - s.at < CRASH_LOOP_WINDOW]
    if len(looping) >= CRASH_LOOP_COUNT:
        return Problem("restarts", "crash_loop", True, {"count": len(looping)})
    if len(unclean) < RESTART_COUNT:
        return None
    power = sum(s.why == "power" for s in unclean)
    return Problem("restarts", "restarts", False, {
        "count": len(unclean), "near": _near([s.at for s in unclean]), "power": power, "crash": len(unclean) - power})


def _service(f: PcFacts) -> Optional[Problem]:
    code = {"manual": "service_manual", "disabled": "service_disabled",
            "not_installed": "service_missing"}.get(f.service_start or "")
    return Problem("service", code, False, {"restart_pending": bool(f.restart_pending)}) if code else None


def evaluate(f: PcFacts, now: datetime, open_kinds: Sequence[str] | set[str] = ()) -> list[Problem]:
    found = (_disk(f, "disk" in open_kinds), _restarts(f, now), _service(f))
    return [p for p in found if p is not None]


def unknown_kinds(f: PcFacts) -> set[str]:
    missing = {"disk": f.disk_free_bytes is None, "restarts": f.starts is None, "service": f.service_start is None}
    return {k for k, m in missing.items() if m}


def measured(f: PcFacts) -> bool:
    """Enough arrived to say the PC is fine."""
    return not unknown_kinds(f)


def message(p: Problem) -> str:
    v = p.values
    if p.code == "disk_full":
        return f"Disk almost full: {v['free_gb']:.1f} GB free. Readings are about to be lost."
    if p.code == "disk_filling":
        whole = int(v["days"] + 0.5)                    # half up, as the web page rounds
        when = "less than a day" if v["days"] < 1 else f"about {whole} day{'s' if whole != 1 else ''}"
        return f"Disk full in {when} at this rate ({v['free_gb']:.1f} GB free)."
    if p.code == "disk_low":
        return f"Disk nearly full: {v['free_gb']:.1f} GB free."
    if p.code == "crash_loop":
        return f"The collector crashed {v['count']} times in the last hour. Readings are not being collected reliably."
    if p.code == "restarts":
        text = f"Restarted {v['count']} times this week" + (f", always near {v['near']}" if v["near"] else "") + "."
        if v["power"]:
            text += f" The PC went off without shutting down {v['power']} time{'s' if v['power'] != 1 else ''}."
        if v["crash"]:
            text += f" The collector crashed {v['crash']} time{'s' if v['crash'] != 1 else ''}."
        return text
    why = {"service_manual": "is set to manual start", "service_disabled": "is disabled",
           "service_missing": "is not installed"}[p.code]
    text = f"Will not start after a restart: the collector's service {why}."
    return text + (" A restart is waiting on this PC." if v.get("restart_pending") else "")


def is_night(now: datetime, utc_offset_min: int) -> bool:
    hour = (now.astimezone(timezone.utc) + timedelta(minutes=utc_offset_min)).hour
    return hour >= NIGHT_FROM or hour < NIGHT_TO


def may_notify(urgent: bool, now: datetime, utc_offset_min: int) -> bool:
    return urgent or not is_night(now, utc_offset_min)


@dataclass(frozen=True)
class Tracked:
    open: dict[str, dict[str, Any]]           # kind -> what to keep for the next heartbeat (JSON safe)
    tell: list[Problem]                       # send a notice now
    cleared: list[Problem]                    # were told about, and are fixed


def as_problem(kind: str, kept: Mapping[str, Any]) -> Problem:
    return Problem(kind, kept["code"], bool(kept["urgent"]), dict(kept.get("values") or {}))


def track(before: Mapping[str, Mapping[str, Any]], f: PcFacts, now: datetime) -> Tracked:
    current = {p.kind: p for p in evaluate(f, now, set(before))}
    unknown = unknown_kinds(f)
    open_: dict[str, dict[str, Any]] = {}
    tell: list[Problem] = []
    cleared: list[Problem] = []
    for kind in KINDS:
        old, p = before.get(kind), current.get(kind)
        if p is None:
            if old is None:
                continue
            if kind in unknown:
                open_[kind] = dict(old)
            elif old.get("told"):
                cleared.append(as_problem(kind, old))
            continue
        kept = {"code": p.code, "urgent": p.urgent, "values": dict(p.values),
                "opened_at": old["opened_at"] if old else now.astimezone(timezone.utc).isoformat(),
                "told": bool(old and old.get("told")), "told_urgent": bool(old and old.get("told_urgent"))}
        if (not kept["told"] or (p.urgent and not kept["told_urgent"])) and may_notify(p.urgent, now, f.utc_offset_min):
            tell.append(p)
            kept["told"], kept["told_urgent"] = True, kept["told_urgent"] or p.urgent
        open_[kind] = kept
    return Tracked(open_, tell, cleared)
