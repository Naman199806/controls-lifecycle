"""Pure rules of store.tenants (no database)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from store import StoreInvalidTransition
from store.errors import StoreInvalidInput
from store import tenants


def test_token_is_random_and_only_hash_is_kept():
    t1, t2 = tenants.new_token(), tenants.new_token()
    assert t1 != t2 and t1.startswith("inv_") and len(t1) > 40
    h = tenants.hash_token(t1)
    assert len(h) == 64 and t1 not in h and h == tenants.hash_token(t1)


def test_invite_expires_in_seven_days():
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    assert tenants.invite_expiry(now) == now + timedelta(days=7)


@pytest.mark.parametrize("role,ok", [("owner", True), ("admin", True), ("member", False), (None, False)])
def test_only_owner_and_admin_manage(role, ok):
    assert tenants.can_manage(role) is ok


def test_validate_invite_input():
    assert tenants.validate_invite(" Ops@Example.COM ", "member") == ("ops@example.com", "member")
    for email in ("", "no-at-sign", "a" * 400 + "@x.io"):
        with pytest.raises(StoreInvalidInput):
            tenants.validate_invite(email, "member")
    for role in ("owner", "viewer", "root"):
        with pytest.raises(StoreInvalidInput):
            tenants.validate_invite("a@b.co", role)


def test_validate_name():
    assert tenants.validate_name("  Acme Plant  ") == "Acme Plant"
    for bad in ("", "   ", "x" * 201):
        with pytest.raises(StoreInvalidInput):
            tenants.validate_name(bad)


def test_member_cannot_remove_others_but_can_leave():
    with pytest.raises(tenants.TenantForbidden):
        tenants.check_removal("member", "member", owner_count=1, self_removal=False)
    tenants.check_removal("member", "member", owner_count=1, self_removal=True)


def test_non_member_cannot_remove():
    with pytest.raises(tenants.TenantForbidden):
        tenants.check_removal(None, "member", owner_count=1, self_removal=False)


def test_admin_cannot_remove_owner():
    with pytest.raises(tenants.TenantForbidden):
        tenants.check_removal("admin", "owner", owner_count=2, self_removal=False)
    tenants.check_removal("admin", "member", owner_count=1, self_removal=False)
    tenants.check_removal("admin", "admin", owner_count=1, self_removal=False)


def test_last_owner_is_protected():
    with pytest.raises(tenants.LastOwnerError) as e:
        tenants.check_removal("owner", "owner", owner_count=1, self_removal=True)
    assert isinstance(e.value, StoreInvalidTransition) and e.value.code == "STORE_LAST_OWNER"
    tenants.check_removal("owner", "owner", owner_count=2, self_removal=False)


def test_unknown_target_is_not_found():
    from store import StoreNotFound
    with pytest.raises(StoreNotFound):
        tenants.check_removal("owner", None, owner_count=1, self_removal=False)


def test_error_codes():
    assert tenants.TenantForbidden.code == "STORE_FORBIDDEN"
    assert tenants.LastOwnerError.code == "STORE_LAST_OWNER"
