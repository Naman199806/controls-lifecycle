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


class ImageRefused(AppError):
    """A picture that cannot be cleaned of hidden data is not accepted (brief 323)."""

    code = "IMAGE_REFUSED"


class ImageUnsupported(ImageRefused):
    code = "IMAGE_FORMAT_NOT_SUPPORTED"


class ImageUnreadable(ImageRefused):
    code = "IMAGE_UNREADABLE"


class ImageTooLarge(ImageRefused):
    code = "IMAGE_TOO_LARGE"


__all__ = ["AppError", "ImageRefused", "ImageTooLarge", "ImageUnreadable", "ImageUnsupported"]
