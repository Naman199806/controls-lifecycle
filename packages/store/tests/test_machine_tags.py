"""Pure rules of the floor app store (brief 110): log validation and the content hash. No database."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

import pytest

from store import machine_tags as mt
from store.errors import StoreInvalidInput

NOW = datetime(2026, 12, 8, 9, 30, tzinfo=timezone.utc)


def log(**kw):
    base = dict(client_id=uuid.uuid4(), machine_id=uuid.uuid4(), logged_at=NOW)
    return mt.LogIn(**{**base, **kw})


def test_new_token_is_random_and_url_safe():
    a, b = mt.new_token(), mt.new_token()
    assert a != b and len(a) >= 22
    assert mt.TOKEN_RE.fullmatch(a) and mt.TOKEN_RE.fullmatch(b)


def test_validate_needs_some_content_and_limits():
    with pytest.raises(StoreInvalidInput):
        mt.validate_log(log())
    mt.validate_log(log(note="Replaced the prox switch"))
    mt.validate_log(log(minutes=0))
    with pytest.raises(StoreInvalidInput):
        mt.validate_log(log(note="x" * 4001))
    with pytest.raises(StoreInvalidInput):
        mt.validate_log(log(minutes=1441))
    with pytest.raises(StoreInvalidInput):
        mt.validate_log(log(note="ok", logged_at=datetime(2026, 12, 8)))   # naive time
    with pytest.raises(StoreInvalidInput):
        mt.validate_log(log(photo_ref="floor-photo-1.jpg"))               # photo needs its type
    with pytest.raises(StoreInvalidInput):
        mt.validate_log(log(parts_used=[{"catalog_number": "", "quantity": 1}]))
    with pytest.raises(StoreInvalidInput):
        mt.validate_log(log(parts_used=[{"catalog_number": "1756-OB16", "quantity": 0}]))


def test_parts_are_normalized():
    p = mt.clean_parts([{"catalog_number": " 1756-ob16e/b ", "quantity": 2}])
    assert p == [{"catalog_number": "1756-OB16E", "series": "B", "raw": "1756-ob16e/b", "quantity": 2}]


def test_content_hash_ignores_key_order_but_not_content():
    cid = uuid.uuid4()
    a = log(client_id=cid, note="Fixed", minutes=20)
    b = log(client_id=cid, machine_id=a.machine_id, minutes=20, note="Fixed")
    c = log(client_id=cid, machine_id=a.machine_id, note="Fixed it", minutes=20)
    assert mt.content_hash(a) == mt.content_hash(b)
    assert mt.content_hash(a) != mt.content_hash(c)
    assert len(mt.content_hash(a)) == 64
