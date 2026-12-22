"""The company "AI off" switch (brief 321).

Every model client is built by ``ai.core.config.get_llm`` (the API) or ``worker.deps.llm`` (jobs), and both wrap it
in :func:`guard`: the switch is read again before EVERY call, so nothing is sent for a company that turned AI off,
even by a client built before the company was known.

The service says which company is being served (:func:`set_company`) and how to read its setting
(:func:`set_lookup`); ``ai`` never imports the store. A setting that cannot be read counts as off.
"""
from __future__ import annotations

import logging
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Callable, Iterator, Optional

from parser import AppError

log = logging.getLogger("ai.switch")

MESSAGE = "AI is off for your company. Nothing was sent to an AI provider."

Lookup = Callable[[str], bool]          # company id -> True when AI is off

_company: ContextVar[Optional[str]] = ContextVar("ai_company", default=None)
_lookup: Optional[Lookup] = None


class AiOffError(AppError):
    code = "AI_OFF"

    def __init__(self) -> None:
        super().__init__(MESSAGE)


def set_lookup(fn: Optional[Lookup]) -> Optional[Lookup]:
    """Install how the setting is read. Returns the one it replaces."""
    global _lookup
    old, _lookup = _lookup, fn
    return old


def set_default_lookup(fn: Lookup) -> None:
    """Install ``fn`` only when nothing is installed (the worker, when it runs inside the API process)."""
    if _lookup is None:
        set_lookup(fn)


def set_company(company_id: Optional[str]) -> None:
    """The company this request or job is for."""
    _company.set(None if company_id is None else str(company_id))


@contextmanager
def company(company_id: Optional[str]) -> Iterator[None]:
    token = _company.set(None if company_id is None else str(company_id))
    try:
        yield
    finally:
        _company.reset(token)


def is_off() -> bool:
    cid = _company.get()
    if cid is None or _lookup is None:
        return False
    try:
        return bool(_lookup(cid))
    except Exception as exc:  # noqa: BLE001 - never send when we could not check
        log.warning("ai switch unreadable", extra={"event": "ai_switch_unreadable", "code": type(exc).__name__})
        return True


def ensure_on() -> None:
    if is_off():
        raise AiOffError()


class GuardedLLM:
    """An ``LLMClient`` that checks the switch before each call."""

    def __init__(self, inner: Any):
        self.inner = inner

    def complete(self, messages, **kw):
        ensure_on()
        return self.inner.complete(messages, **kw)

    def __getattr__(self, name: str):
        return getattr(self.inner, name)


def guard(llm: Any) -> Any:
    """Wrap ``llm`` when a service installed the switch; libraries and evals get the client itself."""
    return llm if _lookup is None or isinstance(llm, GuardedLLM) else GuardedLLM(llm)


__all__ = ["MESSAGE", "AiOffError", "GuardedLLM", "company", "ensure_on", "guard", "is_off", "set_company",
           "set_default_lookup", "set_lookup"]
