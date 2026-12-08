"""SELECT-only guard. A second line of defence: the first is a read-only database login.

The text is scanned with string literals, quoted identifiers and comments masked, so `'drop'` in a string
is data and `/* */ delete` is still a DELETE. Accepted: exactly one statement starting with SELECT or
WITH, with no write, DDL, transaction-control, execute or file/extension keyword anywhere.
"""
from __future__ import annotations

import re

from .errors import SqlNotSelectError

FORBIDDEN = (
    "insert", "update", "delete", "merge", "upsert", "drop", "alter", "create", "truncate", "rename",
    "grant", "revoke", "deny", "exec", "execute", "call", "into", "copy", "attach", "detach", "pragma",
    "vacuum", "reindex", "lock", "set", "begin", "commit", "rollback", "savepoint", "declare",
    "load_extension", "outfile", "dumpfile", "openrowset", "opendatasource", "openquery", "xp_cmdshell",
    "dblink", "pg_read_file", "pg_read_binary_file", "lo_import", "lo_export", "pg_sleep", "shutdown",
)
_FORBIDDEN_RE = re.compile(r"\b(" + "|".join(FORBIDDEN) + r")\b", re.IGNORECASE)
_TOKEN = re.compile(
    r"--[^\n]*"                    # line comment
    r"|/\*.*?(?:\*/|$)"            # block comment (unterminated: to the end)
    r"|'(?:[^']|'')*(?:'|$)"       # string literal
    r"|\"(?:[^\"]|\"\")*(?:\"|$)"  # quoted identifier
    r"|\[[^\]]*(?:\]|$)"           # [SQL Server identifier]
    r"|`[^`]*(?:`|$)",             # `MySQL identifier`
    re.DOTALL,
)


def _mask(sql: str) -> str:
    def repl(m: re.Match) -> str:
        t = m.group(0)
        return " " if t.startswith(("--", "/*")) else "x"
    return _TOKEN.sub(repl, sql)


def normalize(sql: str) -> str:
    """Whitespace-collapsed text without a trailing semicolon: how allow-listed SQL is compared."""
    text = " ".join((sql or "").split())
    return text[:-1].rstrip() if text.endswith(";") else text


def assert_select_only(sql: str) -> str:
    """Return the normalized statement, or raise SqlNotSelectError."""
    if not isinstance(sql, str) or not sql.strip():
        raise SqlNotSelectError("the query is empty")
    masked = _mask(sql).strip()
    if masked.endswith(";"):
        masked = masked[:-1].rstrip()
    if ";" in masked:
        raise SqlNotSelectError("one statement only")
    first = (masked.split(None, 1) or [""])[0].lower()
    if first not in ("select", "with"):
        raise SqlNotSelectError("only SELECT queries are allowed", details={"starts_with": first[:20]})
    hit = _FORBIDDEN_RE.search(masked)
    if hit:
        raise SqlNotSelectError(f"keyword {hit.group(1).upper()} is not allowed in a read-only query",
                                details={"keyword": hit.group(1).lower()})
    return normalize(sql)


__all__ = ["FORBIDDEN", "assert_select_only", "normalize"]
