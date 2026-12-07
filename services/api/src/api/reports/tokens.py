"""Design tokens shared by the Excel and PDF renderers (apps/web/app/globals.css, docs/design-system.md)."""
from __future__ import annotations

# (soft background, strong text) per lifecycle status: --color-status-*-soft / --color-status-*
STATUS_FILLS: dict[str, tuple[str, str]] = {
    "active": ("E3F4EA", "1F8A4C"),
    "active_mature": ("E6EEFB", "2F6FD0"),
    "end_of_life": ("FDF0DC", "C77700"),
    "discontinued": ("FBE6E4", "C2342B"),
    "unknown": ("ECEEF1", "6B7685"),
}
INK = "121820"          # --color-ink
INK_MUTED = "556171"    # --color-ink-muted
LINE = "DDE1E7"         # --color-line
SUNKEN = "EEF0F3"       # --color-surface-sunken

__all__ = ["INK", "INK_MUTED", "LINE", "STATUS_FILLS", "SUNKEN"]
