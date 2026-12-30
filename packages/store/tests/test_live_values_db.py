"""Brief 381: a live value in a narrow row, on a real Postgres with RLS. Every read gives the same answer whether the
values are in the old table, the new one or both; the move is stopped and gone on with; tenants stay apart."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from store import connections as cn
from store import changeovers, motion, service_session
from store.live_values_move import move_values
from test_connections_db import T0, connected

ADDR = ["State", "Count", "Speed"]


def at(seconds):
    return T0 + timedelta(seconds=seconds)


def values(n=200):
    out = []
    for i in range(n):
        out += [cn.SignalIn("State", at(i), "RUN" if i < 150 else "STOP"), cn.SignalIn("Count", at(i), i),
                cn.SignalIn("Speed", at(i) + timedelta(milliseconds=3), 12.5)]
    return out


def set_writes_new(engine, on):
    with engine.begin() as c:
        c.execute(text("update connection_value_store set writes_new = :v"), {"v": on})


def answers(s, c):
    """Every read of the values, in one dictionary: two of these must be equal."""
    now = at(1000)
    return {
        "between": cn.signals_between(s, c.id, T0, now),
        "some": cn.signals_between(s, c.id, at(10), at(20), addresses=["Count"]),
        "before": cn.last_before(s, c.id, at(100), ADDR),
        "stamps": cn.timestamps_since(s, c.id, at(190)),
        "latest": cn.latest_values(s, c.id, ADDR),
        "next": cn.next_signal_at(s, c.id, at(5)),
        "last": cn.last_signal_at(s, c.id),
        "any": (cn.any_signal_between(s, c.id, at(5), at(6)), cn.any_signal_between(s, c.id, at(900), at(901))),
        "lag": (cn.source_lag(s, c.id, T0), cn.source_lag(s, c.id, T0, 5.0)),
        "changeover": changeovers.signals(s, c.id, "Count", at(10), at(30)),
        "oldest": changeovers.oldest_value(s, c.id, ADDR),
        "motion": motion.readings(s, c.id, "Count", T0, at(600)),
    }


@pytest.fixture
def clean(engine):
    with engine.begin() as c:
        c.execute(text("delete from connection_value"))
        c.execute(text("delete from connection_signal"))
    set_writes_new(engine, True)
    yield engine
    set_writes_new(engine, True)


def count(engine, table, cid):
    where = ("series_id in (select id from connection_series where connection_id = :c)"
             if table == "connection_value" else "connection_id = :c")
    with engine.connect() as c:
        return c.execute(text(f"select count(*) from {table} where {where}"), {"c": cid}).scalar_one()


def upload(s, cid, items):
    """In batches, each received a second after its last value."""
    return [cn.save_signals(s, cid, items[i:i + 60], received_at=max(x.ts for x in items[i:i + 60]) + timedelta(seconds=9))
            for i in range(0, len(items), 60)]


def test_same_answers_from_old_new_and_both(clean, a):
    got = []
    for mode in ("old", "new", "both"):
        with a() as s:
            _ln, m1, _m2, c = connected(s)
            cn.save_map(s, c.id, [cn.MapIn("State", m1.id, "run_state", {})])
        items = values()
        set_writes_new(clean, mode == "new")
        with a() as s:
            upload(s, c.id, items[:300] if mode == "both" else items)
        if mode == "both":
            set_writes_new(clean, True)
            with a() as s:
                upload(s, c.id, items[300:])
        with a() as s:
            got.append(answers(s, c))
        expect = {"old": (600, 0), "new": (0, 600), "both": (300, 300)}[mode]
        assert (count(clean, "connection_signal", c.id), count(clean, "connection_value", c.id)) == expect
    assert got[0] == got[1] == got[2]
    assert got[0]["any"] == (True, False) and len(got[0]["between"]) == 600


def test_a_resend_is_a_duplicate_across_both_tables(clean, a):
    with a() as s:
        _ln, _m1, _m2, c = connected(s)
    items = values(20)
    set_writes_new(clean, False)
    with a() as s:
        assert cn.save_signals(s, c.id, items, received_at=at(30)).accepted == 60
    set_writes_new(clean, True)
    with a() as s:
        r = cn.save_signals(s, c.id, items + [cn.SignalIn("Count", at(21), 21)], received_at=at(40))
        assert (r.accepted, r.duplicates) == (1, 60)
        assert cn.save_signals(s, c.id, [cn.SignalIn("Count", at(21), 99)], received_at=at(41)).accepted == 0
    set_writes_new(clean, False)                     # a late upload through the old path does not double a value
    with a() as s:
        assert cn.save_signals(s, c.id, [cn.SignalIn("Count", at(21), 21)], received_at=at(42)).accepted == 0


def test_the_move_stops_goes_on_and_changes_nothing(clean, a):
    with a() as s:
        _ln, _m1, _m2, c = connected(s)
    set_writes_new(clean, False)
    with a() as s:
        upload(s, c.id, values())
    with a() as s:
        before = answers(s, c)
    ticks = iter(range(100))
    first = move_values(clean, batch=70, max_seconds=3, clock=lambda: next(ticks))
    assert 0 < first["moved_values"] < 600 and first["connections_left"] == 1
    with a() as s:
        assert cn.writes_new(s) and answers(s, c) == before
    rest = move_values(clean, batch=70)
    assert first["moved_values"] + rest["moved_values"] == 600 and rest["connections_left"] == 0
    assert move_values(clean)["moved_values"] == 0
    with a() as s:
        assert answers(s, c) == before


def test_removal_takes_old_and_new_rows(clean, a):
    with a() as s:
        _ln, _m1, _m2, c = connected(s)
    set_writes_new(clean, False)
    with a() as s:
        upload(s, c.id, values()[:300])
    set_writes_new(clean, True)
    with a() as s:
        upload(s, c.id, values()[300:])
    with service_session(clean) as s:
        todo = dict(cn.removable(s, c.id, at(180)))
        assert set(todo) == set(ADDR)
        assert sum(cn.remove_batch(s, c.id, addr, keep, batch=10_000) for addr, keep in todo.items()) > 500
        assert cn.removable(s, c.id, at(180)) == []
    with a() as s:
        assert {r.address for r in cn.signals_between(s, c.id, T0, at(180))} == set(ADDR)
        assert len(cn.signals_between(s, c.id, T0, at(1000))) == 3 * 21


def test_tenants_stay_apart(clean, a, b):
    with a() as s:
        _ln, _m1, _m2, c = connected(s)
        upload(s, c.id, values(5))
    with b() as s:
        for table in ("connection_series", "connection_value", "connection_signal_all"):
            assert s.conn.execute(text(f"select count(*) from {table}")).scalar_one() == 0
    with a() as s:
        sid = s.conn.execute(text("select id from connection_series limit 1")).scalar_one()
    with pytest.raises(Exception, match="foreign key|row-level"):
        with b() as s:
            s.conn.execute(text("insert into connection_value (ts, series_id, tenant_id) values (:a, :s, :t)"),
                           {"a": at(999), "s": sid, "t": s.tenant_id})


def test_a_value_takes_at_most_a_third(clean, a):
    """376 measured 338 bytes a value; the reference plant of docs/connect/collector.md sends one a second a signal."""
    with a() as s:
        _ln, _m1, _m2, c = connected(s)
    with clean.begin() as db:
        db.execute(text("truncate connection_value"))          # other tests' dead rows are not this one's bytes
    names = [f"ns=2;s=Line1.Machine{m:02d}.{k}" for m in range(10) for k in ("PartCount", "Speed")]
    for first in range(0, 3000, 100):
        with a() as s:
            cn.save_signals(s, c.id, [cn.SignalIn(n, at(i), float(i)) for i in range(first, first + 100) for n in names],
                            received_at=at(first + 100))
    with clean.connect() as db:
        size, n = db.execute(text("select pg_total_relation_size('connection_value'), "
                                  "(select count(*) from connection_value)")).one()
    assert n == 60_000
    print(f"bytes per value: {size / n:.1f}")
    assert size / n <= 338 / 3


def test_is_the_state_known_reads_one_value_a_machine(clean, a):
    """The live page asks it every few seconds while a line catches up; it read every value since the link came back."""
    from store import catch_up, machines

    names = [f"Sample {i:02d}" for i in range(40)]
    with a() as s:
        ln, _m1, _m2, c = connected(s)
        made = {n: machines.create(s, ln.id, n).id for n in names}
        cn.save_map(s, c.id, [cn.MapIn(n, made[n], "run_state", {"running": [1]}) for n in names])
        upload(s, c.id, [cn.SignalIn(n, at(0), 1) for n in names])
        s.conn.execute(text("update connection set status = 'on' where id = :c"), {"c": c.id})
        catch_up.start(s, c.id, from_ts=at(-3600), reconnected_at=at(-60))
        assert catch_up.not_known(s, list(made.values())) == set()
    with clean.begin() as db:
        db.execute(text("insert into connection_value (ts, value_num, series_id, tenant_id) select "
                        "cast(:a as timestamptz) + g * interval '1 second', g % 2, k.id, k.tenant_id "
                        "from connection_series k cross join generate_series(1000, 5000) g where k.connection_id = :c"),
                   {"a": T0, "c": c.id})
        db.execute(text("analyze"))
    with a() as s:
        plan = s.conn.execute(text(
            "explain (analyze, buffers, format json) select m.id from machine m where m.id = any(:ids) and "
            + catch_up.NOT_KNOWN_SQL.format(machine="m.id")), {"ids": list(made.values())}).scalar_one()[0]["Plan"]
        read = plan["Shared Hit Blocks"] + plan["Shared Read Blocks"]
        assert read < 20 * len(names), f"{read} blocks for {len(names)} machines"
        assert catch_up.not_known(s, list(made.values())) == set()


def test_nothing_reads_the_old_table_alone():
    """While values move, a reader of only one table misses some: two of brief 382's did when the briefs met."""
    import ast
    from pathlib import Path

    import store

    root = Path(store.__file__).parent
    only_old = {"old_connections", "old_addresses", "move_batch"}                   # the move itself
    for path in sorted(root.rglob("*.py")):
        src = path.read_text(encoding="utf-8")
        for fn in (n for n in ast.walk(ast.parse(src)) if isinstance(n, ast.FunctionDef)):
            sql = " ".join(c.value for c in ast.walk(fn) if isinstance(c, ast.Constant) and isinstance(c.value, str)
                           and c is not (fn.body[0].value if isinstance(fn.body[0], ast.Expr) else None))
            both = "connection_value" in sql or {"values_at", "first_values", "newest_ts"} & {
                n.id for n in ast.walk(fn) if isinstance(n, ast.Name)}
            if "from connection_signal " in sql and not both and fn.name not in only_old:
                raise AssertionError(f"{path.name}: {fn.name} reads connection_signal without connection_value")
