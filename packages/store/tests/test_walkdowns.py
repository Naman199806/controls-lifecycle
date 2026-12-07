"""Walkdown observation validation: pure checks that run before any SQL."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

import pytest

from store.errors import StoreInvalidInput
from store.walkdowns import KINDS, MAX_BATCH, ObservationIn, uuid7, validate

NOW = datetime(2026, 12, 7, 9, 30, tzinfo=timezone.utc)
DEV = uuid.uuid4()


def obs(kind, **kw):
    return ObservationIn(id=uuid.uuid4(), kind=kind, observed_at=NOW, **kw)


def test_kinds_match_migration():
    sql = (__import__("pathlib").Path(__file__).resolve().parents[3] / "db" / "migrations"
           / "0012_walkdowns.sql").read_text(encoding="utf-8")
    for k in KINDS:
        assert f"'{k}'" in sql
    assert MAX_BATCH == 200


@pytest.mark.parametrize("o", [
    obs("confirm", device_id=DEV),
    obs("missing", device_id=DEV, note="empty slot"),
    obs("wrong_part", device_id=DEV, seen_catalog_number="1756-IB16/B"),
    obs("spares", device_id=DEV, spares_on_shelf=0),
    obs("note", note="door latch broken"),
    obs("add_device", seen_catalog_number="25B-D010N104", device_name="Drive 3", cabinet="MCC-1"),
    obs("nameplate", device_id=DEV, seen_catalog_number="1756-L83E", origin="nameplate_ai", confidence=0.82),
])
def test_valid_observations_pass(o):
    validate(o)


@pytest.mark.parametrize("o, field", [
    (obs("teleport", device_id=DEV), "kind"),
    (obs("confirm"), "device_id"),
    (obs("wrong_part", device_id=DEV), "seen_catalog_number"),
    (obs("wrong_part", device_id=DEV, seen_catalog_number="   "), "seen_catalog_number"),
    (obs("add_device", device_name="Drive"), "seen_catalog_number"),
    (obs("spares", device_id=DEV), "spares_on_shelf"),
    (obs("spares", device_id=DEV, spares_on_shelf=-1), "spares_on_shelf"),
    (obs("note", note="x" * 2001), "note"),
    (obs("note"), "note"),
    (obs("nameplate", device_id=DEV, seen_catalog_number="1756-L83E", origin="ai", confidence=0.5), "origin"),
    (obs("nameplate", device_id=DEV, seen_catalog_number="1756-L83E", origin="nameplate_ai", confidence=1.5),
     "confidence"),
    (obs("confirm", device_id=DEV, seen_catalog_number="x" * 121), "seen_catalog_number"),
])
def test_invalid_observations_raise_with_field(o, field):
    with pytest.raises(StoreInvalidInput) as e:
        validate(o)
    assert e.value.details["field"] == field


def test_naive_timestamp_rejected():
    o = ObservationIn(id=uuid.uuid4(), kind="confirm", device_id=DEV, observed_at=datetime(2026, 1, 1))
    with pytest.raises(StoreInvalidInput):
        validate(o)


def test_uuid7_is_version_7_and_sortable():
    a, b = uuid7(), uuid7()
    assert a.version == 7 and b.version == 7
    assert str(a)[:8] <= str(b)[:8]
