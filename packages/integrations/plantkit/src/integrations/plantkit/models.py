from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Optional


@dataclass(frozen=True, slots=True)
class Tag:
    """One browsable variable: where it is, what it is called, and where it sits in the tree."""
    address: str            # OPC UA node id string or MQTT topic
    name: str
    path: str               # "Plant/Line1/Filler/State" (browse names joined)
    datatype: Optional[str] = None


@dataclass(frozen=True, slots=True)
class Sample:
    address: str
    value: Any
    good: bool
    status: str
    source_ts: Optional[datetime]     # UTC, as stamped by the PLC / server (None when not stamped)
    received_at: datetime             # UTC, our clock when it arrived
