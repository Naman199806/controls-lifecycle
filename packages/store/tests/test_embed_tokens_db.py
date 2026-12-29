"""store.embed_tokens against a real Postgres with RLS (brief 117). Skipped without a database.

Embed tokens: scope (machine | line), origins, expiry, revoke, the creator leaving; chat installs: one workspace
per company, channel -> line mapping, disable; chat log: retry-safe by event id. Tenant B sees none of A's rows.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from store import lines, machines, plants
from store import embed_tokens as et
from store.errors import StoreInvalidInput, StoreNotFound


@pytest.fixture
def site(a):
    with a() as s:
        p = plants.create(s, f"Embed plant {uuid.uuid4().hex[:6]}")
        l1 = lines.create(s, p.id, "Line 4")
        l2 = lines.create(s, p.id, "Line 5")
        r4 = machines.create(s, l1.id, "Robot 4")
        r5 = machines.create(s, l2.id, "Robot 5")
    return {"line": l1.id, "other_line": l2.id, "robot4": r4.id, "robot5": r5.id}


def test_machine_token_resolves_once_hashed(a, svc, site):
    with a() as s:
        rec, plain = et.create(s, scope="machine", target_id=site["robot4"],
                               allowed_origins=["https://acme.maintainx.com"], label="MaintainX side panel")
        assert plain.startswith(et.TOKEN_PREFIX) and rec.prefix == plain[:et.DISPLAY_PREFIX_LEN]
        stored = s.conn.execute(text("select token_hash from embed_token where id = :i"), {"i": rec.id}).scalar_one()
        assert stored == et.hash_token(plain) and plain not in stored
    with svc() as ss:
        g = et.resolve(ss, plain)
    assert g is not None and g.scope == "machine" and g.machine_id == site["robot4"]
    assert g.allowed_origins == ("https://acme.maintainx.com",)
    with svc() as ss:
        assert et.resolve(ss, plain + "x") is None
        assert et.resolve(ss, "not-a-token") is None
        assert et.resolve(ss, "") is None


def test_scope_machine_and_line(a, svc, site):
    with a() as s:
        _, m = et.create(s, scope="machine", target_id=site["robot4"])
        _, l = et.create(s, scope="line", target_id=site["line"])
    with svc() as ss:
        gm, gl = et.resolve(ss, m), et.resolve(ss, l)
    with a() as s:
        assert et.in_scope(s, gm, site["robot4"])
        assert not et.in_scope(s, gm, site["robot5"])
        assert et.in_scope(s, gl, site["robot4"])              # Robot 4 is on Line 4
        assert not et.in_scope(s, gl, site["robot5"])          # Robot 5 is on Line 5
        assert et.line_in_scope(gl, site["line"]) and not et.line_in_scope(gl, site["other_line"])
        assert not et.line_in_scope(gm, site["line"])


def test_revoke_and_expiry(a, svc, site):
    with a() as s:
        rec, plain = et.create(s, scope="machine", target_id=site["robot4"])
        old, old_plain = et.create(s, scope="machine", target_id=site["robot4"],
                                   expires_at=datetime.now(timezone.utc) + timedelta(days=1))
        s.conn.execute(text("update embed_token set expires_at = now() - interval '1 minute' where id = :i"),
                       {"i": old.id})
        r = et.revoke(s, rec.id)
        assert r.revoked
        again = et.revoke(s, rec.id)                          # idempotent: keeps the first time
        assert again.revoked_at == r.revoked_at
    with svc() as ss:
        assert et.resolve(ss, plain) is None
        assert et.resolve(ss, old_plain) is None


def test_creator_gone_kills_the_token(engine, a, svc, site):
    with a() as s:
        _, plain = et.create(s, scope="machine", target_id=site["robot4"])
    with engine.begin() as conn:
        conn.execute(text("update embed_token set created_by = null where token_hash = :h"),
                     {"h": et.hash_token(plain)})
    with svc() as ss:
        assert et.resolve(ss, plain) is None


def test_create_checks_target_and_input(a, b, site):
    with b() as s:
        with pytest.raises(StoreNotFound):                    # another company's machine
            et.create(s, scope="machine", target_id=site["robot4"])
    with a() as s:
        with pytest.raises(StoreInvalidInput):
            et.create(s, scope="plant", target_id=site["robot4"])
        with pytest.raises(StoreInvalidInput):
            et.create(s, scope="machine", target_id=site["robot4"], allowed_origins=["https://*.example.com"])
        with pytest.raises(StoreNotFound):
            et.create(s, scope="line", target_id=site["robot4"])     # a machine id is no line


def test_rls_hides_tokens_installs_and_logs(a, b, site):
    with a() as s:
        rec, _ = et.create(s, scope="line", target_id=site["line"])
        inst = et.create_install(s, platform="slack", workspace_id=f"T{uuid.uuid4().hex[:8]}", workspace_name="Acme")
        log = et.record_ask(s, inst.id, event_id="Ev1", channel_id="C1", question="F214 on robot 4", asked_by="Sam")
    with b() as s:
        assert et.list_tokens(s, line_id=site["line"]) == []
        assert s.conn.execute(text("select count(*) from embed_token")).scalar_one() == 0
        assert et.list_installs(s) == []
        assert et.list_log(s).items == []
        with pytest.raises(StoreNotFound):
            et.revoke(s, rec.id)
        with pytest.raises(StoreNotFound):
            et.map_channel(s, inst.id, "C9", site["line"])
        with pytest.raises(StoreNotFound):
            et.finish_ask(s, log.id, status="answered")
    with a() as s:
        assert [t.id for t in et.list_tokens(s, line_id=site["line"])] == [rec.id]


def test_install_workspace_is_one_company(a, b, svc, site):
    ws = f"T{uuid.uuid4().hex[:8]}"
    with a() as s:
        inst = et.create_install(s, platform="slack", workspace_id=ws, workspace_name="Acme",
                                 secret_ref="env:CHAT_SLACK_TOKEN_ACME")
        et.map_channel(s, inst.id, "C04LINE4", site["line"], name="#line-4")
    with b() as s:                                             # brief 371: same answer, but the first still holds it
        assert et.create_install(s, platform="slack", workspace_id=ws).workspace_id == ws
    with svc() as ss:
        assert et.find_install(ss, "slack", ws).install_id == inst.id
    with a() as s:
        assert et.create_install(s, platform="slack", workspace_id=ws).id == inst.id   # again: the same install
        with pytest.raises(StoreNotFound):                    # a line of no company we know
            et.map_channel(s, inst.id, "C2", uuid.uuid4())
        with pytest.raises(StoreInvalidInput):
            et.map_channel(s, inst.id, "bad channel id!", site["line"])
    with svc() as ss:
        g = et.find_install(ss, "slack", ws)
        assert g is not None and g.secret_ref == "env:CHAT_SLACK_TOKEN_ACME"
        assert et.line_for_channel(g, "C04LINE4") == site["line"]
        assert et.find_install(ss, "teams", ws) is None
    with a() as s:
        et.unmap_channel(s, inst.id, "C04LINE4")
        et.set_install_status(s, inst.id, "disabled")
    with svc() as ss:
        assert et.find_install(ss, "slack", ws) is None       # disabled: the bot stays silent


def test_chat_log_is_retry_safe(a, site):
    with a() as s:
        inst = et.create_install(s, platform="teams", workspace_id=str(uuid.uuid4()))
        first = et.record_ask(s, inst.id, event_id="act-1", channel_id="19:abc@thread.tacv2",
                              question="F214 on robot 4", asked_by="Sam Ortiz", line_id=site["line"])
        assert first is not None and first.status == "received"
        assert et.record_ask(s, inst.id, event_id="act-1", channel_id="19:abc@thread.tacv2",
                             question="F214 on robot 4", asked_by="Sam Ortiz") is None
        aid = uuid.uuid4()
        done = et.finish_ask(s, first.id, status="answered", machine_id=site["robot4"], fault_code="F214",
                             answer={"text": "Check the encoder cable [1]", "citations": ["Manual p. 12"]},
                             answer_id=aid, reply_ref="1700000000.000200")
        assert done.status == "answered" and done.answer_id == aid and done.answered_at is not None
        page = et.list_log(s, install_id=inst.id)
        assert [x.id for x in page.items] == [first.id]
        assert page.items[0].asked_by == "Sam Ortiz"
        with pytest.raises(StoreInvalidInput):
            et.finish_ask(s, first.id, status="exploded")
        long = et.record_ask(s, inst.id, event_id="act-2", channel_id="c", question="x" * 5000, asked_by=None)
        assert len(long.question) == et.MAX_QUESTION


def test_line_board_lists_down_machines_first(a, b, site):
    with a() as s:
        s.conn.execute(text("insert into incident (id, tenant_id, machine_id, title, status, severity, fault_code, "
                            "started_at) values (gen_random_uuid(), :t, :m, 'J2 encoder', 'open', 1, 'F214', now())"),
                       {"t": s.tenant_id, "m": site["robot4"]})
        lines.create(s, plants.create(s, f"Other {uuid.uuid4().hex[:5]}").id, "Empty")
        machines.create(s, site["line"], "Aardvark press")
        board = et.line_board(s, site["line"])
    assert board.line_name == "Line 4"
    assert [m.name for m in board.machines] == ["Robot 4", "Aardvark press"]
    assert board.machines[0].open_faults == 1 and board.machines[0].top_code == "F214"
    assert board.machines[1].open_faults == 0 and board.machines[1].top_title is None
    with b() as s:
        with pytest.raises(StoreNotFound):
            et.line_board(s, site["line"])
