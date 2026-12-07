"""Unit tests for store.api_keys that need no database."""
from __future__ import annotations

import re
from datetime import datetime, timezone
from uuid import uuid4

import pytest

from store import api_keys
from store.errors import StoreInvalidInput


def test_key_format():
    k = api_keys.generate_key()
    assert re.fullmatch(r"rk_live_[A-Za-z0-9_-]{32}", k)


def test_keys_are_unique():
    assert len({api_keys.generate_key() for _ in range(200)}) == 200


def test_hash_is_sha256_hex_and_not_the_key():
    k = api_keys.generate_key()
    h = api_keys.hash_key(k)
    assert re.fullmatch(r"[0-9a-f]{64}", h)
    assert k not in h


def test_repr_never_contains_hash():
    rec = api_keys.ApiKey(id=uuid4(), tenant_id=uuid4(), name="ci", prefix="rk_live_", scopes=("read",),
                          created_by=None, created_at=datetime.now(timezone.utc), hash="ab" * 32)
    assert "ab" * 32 not in repr(rec)
    assert not rec.revoked


@pytest.mark.parametrize("name,scopes", [
    ("", ["read"]), ("   ", ["read"]), ("x" * 201, ["read"]),
    ("ci", []), ("ci", "read"), ("ci", ["Read"]), ("ci", ["drop table"]), ("ci", ["a:b:c"]),
])
def test_invalid_input_rejected_before_sql(name, scopes):
    with pytest.raises(StoreInvalidInput) as e:
        api_keys.create(object(), name, scopes)  # session never touched
    assert e.value.code == "STORE_INVALID_INPUT"
