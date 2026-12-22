"""A person's floor settings (brief 319): language, glove mode and glare mode, per member of a company.

Table ``user_locale`` (0060, 0319): a member reads and writes their own row only here. ``None`` means never chosen;
``default_locale`` is the company's, shown until the person picks. Display only, never a rule or a verdict.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Optional

from ._sql import execute, one_or_none
from .errors import StoreInvalidInput
from .session import TenantSession

LOCALES = ("en", "es")
_FIELDS = ("locale", "glove", "glare")


@dataclass(frozen=True)
class FloorSettings:
    locale: Optional[str] = None
    glove: Optional[bool] = None
    glare: Optional[bool] = None
    default_locale: str = "en"


def check_changes(changes: Mapping[str, Any]) -> dict[str, Any]:
    """The settings to change: at least one known field with a valid value."""
    out = {k: v for k, v in changes.items() if v is not None}
    valid = {"locale": lambda v: v in LOCALES, "glove": lambda v: isinstance(v, bool), "glare": lambda v: isinstance(v, bool)}
    bad = next((k for k, v in out.items() if k not in valid or not valid[k](v)), None)
    if bad or not out:
        raise StoreInvalidInput("Give a language ('en' or 'es'), glove mode or glare mode", details={"field": bad or "body"})
    return out


def get(s: TenantSession) -> FloorSettings:
    mine = one_or_none(s, "select locale, glove, glare from user_locale where tenant_id = :t and user_id = :u",
                       t=s.tenant_id, u=s.user_id)
    company = one_or_none(s, "select default_locale from tenant where id = :t", t=s.tenant_id)
    return FloorSettings(*((mine.locale, mine.glove, mine.glare) if mine else (None, None, None)),
                         default_locale=company.default_locale if company else "en")


def save(s: TenantSession, changes: Mapping[str, Any]) -> FloorSettings:
    """Change only what is given; the rest of my row stays."""
    doc = check_changes(changes)
    cols = [c for c in _FIELDS if c in doc]          # names from the fixed tuple, never from the caller
    execute(s, f"insert into user_locale (tenant_id, user_id, {', '.join(cols)}) "
               f"values (:t, :u, {', '.join(':' + c for c in cols)}) on conflict (tenant_id, user_id) do update set "
               f"{', '.join(f'{c} = excluded.{c}' for c in cols)}, updated_at = now()",
            t=s.tenant_id, u=s.user_id, **doc)
    return get(s)


__all__ = ["LOCALES", "FloorSettings", "check_changes", "get", "save"]
