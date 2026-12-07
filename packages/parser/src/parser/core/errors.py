"""Stable error taxonomy. Every typed error in every package subclasses `AppError`.

Each subclass sets a unique `code` (see docs/error-codes.md). The API maps codes to HTTP status.
"""
from __future__ import annotations

from typing import Any


class AppError(Exception):
    code: str = "APP_ERROR"
    retryable: bool = False

    def __init__(
        self,
        message: str = "",
        *,
        details: dict[str, Any] | None = None,
        retryable: bool | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.details: dict[str, Any] = dict(details or {})
        if retryable is not None:
            self.retryable = retryable

    def __str__(self) -> str:
        return self.message


__all__ = ["AppError"]
