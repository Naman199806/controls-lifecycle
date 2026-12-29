"""Brief 373: one source at a time. A line with a live connection's rows and the plant's export of the same time counts
each moment once: live where it was read, the export where it was not. Real Postgres; sample data."""
from __future__ import annotations

import random
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from store import kpis, lines, machines, one_source, plants, service_session
from store.errors import StoreInvalidInput, StoreNotFound

DAY = datetime(2026, 11, 2, tzinfo=timezone.utc)


def at(hour: float, day: datetime = DAY) -> datetime:
    return day + timedelta(hours=hour)


class Line:
    def __init__(self, engine, tenant, set_up: datetime = at(-240)):
        self.engine, self.t = engine, tenant
        self.conn_id = uuid.uuid4()
        with self.session() as s:
            plant = plants.create(s, "Sample plant")
            self.id = lines.create(s, plant.id, "Sample line").id
            self.machine = machines.create(s, self.id, "Sample filler").id
        self.set_up = set_up

    def session(self):
        from store import tenant_session

        return tenant_session(self.engine, self.t.tenant_id, self.t.user_id)

    def sql(self, q: str, **kw):
        with service_session(self.engine) as s:
            s.conn.execute(text(q), {"t": self.t.tenant_id, "l": self.id, "m": self.machine, "c": self.conn_id, **kw})

    def connect(self):
        self.sql("insert into connection (id, tenant_id, line_id, kind, endpoint_label, status, created_at) "
                 "values (:c, :t, :l, 'opcua', 'Sample PLC', 'on', :at)", at=self.set_up)
        return self

    def read(self, a: datetime, b: datetime):
        self.sql("insert into connection_reading (tenant_id, connection_id, stretch_id, started_at, until_at) "
                 "values (:t, :c, :s, :a, :b)", s=uuid.uuid4(), a=a, b=b)
        return self

    def gap(self, a: datetime, b: datetime):
        self.sql("insert into connection_gap (id, tenant_id, connection_id, started_at, ended_at, reason) "
                 "values (:i, :t, :c, :a, :b, 'link lost')", i=uuid.uuid4(), a=a, b=b)
        return self

    def run(self, a: datetime, b: datetime, good: int, live: bool):
        self.sql("insert into production_run (id, tenant_id, line_id, machine_id, natural_key, started_at, ended_at, "
                 "good_count, ideal_cycle_seconds, connection_id) values (:i, :t, :l, :m, :k, :a, :b, :g, 10, :cc)",
                 i=uuid.uuid4(), k=str(uuid.uuid4()), a=a, b=b, g=good, cc=self.conn_id if live else None)
        return self

    def stop(self, a: datetime, b: datetime, live: bool, open_: bool = False):
        self.sql("insert into downtime_event (id, tenant_id, line_id, machine_id, natural_key, started_at, ended_at, "
                 "source, connection_id, is_open, live_state) values (:i, :t, :l, :m, :k, :a, :b, :src, :cc, :o, :ls)",
                 i=uuid.uuid4(), k=str(uuid.uuid4()), a=a, b=b, src="connection" if live else "file",
                 cc=self.conn_id if live else None, o=open_, ls="stopped" if open_ else None)
        return self

    def counted(self, a: datetime = at(0), b: datetime = at(24)) -> tuple[int, float, int]:
        """(good parts, stop minutes, stops) as every reader gets them."""
        with self.session() as s:
            runs = kpis.runs_for_line(s, self.id, a, b)
            stops = kpis.events_for_line(s, self.id, a, b)
        return (sum(r.good for r in runs),
                sum((e.ended_at - e.started_at).total_seconds() for e in stops) / 60, len(stops))


@pytest.fixture
def line(engine, tenants):
    return lambda **kw: Line(engine, tenants[0], **kw)


def day_export(x: Line, day: datetime = DAY) -> Line:
    """Two shifts of 800 parts and one 30-minute stop in each."""
    for h in (6, 14):
        x.run(at(h, day), at(h + 8, day), 800, live=False).stop(at(h + 1, day), at(h + 1.5, day), live=False)
    return x


def day_live(x: Line, a: float, b: float, day: datetime = DAY) -> Line:
    """What the connection wrote while reading: 90 parts an hour and the same stops as it saw them."""
    x.read(at(a, day), at(b, day))
    h = a
    while h < b:
        x.run(at(h, day), at(min(h + 1, b), day), round(90 * (min(h + 1, b) - h)), live=True)
        h += 1
    for s in (7, 15):
        if a <= s < b:
            x.stop(at(s, day), at(s + 0.5, day), live=True)
    return x


def test_one_source_alone_is_returned_as_stored(line):
    export = day_export(line())
    assert export.counted() == (1600, 60, 2)
    live = day_live(line().connect(), 6, 22)
    assert live.counted() == (1440, 60, 2)


def test_a_whole_day_in_both_counts_once_and_live(line):
    x = day_live(day_export(line().connect()), 6, 22)
    assert x.counted() == (1440, 60, 2)


def test_an_export_that_arrives_later_changes_nothing_where_live_was_read(line):
    x = day_live(line().connect(), 6, 22)
    before = x.counted()
    assert day_export(x).counted() == before


def test_half_a_shift_read_live_takes_the_rest_from_the_export(line):
    x = day_live(day_export(line().connect()), 10, 22)
    # 06:00-10:00 is half of the first export row (400) and holds its stop; live from 10:00 (12 x 90, the 15:00 stop)
    assert x.counted() == (400 + 1080, 60, 2)


def test_a_gap_in_the_live_data_is_filled_by_the_export(line):
    x = day_live(day_export(line().connect()), 6, 22).gap(at(7), at(9))
    x.sql("delete from production_run where connection_id = :c and started_at >= :a and started_at < :b",
          a=at(7), b=at(9))
    x.sql("delete from downtime_event where connection_id = :c and started_at = :a", a=at(7))
    good, minutes, stops = x.counted()
    assert good == 1440 - 180 + 200                       # two hours of an 8-hour export row of 800
    assert (minutes, stops) == (60, 2)


def test_without_reading_stretches_the_rows_say_what_was_read(line):
    x = day_export(line().connect()).run(at(10), at(11), 90, live=True)
    assert x.counted()[0] == 1600 - 100 + 90


def test_history_fetched_from_before_the_connection_does_not_move_a_before_number(line):
    x = day_export(line(set_up=at(48)).connect())
    before = x.counted()
    assert day_live(x, 6, 22).counted() == before


def test_an_open_stop_is_not_open_where_the_export_took_over(line):
    x = day_export(line().connect()).read(at(6), at(6.5)).stop(at(6.25), at(6.5), live=True, open_=True)
    with x.session() as s:
        stops = kpis.events_for_line(s, x.id, at(0), at(24))
        got = s.conn.execute(text("select count(*) from downtime_counted where line_id = :l and is_open"),
                             {"l": x.id}).scalar()
    assert got == 0 and len(stops) == 3


def test_clock_change_night(line):
    # Berlin leaves summer time on 25 October 2026 at 01:00 UTC: the local night shift is nine hours long
    night = datetime(2026, 10, 24, 20, tzinfo=timezone.utc)
    x = line().connect()
    x.run(night, night + timedelta(hours=9), 900, live=False)
    x.read(night + timedelta(hours=4), night + timedelta(hours=9))
    for h in range(4, 9):
        x.run(night + timedelta(hours=h), night + timedelta(hours=h + 1), 95, live=True)
    assert x.counted(night, night + timedelta(hours=9))[0] == 400 + 475


def test_a_person_chooses_the_export_and_can_undo_it(line):
    x = day_live(day_export(line().connect()), 6, 22)
    with x.session() as s:
        cid = one_source.choose_export(s, x.id, at(6), at(14), reason="Counter was being replaced", name="Sample Lead")
    assert x.counted() == (800 + 720, 60, 2)
    with x.session() as s:
        got = one_source.pieces(s, x.id, at(0), at(24))
        one_source.undo(s, x.id, cid, name="Sample Lead")
    assert [p[0] for p in got][0] == "export" and got[-1][0] == "live"
    assert x.counted() == (1440, 60, 2)
    with x.session() as s:
        kept = one_source.choices(s, x.id)
    assert kept[0].reason == "Counter was being replaced" and kept[0].undone_by == "Sample Lead"


def test_a_choice_needs_an_export_in_the_stretch_and_a_name(line):
    x = day_live(line().connect(), 6, 22)
    with x.session() as s:
        for kw in ({"reason": "why", "name": "Sample Lead"}, {"reason": "why", "name": " "}):
            with pytest.raises(StoreInvalidInput):
                one_source.choose_export(s, x.id, at(6), at(14), **kw)


def test_another_company_sees_and_changes_nothing(line, b):
    x = day_live(day_export(line().connect()), 10, 22)
    with b() as s:
        assert s.conn.execute(text("select count(*) from production_counted where line_id = :l"),
                              {"l": x.id}).scalar() == 0
        assert s.conn.execute(text("select count(*) from export_time_by_line() where line_id = :l"),
                              {"l": x.id}).scalar() == 0
        for call in (lambda: one_source.pieces(s, x.id, at(0), at(24)), lambda: one_source.choices(s, x.id),
                     lambda: one_source.choose_export(s, x.id, at(6), at(14), reason="r", name="n")):
            with pytest.raises(StoreNotFound):
                call()


def test_counts_cut_in_pieces_add_up_to_the_row(line):
    x = line().connect().run(at(6), at(9), 100, live=False)
    x.read(at(7), at(8)).run(at(7), at(8), 0, live=True)   # the export counts 06-07 and 08-09, live 07-08
    assert x.counted()[0] == 66                            # 33 + 33; the live hour made nothing


def test_time_the_export_fills_is_not_reported_as_missing(line):
    from store import not_read

    x = day_live(line().connect(), 6, 22).gap(at(7), at(9))
    with x.session() as s:
        assert not_read.line_not_read(s, x.id, at(6), at(22))["gaps"]
    day_export(x)
    with x.session() as s:
        assert not_read.line_not_read(s, x.id, at(6), at(22)) is None


# ---- what an export covers is kept, not worked out on every read ----------------------------------------

_FRESH = """
with p as (select tstzrange(started_at, ended_at) as r, tstzrange(started_at, ended_at + interval '24 hours', '[]') as d
           from production_run where line_id = :l and connection_id is null),
     e as (select tstzrange(started_at, ended_at + interval '24 hours', '[]') as d
           from downtime_event where line_id = :l and source = 'file')
select coalesce((select range_agg(r) from p), '{}')::text, coalesce((select range_agg(d) from p), '{}')::text,
       coalesce((select range_agg(d) from e), '{}')::text"""


def cover(x: Line) -> tuple:
    with service_session(x.engine) as s:
        kept = s.conn.execute(text("select runs::text, runs_pad::text, stops_pad::text from line_export_cover "
                                   "where line_id = :l"), {"l": x.id}).one_or_none()
        fresh = s.conn.execute(text(_FRESH), {"l": x.id}).one()
    assert tuple(kept or ("{}",) * 3) == tuple(fresh)
    return tuple(fresh)


def test_the_kept_cover_is_what_the_rows_say_after_every_kind_of_change(line):
    rnd = random.Random(373)
    x = line().connect()
    for _ in range(80):
        a = at(rnd.randrange(0, 600))
        b = a + timedelta(hours=rnd.choice([0, 1, 8, 30]))
        kind = rnd.randrange(6)
        if kind == 0:
            x.run(a, b + timedelta(hours=1), 5, live=rnd.random() < 0.3)
        elif kind == 1:
            x.stop(a, b, live=rnd.random() < 0.3)
        else:
            table = rnd.choice(["production_run", "downtime_event"])
            one = f"(select id from {table} where line_id = :l order by natural_key limit 1)"
            x.sql(f"delete from {table} where id = {one}" if kind == 2 else
                  f"update {table} set ended_at = ended_at + interval '3 hours' where id = {one}" if kind == 3 else
                  f"update {table} set started_at = started_at - interval '5 hours' where id = {one}")
        cover(x)
    assert cover(x)[0] != "{}"


def test_a_row_moved_to_another_line_moves_its_cover_and_a_deleted_line_leaves_none(line):
    x, y = day_export(line()), line()
    x.sql("update production_run set line_id = :y, machine_id = :ym where line_id = :l", y=y.id, ym=y.machine)
    assert cover(x)[0] == "{}" and cover(y)[0] != "{}"
    y.sql("delete from line where id = :l")
    with service_session(y.engine) as s:
        assert s.conn.execute(text("select count(*) from line_export_cover where line_id = :l"), {"l": y.id}).scalar() == 0


def test_nobody_writes_the_cover_and_another_company_does_not_see_it(line, engine, tenants, b):
    x = day_export(line())
    with x.session() as s:
        assert s.conn.execute(text("select count(*) from line_export_cover where line_id = :l"), {"l": x.id}).scalar() == 1
        assert s.conn.execute(text("update line_export_cover set runs = '{}' where line_id = :l"), {"l": x.id}).rowcount == 0
    with b() as s:
        assert s.conn.execute(text("select count(*) from line_export_cover")).scalar() == 0


def test_a_connection_that_never_read_leaves_the_export_alone(line):
    assert day_export(line().connect()).counted()[:2] == (1600, 60)


def test_a_stop_of_weeks_is_cut_where_the_source_changes(line):
    x = line(set_up=at(-24 * 60)).connect()
    x.stop(at(-24 * 40), at(24), live=False).read(at(0), at(12)).run(at(0), at(12), 900, live=True)
    with x.session() as s:
        got = [(e.started_at, e.ended_at) for e in kpis.events_for_line(s, x.id, at(-24 * 50), at(48))]
    assert got == [(at(-24 * 40), at(0)), (at(12), at(24))]
