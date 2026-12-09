"""store.sandbox on real Postgres (brief 127): create, token lookup, expiry, purge, budget, RLS, files-only trial."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from store import sandbox as sb
from store.errors import StoreNotFound


def test_create_returns_token_once_and_stores_only_hash(svc):
    with svc() as s:
        made = sb.create(s)
        assert made.token.startswith("sbx_") and made.seconds_left() > 86_000
        stored = s.conn.execute(text("select token_hash from sandbox_session where id = :i"), {"i": made.id}).scalar_one()
        assert stored == sb.hash_token(made.token) and made.token not in stored
        got = sb.get(s, made.token)
        assert got.id == made.id and got.token is None


def test_expired_unknown_and_malformed_tokens_are_not_found(svc):
    with svc() as s:
        made = sb.create(s)
        later = datetime.now(timezone.utc) + timedelta(hours=25)
        for tok, now in [(made.token, later), ("sbx_nope", None), ("x" * 500, None), ("", None)]:
            with pytest.raises(StoreNotFound):
                sb.get(s, tok, now=now)


def test_life_is_capped_at_24_hours(svc):
    with pytest.raises(IntegrityError):
        with svc() as s:
            made = sb.create(s)
            s.conn.execute(text("update sandbox_session set expires_at = created_at + interval '25 hours' "
                                "where id = :i"), {"i": made.id})


def test_purge_deletes_tenant_and_session_only_when_expired(svc):
    with svc() as s:
        old = sb.create(s)
        fresh = sb.create(s, now=old.created_at + timedelta(hours=2))
        n = sb.purge_expired(s, now=old.expires_at + timedelta(seconds=1))
        assert n >= 1
        with pytest.raises(StoreNotFound):
            sb.get(s, old.token, now=old.created_at)  # row is gone, not just expired
        assert s.conn.execute(text("select count(*) from tenant where id = :t"), {"t": old.tenant_id}).scalar_one() == 0
        assert sb.get(s, fresh.token, now=fresh.created_at).id == fresh.id
        assert sb.purge_expired(s, now=old.expires_at + timedelta(seconds=1)) == 0


def test_visited_steps_deduplicate_and_ask_budget_runs_out(svc):
    with svc() as s:
        made = sb.create(s)
        sb.mark_visited(s, made.id, "fault")
        got = sb.mark_visited(s, made.id, "fault")
        assert got.state["visited"] == ["fault"]
        assert sorted(sb.mark_visited(s, made.id, "fix").state["visited"]) == ["fault", "fix"]
        left = [sb.spend_ask(s, made.id) for _ in range(sb.MAX_ASKS + 2)]
        assert left[0] == sb.MAX_ASKS - 1 and left[sb.MAX_ASKS - 1] == 0 and left[-1] is None


def test_unknown_template_refused(svc):
    with svc() as s, pytest.raises(Exception):
        sb.create(s, "real-customer")


def test_sandbox_row_visible_only_to_its_own_tenant(svc, engine, a):
    with svc() as s:
        made = sb.create(s)
    with a() as t:
        assert t.conn.execute(text("select count(*) from sandbox_session where id = :i"), {"i": made.id}).scalar_one() == 0


def test_files_only_trial_is_pinned_and_private(a, b, engine):
    with a() as s:
        t1 = sb.start_trial(s)
        assert (t1.files_only, t1.collector_enabled, t1.network_access) == (True, False, False)
        assert sb.start_trial(s).created_at == t1.created_at  # idempotent
        assert sb.get_trial(s) is not None
    with b() as s:
        assert sb.get_trial(s) is None
    with pytest.raises(IntegrityError):
        with a() as s:
            s.conn.execute(text("update trial_workspace set collector_enabled = true"))
    with pytest.raises(IntegrityError):
        with a() as s:
            s.conn.execute(text("update trial_workspace set network_access = true"))
