"""Pure-Python checks: cursors, limits, JWT claims. No database."""
import base64
import json
from uuid import uuid4

import pytest

from store import StoreInvalidCursor
from store.pagination import DEFAULT_LIMIT, MAX_LIMIT, clamp_limit, decode_cursor, encode_cursor
from store.session import claims_json


def test_cursor_round_trip():
    k = str(uuid4())
    c = encode_cursor("device", [k])
    assert "=" not in c
    assert decode_cursor("device", c) == [k]


def test_none_cursor_is_first_page():
    assert decode_cursor("device", None) is None


@pytest.mark.parametrize("bad", ["", "not-base64!!", base64.urlsafe_b64encode(b"[1,2]").decode(),
                                 base64.urlsafe_b64encode(b'{"k":"device"}').decode()])
def test_bad_cursor(bad):
    with pytest.raises(StoreInvalidCursor) as e:
        decode_cursor("device", bad)
    assert e.value.code == "STORE_INVALID_CURSOR"
    assert e.value.details["list"] == "device"


def test_cursor_from_other_list_rejected():
    c = encode_cursor("plant", [str(uuid4())])
    with pytest.raises(StoreInvalidCursor):
        decode_cursor("device", c)


def test_clamp_limit():
    assert clamp_limit(None) == DEFAULT_LIMIT
    assert clamp_limit(0) == 1
    assert clamp_limit(-5) == 1
    assert clamp_limit(10) == 10
    assert clamp_limit(MAX_LIMIT + 1) == MAX_LIMIT


def test_claims_json():
    u, t = uuid4(), uuid4()
    c = json.loads(claims_json(u, t))
    assert c == {"sub": str(u), "role": "authenticated", "tenant_id": str(t)}
