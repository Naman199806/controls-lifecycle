"""Read-only SQL source (brief 105): allow-listed SELECT queries against a plant database -> CSV for upload.

Used for plants whose data lives in SQL Server / Postgres / MySQL behind Power BI. SELECT only,
allow-listed by name, read-only login and transaction, always rolled back. Never writes.
"""
from .allowlist import MAX_ROWS, AllowedQuery, AllowList
from .errors import SqlLimitError, SqlNotAllowedError, SqlNotSelectError
from .export import export_csv
from .guard import assert_select_only, normalize
from .source import DIALECTS, SqlSource, sqlite_readonly

__all__ = [
    "DIALECTS", "MAX_ROWS", "AllowList", "AllowedQuery", "SqlLimitError", "SqlNotAllowedError", "SqlNotSelectError",
    "SqlSource", "assert_select_only", "export_csv", "normalize", "sqlite_readonly",
]
