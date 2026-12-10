"""store.adoption (brief 148) against a real Postgres with RLS: stops and uses read from records we already keep,
each use with its channel, the line list, and who may see the coaching view. Skipped without a DB. Synthetic data."""
from __future__ import annotations

import hashlib
import json
import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from store import adoption, lines, machines, plants, tenant_session
from store.errors import StoreNotFound

UTC = timezone.utc
T0 = datetime(2027, 1, 4, 8, 0, tzinfo=UTC)          # Monday
WIN = dict(since=T0 - timedelta(days=1), until=T0 + timedelta(days=7),
           uses_since=T0 - timedelta(days=1, minutes=10), uses_until=T0 + timedelta(days=7, hours=8))


def h(x: str) -> str:
    return hashlib.sha256(x.encode()).hexdigest()


@pytest.fixture
def crew(engine, tenants):
    """Tenant A owner plus a plain member (tech) and a second plain member (op)."""
    t = tenants[0]
    ids = {"owner": t.user_id}
    with engine.begin() as conn:
        for name in ("tech", "op"):
            uid = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'member')"),
                         {"t": t.tenant_id, "u": uid})
            ids[name] = uid
    return {k: (lambda u=u: tenant_session(engine, t.tenant_id, u)) for k, u in ids.items()}, ids


def ex(s, sql, **p):
    s.conn.execute(text(sql), p)


def seed(s, ids):
    """One line, two machines; stops, uses on every channel, and a line list."""
    tag = uuid.uuid4().hex[:6]
    p = plants.create(s, f"Adoption plant {tag}")
    ln = lines.create(s, p.id, f"Bottling line {tag}")
    m1 = machines.create(s, ln.id, "Filler")
    m2 = machines.create(s, ln.id, "Capper")
    other = lines.create(s, p.id, f"Other line {tag}")
    mo = machines.create(s, other.id, "Labeller")
    t = s.tenant_id
    for i, (start, planned, line, mach) in enumerate([
            (T0, False, ln.id, m1.id), (T0 + timedelta(days=1), False, ln.id, m2.id),
            (T0 + timedelta(days=2), True, ln.id, m1.id),            # planned: not a stop
            (T0 + timedelta(days=3), False, other.id, mo.id),        # other line
            (T0 - timedelta(days=3), False, ln.id, m1.id)]):         # before the window
        ex(s, """insert into downtime_event (tenant_id, line_id, machine_id, natural_key, started_at, ended_at, planned)
                 values (:t, :l, :m, :k, :a, :b, :p)""", t=t, l=line, m=mach, k=f"{tag}|{i}", a=start,
           b=start + timedelta(minutes=25), p=planned)
    # answer records: troubleshoot (app) on m1, voice (phone) on the line, one on the other line
    aid = uuid.uuid4()
    for rid, feature, line, mach, by, at in [(aid, "troubleshoot", ln.id, m1.id, ids["tech"], T0 + timedelta(minutes=3)),
                                              (uuid.uuid4(), "voice", ln.id, None, ids["op"], T0 + timedelta(days=1, minutes=4)),
                                              (uuid.uuid4(), "troubleshoot", other.id, mo.id, ids["op"], T0)]:
        ex(s, """insert into answer_record (id, tenant_id, feature, machine_id, line_id, question, answer_text, checks_version,
                                            question_key, answer_hash, period, created_by, created_at)
                 values (:i, :t, :f, :m, :l, 'Why E21?', 'Check the starwheel.', 'x', :q, :h, :p, :u, :c)""",
           i=rid, t=t, f=feature, m=mach, l=line, q=h(str(rid)), h=h("a" + str(rid)), p=date(2027, 1, 4), u=by, c=at)
    ex(s, """insert into answer_feedback (id, tenant_id, answer_id, verdict, created_by, created_at, updated_at)
             values (:i, :t, :a, 'right', :u, :c, :c)""", i=uuid.uuid4(), t=t, a=aid, u=ids["tech"],
       c=T0 + timedelta(minutes=9))
    ex(s, """insert into floor_log (id, tenant_id, machine_id, client_id, content_hash, note, logged_at, logged_by)
             values (:i, :t, :m, :c, :h, 'Cleared the jam', :at, :u)""", i=uuid.uuid4(), t=t, m=m2.id, c=uuid.uuid4(),
       h=h(tag), at=T0 + timedelta(days=1, minutes=20), u=ids["tech"])
    inst = uuid.uuid4()
    ex(s, """insert into chat_install (id, tenant_id, platform, workspace_id, channel_lines)
             values (:i, :t, 'slack', :w, cast(:cl as jsonb))""", i=inst, t=t, w=f"W{tag}",
       cl=json.dumps({"C1": {"line_id": str(ln.id), "name": "#bottling"}}))
    for st, at in (("answered", T0 + timedelta(hours=2)), ("failed", T0 + timedelta(hours=3))):
        ex(s, """insert into chat_log (id, tenant_id, install_id, event_id, channel_id, line_id, question, status, created_at)
                 values (:i, :t, :inst, :e, 'C1', :l, 'E21 again?', :st, :c)""", i=uuid.uuid4(), t=t, inst=inst,
           e=f"{tag}{st}", l=ln.id, st=st, c=at)
    ex(s, """insert into line_member (tenant_id, line_id, user_id, role, display_name) values (:t, :l, :u, 'maintenance', 'Tia Tech')""",
       t=t, l=ln.id, u=ids["tech"])
    ex(s, """insert into line_member (tenant_id, line_id, user_id, role, display_name) values (:t, :l, :u, 'operator', 'Oli Op')""",
       t=t, l=ln.id, u=ids["op"])
    return ln, m1, m2


def test_reads_stops_uses_and_members_of_the_line(crew):
    as_, ids = crew
    with as_["owner"]() as s:
        ln, m1, m2 = seed(s, ids)
        got = adoption.line_data(s, ln.id, **WIN)
    assert [(x.machine_id, x.started_at) for x in got.stops] == [(str(m1.id), T0), (str(m2.id), T0 + timedelta(days=1))]
    assert all(x.id.startswith("downtime:") for x in got.stops)
    seen = {(u.id.split(":")[0], u.kind, u.channel, u.ok) for u in got.uses}
    assert seen == {("answer", "troubleshoot", "app", True), ("answer", "troubleshoot", "phone", True),
                    ("feedback", "answer_rated", "app", True), ("floor", "fix_logged", "floor", True),
                    ("chat", "troubleshoot", "chat", True), ("chat", "troubleshoot", "chat", False)}
    assert [u.at for u in got.uses] == sorted(u.at for u in got.uses)
    assert {u.user_id for u in got.uses if u.channel != "chat"} == {str(ids["tech"]), str(ids["op"])}
    assert all(u.user_id is None for u in got.uses if u.channel == "chat")
    assert [(m.display_name, m.role) for m in got.members] == [("Oli Op", "operator"), ("Tia Tech", "maintenance")]
    assert got.chat_channel is True and got.calendar_tz is None
    assert got.can_coach is True                                    # the company owner


def test_incident_opened_and_fix_events_are_uses(crew):
    as_, ids = crew
    with as_["owner"]() as s:
        ln, m1, _ = seed(s, ids)
        iid = uuid.uuid4()
        ex(s, """insert into incident (id, tenant_id, machine_id, line_id, title, started_at, opened_by, created_at)
                 values (:i, :t, :m, :l, 'Filler E21', :a, :u, :a)""", i=iid, t=s.tenant_id, m=m1.id, l=ln.id,
           a=T0 + timedelta(minutes=1), u=ids["tech"])
        ex(s, """insert into incident_event (id, tenant_id, incident_id, ts, author_id, kind, text, created_at)
                 values (:i, :t, :inc, :ts, :u, 'action', 'Replaced the sensor', :ts)""",
           i=uuid.uuid4(), t=s.tenant_id, inc=iid, ts=T0 + timedelta(minutes=12), u=ids["tech"])
        got = adoption.line_data(s, ln.id, **WIN)
    kinds = {(u.id.split(":")[0], u.kind) for u in got.uses}
    assert ("incident", "troubleshoot") in kinds and ("incident_event", "fix_logged") in kinds


def test_a_plain_member_is_not_a_coach_and_a_line_owner_is(crew):
    as_, ids = crew
    with as_["owner"]() as s:
        ln, _, _ = seed(s, ids)
    with as_["op"]() as s:
        assert adoption.line_data(s, ln.id, **WIN).can_coach is False
    with as_["owner"]() as s:
        ex(s, "update line_member set role = 'owner' where line_id = :l and user_id = :u", l=ln.id, u=ids["op"])
    with as_["op"]() as s:
        assert adoption.line_data(s, ln.id, **WIN).can_coach is True


def test_ever_used_finds_use_before_the_window(crew):
    as_, ids = crew
    with as_["owner"]() as s:
        ln, m1, _ = seed(s, ids)
        early = dict(WIN, uses_since=T0 + timedelta(days=2))
        got = adoption.line_data(s, ln.id, **early)
    assert got.ever_used == {str(ids["tech"]), str(ids["op"])}


def test_calendar_is_read(crew):
    as_, ids = crew
    with as_["owner"]() as s:
        ln, _, _ = seed(s, ids)
        ex(s, """insert into line_shift_calendar (line_id, tenant_id, tz, shifts)
                 values (:l, :t, 'America/Chicago', cast(:sh as jsonb))""", l=ln.id, t=s.tenant_id,
           sh=json.dumps([{"name": "Day", "start": "06:00", "end": "18:00"}]))
        got = adoption.line_data(s, ln.id, **WIN)
    assert got.calendar_tz == "America/Chicago" and got.calendar_shifts == [{"name": "Day", "start": "06:00", "end": "18:00"}]


def test_another_tenant_sees_nothing(crew, b):
    as_, ids = crew
    with as_["owner"]() as s:
        ln, _, _ = seed(s, ids)
    with b() as s, pytest.raises(StoreNotFound):
        adoption.line_data(s, ln.id, **WIN)


def test_reading_writes_nothing(crew, engine):
    as_, ids = crew
    with as_["owner"]() as s:
        ln, _, _ = seed(s, ids)
    q = "select (select count(*) from downtime_event) + (select count(*) from answer_record) + (select count(*) from chat_log)"
    with engine.begin() as conn:
        before = conn.execute(text(q)).scalar_one()
    with as_["owner"]() as s:
        adoption.line_data(s, ln.id, **WIN)
    with engine.begin() as conn:
        assert conn.execute(text(q)).scalar_one() == before
