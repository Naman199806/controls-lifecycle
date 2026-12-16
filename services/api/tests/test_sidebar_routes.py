"""Your sidebar (brief 221): the shape and size rules. Routes, tenant isolation and RLS run on a real Postgres in
tests/e2e/test_your_sidebar.py."""
from __future__ import annotations

import pytest

from store import sidebar_prefs as sidebar
from store.errors import StoreInvalidInput


def pins(*keys):
    return [{"key": k} for k in keys]


def test_prefs_shape_is_bounded():
    doc = sidebar.check_prefs([{"key": "home"}, {"key": "tickets", "label": " My queue ", "group": "Daily"}], ["Daily"])
    assert doc == {"pins": [{"key": "home"}, {"key": "tickets", "label": "My queue", "group": "Daily"}], "groups": ["Daily"]}
    for bad_pins, groups in (
        (pins("tickets", "home"), []),                                    # Home first
        (pins("home", "tickets", "tickets"), []),
        (pins("home", "../x"), []),
        (pins("home", *[f"p{i}" for i in range(sidebar.MAX_STORED)]), []),
        ([{"key": "home"}, {"key": "a", "label": "x" * 25}], []),
        ([{"key": "home"}, {"key": "a", "group": "Nope"}], []),
        (pins("home"), [f"g{i}" for i in range(7)]),
        (pins("home"), ["Daily", "daily"]),
    ):
        with pytest.raises(StoreInvalidInput):
            sidebar.check_prefs(bad_pins, groups)


def test_at_most_three_locks_and_known_roles():
    assert sidebar.check_plant({"line_owner": ["home", "tickets"]}, ["tickets", "book", "pm"])[1] == ["tickets", "book", "pm"]
    for defaults, locked in (({}, ["a", "b", "c", "d"]), ({}, ["home"]), ({"admin": ["home"]}, []),
                             ({"manager": [f"p{i}" for i in range(13)]}, [])):
        with pytest.raises(StoreInvalidInput):
            sidebar.check_plant(defaults, locked)
