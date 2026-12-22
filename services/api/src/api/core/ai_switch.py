"""The company "AI off" switch in the API (brief 321): how the guard around every model client reads it."""
from __future__ import annotations

from uuid import UUID

from ai.core import switch
from fastapi import HTTPException


class AiOffHTTP(HTTPException):
    """403 with the stable code ``AI_OFF``. An HTTPException so optional-AI routes fall back to their rules."""

    code = switch.AiOffError.code

    def __init__(self) -> None:
        super().__init__(403, switch.MESSAGE)


def lookup(tenant_id: str) -> bool:
    """True when this company turned AI off. No database, no switch; a failed read raises (the guard says off)."""
    from .. import db

    try:
        tid = UUID(tenant_id)
    except ValueError:
        return False                    # dev and env-key tenants have no row
    try:
        engine = db.get_engine()
    except HTTPException:
        return False
    from store import ai_switch, service_session

    with service_session(engine) as s:
        return ai_switch.is_off(s, tid)


def why_no_ai(otherwise: str) -> str:
    """The plain reason an AI step did not run."""
    return switch.MESSAGE if switch.is_off() else otherwise


def install() -> None:
    switch.set_lookup(lookup)


__all__ = ["AiOffHTTP", "install", "lookup", "why_no_ai"]
