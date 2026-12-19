"""Why is this tag stale? Plain words for plant people, from facts the collector already has. Deterministic: no AI."""
from __future__ import annotations

import statistics
from dataclasses import dataclass
from datetime import datetime
from typing import Optional, Sequence

from .models import Sample

SKEW_WARN_SECONDS = 30.0


@dataclass(frozen=True, slots=True)
class SignalFacts:
    address: str
    role: str
    last_value: Optional[str]
    last_seen: Optional[datetime]            # when we last stored a good value (UTC)
    last_status: Optional[str] = None        # latest OPC UA status name or "Good"
    expected_every_s: float = 60.0           # how often this tag should report
    unchanged_since: Optional[datetime] = None


@dataclass(frozen=True, slots=True)
class ConnectionFacts:
    collector_last_seen: Optional[datetime]
    server_reachable: bool = True
    clock_skew_s: Optional[float] = None     # server clock minus our clock; positive = server ahead
    buffered: int = 0                        # readings waiting while the API was away


@dataclass(frozen=True, slots=True)
class Reason:
    code: str
    text: str                                # one sentence a plant person can act on
    fix: str


def _age(now: datetime, then: datetime) -> str:
    s = max(0, int((now - then).total_seconds()))
    if s < 90:
        return f"{s} seconds"
    if s < 5400:
        return f"{round(s / 60)} minutes"
    if s < 172800:
        return f"{round(s / 3600)} hours"
    return f"{round(s / 86400)} days"


def stale_reason(sig: SignalFacts, conn: ConnectionFacts, now: datetime) -> Optional[Reason]:
    """None when the tag is fresh. Otherwise the most likely single reason, most basic cause first."""
    limit = max(3 * sig.expected_every_s, 30.0)
    fresh = sig.last_seen is not None and (now - sig.last_seen).total_seconds() <= limit
    if fresh and (sig.last_status in (None, "Good")):
        return None
    cs = conn.collector_last_seen
    if cs is None or (now - cs).total_seconds() > max(3 * sig.expected_every_s, 120.0):
        since = f" for {_age(now, cs)}" if cs else " yet"
        return Reason("collector_silent", f"The collector has not reported{since}.",
                      "Check the collector service on its PC and that it can reach the internet (or the upload address).")
    if not conn.server_reachable:
        return Reason("server_unreachable", "The collector cannot reach the plant server.",
                      "Check the server is running and that the firewall still allows the collector's connection.")
    st = sig.last_status or ""
    if "NodeIdUnknown" in st or "NodeIdInvalid" in st or "BrowseNameInvalid" in st:
        return Reason("tag_missing", "The server says this tag does not exist: it was probably renamed or removed.",
                      "Browse the server again and pick the tag under its new name.")
    if "UserAccessDenied" in st or "NotReadable" in st or "AccessLevel" in st:
        return Reason("no_access", "The read-only account is not allowed to read this tag.",
                      "Ask the controls engineer to give the account read access to this tag.")
    if st.startswith("Bad") or "Uncertain" in st:
        return Reason("bad_quality", f"The PLC marks this value as unusable ({st}). Nothing is stored while it does.",
                      "Check the device behind the tag (sensor, module or the PLC program restarting).")
    if conn.clock_skew_s is not None and abs(conn.clock_skew_s) > SKEW_WARN_SECONDS:
        secs = abs(conn.clock_skew_s)
        gap = f"{round(secs)} seconds" if secs < 90 else f"{round(secs / 60)} minutes"
        return Reason("clock_skew", f"The server's clock is {gap} {'ahead of' if conn.clock_skew_s > 0 else 'behind'} ours, "
                      "so its timestamps look old or in the future.",
                      "Fix the PLC or server clock (NTP). Stored times shift by exactly that much until then.")
    if sig.last_seen is None:
        return Reason("never_seen", "No value has arrived for this tag yet.",
                      "Check the tag is in the signal map and that the collector's test passed.")
    if conn.buffered > 0:
        return Reason("uploading_backlog", f"{conn.buffered} readings are waiting to upload; the newest are on their way.",
                      "Nothing to do unless this does not clear: check the collector's route to the API.")
    return Reason("no_change", f"No new value for {_age(now, sig.last_seen)}.",
                  "Normal for a tag that only changes when the machine does. Otherwise check the PLC program is running.")


def estimate_skew_seconds(samples: Sequence[Sample]) -> Optional[float]:
    """Server clock minus our clock, from the source timestamps of good samples (positive = server ahead). Median, so a
    slow reply does not move it."""
    diffs = [(s.source_ts - s.received_at).total_seconds() for s in samples if s.good and s.source_ts is not None]
    return statistics.median(diffs) if diffs else None


__all__ = ["ConnectionFacts", "Reason", "SKEW_WARN_SECONDS", "SignalFacts", "estimate_skew_seconds", "stale_reason"]
