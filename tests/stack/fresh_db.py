"""A throwaway Postgres database on the server ``STORE_TEST_DATABASE_URL`` points at (brief 166).

DB tests used to migrate and fill whatever database the variable named, so they passed only on a fresh server
(DuplicateTable, leftover rows). ``fresh_database(url, label)`` creates an empty, uniquely named database on the same
server, yields its URL (same scheme as given) and drops it afterwards. Used by tests/e2e/conftest.py (one per test
module) and by the API's Postgres route tests.
"""
from __future__ import annotations

import contextlib
import re
import uuid
from collections.abc import Iterator
from urllib.parse import urlsplit, urlunsplit


def with_database(url: str, name: str) -> str:
    return urlunsplit(urlsplit(url)._replace(path="/" + name))


def libpq(url: str) -> str:
    """A URL psycopg accepts (drops a SQLAlchemy driver suffix such as ``+psycopg``)."""
    scheme, rest = url.split("://", 1)
    return "postgresql://" + rest if scheme.startswith("postgres") else url


def _admin(url: str, sql: str) -> None:
    import psycopg

    with psycopg.connect(libpq(url), autocommit=True) as conn:
        conn.execute(sql)


def database_name(label: str) -> str:
    stem = re.sub(r"[^a-z0-9_]", "_", label.lower())[:40]
    return f"t_{stem}_{uuid.uuid4().hex[:8]}"


@contextlib.contextmanager
def fresh_database(url: str, label: str) -> Iterator[str]:
    name = database_name(label)
    _admin(url, f'create database "{name}"')
    try:
        yield with_database(url, name)
    finally:
        try:
            _admin(url, f'drop database if exists "{name}" with (force)')
        except Exception:  # noqa: BLE001 - a leftover database on a throwaway server must not fail the run
            pass
