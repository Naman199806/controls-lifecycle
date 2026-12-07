"""Shared fakes and fixtures for the catalog bootstrap tests. No network, no real LLM.

Not a conftest.py on purpose: other suites do ``from conftest import ...`` and a second conftest
module in the same session would shadow theirs. Import this module first: it puts the repo
root on sys.path so ``scripts.catalog_bootstrap`` imports.
"""
from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ai.features.lifecycle_research import FetchedPage  # noqa: E402


class HttpError(Exception):
    """Stands in for urllib's HTTPError: carries an HTTP status as ``code``."""

    def __init__(self, code: int):
        super().__init__(f"HTTP {code}")
        self.code = code


class FakeWeb:
    """url -> (status, text); robots.txt per host. Records every request."""

    def __init__(self, pages=None, robots=None):
        self.pages = dict(pages or {})
        self.robots = dict(robots or {})  # host -> text | int status | Exception
        self.calls: list[str] = []

    def fetch(self, url: str) -> FetchedPage:
        self.calls.append(url)
        now = datetime.now(timezone.utc)
        if url.endswith("/robots.txt"):
            host = url.split("/")[2]
            r = self.robots.get(host, "")
            if isinstance(r, Exception):
                raise r
            if isinstance(r, int):
                raise HttpError(r)
            return FetchedPage(url, 200, r, now)
        status, text = self.pages.get(url, (404, ""))
        if status >= 400:
            raise HttpError(status)
        return FetchedPage(url, status, text, now)


class MemoryDocs:
    def __init__(self):
        self.blobs: dict[tuple[str, str], bytes] = {}

    def put(self, ref, tenant_id, data):
        self.blobs[(tenant_id, ref)] = data

    def get(self, ref, tenant_id):
        from jobqueue.errors import DocumentNotFound

        try:
            return self.blobs[(tenant_id, ref)]
        except KeyError:
            raise DocumentNotFound("missing") from None


class Clock:
    def __init__(self):
        self.t = 1000.0
        self.slept: list[float] = []

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.slept.append(s)
        self.t += s


@pytest.fixture
def web():
    return FakeWeb()


@pytest.fixture
def docs():
    return MemoryDocs()


@pytest.fixture
def clock():
    return Clock()
