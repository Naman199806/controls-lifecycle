"""store.embed_tokens pure helpers (brief 117): origins, token shape, frame-ancestors, channel mapping."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest

from store import embed_tokens as et
from store.errors import StoreInvalidInput


@pytest.mark.parametrize("raw, want", [
    ("https://acme.maintainx.com", "https://acme.maintainx.com"),
    ("https://ACME.Fiixsoftware.com/", "https://acme.fiixsoftware.com"),
    ("https://teams.microsoft.com", "https://teams.microsoft.com"),
    ("https://maximo.plant.local:9443", "https://maximo.plant.local:9443"),
    ("http://localhost:3000", "http://localhost:3000"),
    ("http://127.0.0.1:8080", "http://127.0.0.1:8080"),
])
def test_origin_normalized(raw, want):
    assert et.normalize_origin(raw) == want


@pytest.mark.parametrize("raw", [
    "", "*", "https://*.maintainx.com", "http://cmms.example.com", "https://cmms.example.com/path",
    "javascript:alert(1)", "https://cmms.example.com?x=1", "ftp://x.example.com", "https://a b.com",
    "'self'", "https://cmms.example.com; script-src *",
])
def test_bad_origin_refused(raw):
    with pytest.raises(StoreInvalidInput):
        et.normalize_origin(raw)


def test_origins_deduped_and_bounded():
    assert et.clean_origins(["https://a.example.com", "https://A.example.com/"]) == ["https://a.example.com"]
    with pytest.raises(StoreInvalidInput):
        et.clean_origins([f"https://h{i}.example.com" for i in range(et.MAX_ORIGINS + 1)])


def test_token_shape_and_hash():
    t = et.generate_token()
    assert t.startswith(et.TOKEN_PREFIX) and len(t) == len(et.TOKEN_PREFIX) + et.TOKEN_RANDOM_CHARS
    assert et.generate_token() != t
    assert len(et.hash_token(t)) == 64 and et.hash_token(t) == et.hash_token(t)


def test_frame_ancestors_lists_only_clean_origins():
    assert et.frame_ancestors([]) == "'self'"
    assert et.frame_ancestors(["https://a.example.com", "https://teams.microsoft.com"]) == \
        "'self' https://a.example.com https://teams.microsoft.com"


def _grant(origins=(), scope="machine"):
    mid, lid = uuid.uuid4(), uuid.uuid4()
    return et.Grant(token_id=uuid.uuid4(), tenant_id=uuid.uuid4(), user_id=uuid.uuid4(), scope=scope,
                    machine_id=mid if scope == "machine" else None, line_id=lid if scope == "line" else None,
                    allowed_origins=tuple(origins))


def test_parent_origin_check():
    g = _grant(["https://acme.maintainx.com"])
    assert et.parent_allowed(g, None)                                # opened on its own (QR on a tablet)
    assert et.parent_allowed(g, "")
    assert et.parent_allowed(g, "https://acme.maintainx.com")
    assert et.parent_allowed(g, "https://ACME.maintainx.com/")
    assert not et.parent_allowed(g, "https://evil.example.com")
    assert not et.parent_allowed(g, "not an origin")
    assert not et.parent_allowed(_grant(), "https://acme.maintainx.com")   # no origins: no framing elsewhere
    assert et.parent_allowed(_grant(), "https://app.racklore.test", self_origin="https://app.racklore.test")


def test_expiry_check():
    now = datetime(2026, 12, 8, tzinfo=timezone.utc)
    assert et.expires_from_days(30, now=now) == now + timedelta(days=30)
    with pytest.raises(StoreInvalidInput):
        et.expires_from_days(0, now=now)
    with pytest.raises(StoreInvalidInput):
        et.expires_from_days(et.MAX_DAYS + 1, now=now)


def test_secret_ref_only_chat_env():
    assert et.clean_secret_ref(None) is None
    assert et.clean_secret_ref("env:CHAT_SLACK_TOKEN_PLANT2") == "env:CHAT_SLACK_TOKEN_PLANT2"
    for bad in ("env:DATABASE_URL", "vault:x", "xoxb-123", "env:CHAT_lower"):
        with pytest.raises(StoreInvalidInput):
            et.clean_secret_ref(bad)


def test_line_for_channel():
    lid = uuid.uuid4()
    inst = et.InstallGrant(install_id=uuid.uuid4(), tenant_id=uuid.uuid4(), user_id=uuid.uuid4(), platform="slack",
                           workspace_id="T1", channel_lines={"C1": {"line_id": str(lid), "name": "#line-4"}},
                           secret_ref=None)
    assert et.line_for_channel(inst, "C1") == lid
    assert et.line_for_channel(inst, "C2") is None
