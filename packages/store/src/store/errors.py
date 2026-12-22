"""Store error codes. Each code has a row in docs/error-codes.md."""
from __future__ import annotations

from parser import AppError


class StoreError(AppError):
    """Base for store errors; never raised directly (inherits its parent's code)."""


class StoreNotFound(StoreError, LookupError):
    """Row does not exist, or is not visible to the caller's tenant (RLS)."""

    code = "STORE_NOT_FOUND"


class StoreInvalidTransition(StoreError, ValueError):
    """Extraction status change not allowed (only proposed -> confirmed/rejected)."""

    code = "STORE_INVALID_TRANSITION"


class StoreDraftChanged(StoreError, ValueError):
    """The draft was saved again since the caller read it (brief 324): another tab or another person."""

    code = "STORE_DRAFT_CHANGED"


class StoreInvalidCursor(StoreError, ValueError):
    """Pagination cursor is malformed or was made for another list."""

    code = "STORE_INVALID_CURSOR"


class StoreInvalidInput(StoreError, ValueError):
    """A value the database would reject (e.g. unknown extraction source_kind); caught before SQL."""

    code = "STORE_INVALID_INPUT"
