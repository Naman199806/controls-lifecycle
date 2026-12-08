"""Typed errors of the read-only SQL source (codes are stable strings, see docs/migration/sql-database.md)."""
from __future__ import annotations

from collector.errors import CollectorError


class SqlNotSelectError(CollectorError):
    """The text is not one plain SELECT (or WITH ... SELECT) statement."""
    code = "COLLECTOR_SQL_NOT_SELECT"


class SqlNotAllowedError(CollectorError):
    """The query (or its parameters) is not on the site's allow list."""
    code = "COLLECTOR_SQL_NOT_ALLOWED"


class SqlLimitError(CollectorError):
    """The query returned more rows than its allow-list entry permits."""
    code = "COLLECTOR_SQL_TOO_MANY_ROWS"
