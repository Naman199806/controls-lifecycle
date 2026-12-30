"""Brief 358 on a real Postgres with RLS: waiting machine names, and the not-read line a signed handover keeps."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import text

from parser.mes import import_mes
from store import connections as cn
from store import handover as h
from store import known_names as kn
from store import kpis, lines, machines, plants
from store.not_read import line_not_read

T0 = datetime(2026, 12, 1, 6, 0, tzinfo=timezone.utc)


def at(minutes):
    return T0 + timedelta(minutes=minutes)


def seed(s):
    tag = uuid.uuid4().hex[:6]
    ln = lines.create(s, plants.create(s, f"Short {tag}").id, f"Line {tag}")
    return ln, machines.create(s, ln.id, "Filler"), machines.create(s, ln.id, "Capper")


def stops(line_name):
    return import_mes((f"Start,End,Machine,Line,Reason\n2026-12-01 06:00,2026-12-01 06:10,Filler,{line_name},Jam\n"
                       f"2026-12-01 07:00,2026-12-01 07:05,Filer,{line_name},Jam\n").encode(), kind="downtime")


def test_a_misspelt_machine_waits_until_a_person_answers(a):
    with a() as s:
        ln, filler, _ = seed(s)
        imp = kpis.save_import(s, "stops.csv", stops(ln.name))
        assert (imp.matched_rows, imp.waiting_rows) == (1, 1)
        assert [(u["machine_ref"], u["waiting"]) for u in imp.unmatched] == [("Filer", True)]
        [asked] = kn.check(s, "machine", ["Filer"])
        assert asked.status == "none" and asked.closest[0].name == "Filler"
        kn.remember(s, "machine", "Filer", filler.id, True)
        again = kpis.save_import(s, "stops.csv", stops(ln.name))
        assert (again.matched_rows, again.waiting_rows) == (2, 0)


def test_none_of_our_machines_stops_the_waiting_and_the_question(a, b):
    with a() as s:
        ln, filler, _ = seed(s)
        kn.remember(s, "machine", "Old wrapper", None, False)
        assert kn.check(s, "machine", ["old wrapper"])[0].status == "other"
        assert kn.key("Old wrapper") in kn.aliases(s).not_machines
    with b() as s:                                                      # another company was never told
        assert kn.key("Old wrapper") not in kn.aliases(s).not_machines
    with a() as s:                                                      # a later "it is this one" replaces it
        kn.remember(s, "machine", "Old wrapper", filler.id, True)
        assert kn.key("Old wrapper") not in kn.aliases(s).not_machines


def unread_line(s):
    ln, filler, capper = seed(s)
    c = cn.create(s, ln.id, "opcua", "Line PLC")
    cn.save_map(s, c.id, [cn.MapIn("F", filler.id, "run_state", {}), cn.MapIn("C", capper.id, "run_state", {})])
    cn.set_status(s, c.id, "on")
    return ln, c


def test_a_signed_handover_keeps_what_was_not_read(a, b):
    with a() as s:
        ln, c = unread_line(s)
        assert line_not_read(s, ln.id, at(0), at(480)) is None
        d = h.build_draft(s, ln.id, shift_name="A", start_at=at(0), end_at=at(480))
        assert d.not_read is None and "not_read" not in d.numbers and "not read" not in h.to_text(d)
        cn.save_gaps(s, c.id, [cn.GapIn(at(60), at(120), "the link dropped")])
        signed = h.sign(s, d.id, "Ana")
        assert signed.not_read["machines"] == ["Capper", "Filler"]
        assert "Part of this shift was not read: 1 h 0 min (Capper, Filler)" in h.to_text(signed)
        cn.set_status(s, c.id, "off")                                  # the source is gone: the signed line stays
        assert h.get(s, d.id).not_read == signed.not_read
        assert h.search(s, ln.id).items[0].not_read == signed.not_read
    with b() as s:
        assert line_not_read(s, ln.id, at(0), at(480)) is None


def test_a_gap_reported_after_signing_is_still_said(a):
    with a() as s:
        ln, c = unread_line(s)
        d = h.build_draft(s, ln.id, shift_name="A", start_at=at(0), end_at=at(480))
        h.sign(s, d.id, "Ana")
        cn.save_gaps(s, c.id, [cn.GapIn(at(400), at(600), "buffer full")])
        got = h.get(s, d.id).not_read
        assert got["gaps"] == [{"start": at(400).isoformat(), "end": at(480).isoformat(), "reason": "buffer full"}]


def test_a_down_source_counts_only_after_its_last_value(a):
    with a() as s:
        ln, c = unread_line(s)
        cn.save_signals(s, c.id, [cn.SignalIn("F", at(100), 1)], received_at=at(100))
        cn.set_health(s, c.id, {"status": "down"})
        got = line_not_read(s, ln.id, at(0), at(200))
        assert got["gaps"][0]["start"] == at(100).isoformat() and got["machines"] == ["Capper", "Filler"]
        assert line_not_read(s, ln.id, at(0), at(90)) is None
        assert s.conn.execute(text("select count(*) from connection_signal_all")).scalar_one() >= 1


def test_the_shift_report_keeps_the_line_once_signed(a):
    from store import shifts

    with a() as s:
        ln, c = unread_line(s)
        r = shifts.save_draft(s, ln.id, shift_name="A", shift_day=T0.date(), start_at=at(0), end_at=at(480), sections={},
                              narrative={}, narrative_status=None, model=None)
        assert r.not_read is None
        cn.save_gaps(s, c.id, [cn.GapIn(at(60), at(120), "the link dropped")])
        shifts.edit_report(s, r.id, safety_events=0)
        signed = shifts.sign(s, r.id, "Ana")
        assert signed.not_read["machines"] == ["Capper", "Filler"]
        cn.set_status(s, c.id, "off")
        got = shifts.get_report(s, r.id)
        assert got.not_read == signed.not_read and got.sections["not_read"] == signed.not_read


def test_a_name_two_lines_share_is_matched_on_the_line_the_row_names(a):
    with a() as s:
        ln, filler, _ = seed(s)
        other, _, _ = seed(s)                                           # another line with its own Filler
        rows = (f"Start,End,Machine,Line,Reason\n2026-12-01 06:00,2026-12-01 06:10,Filler,{ln.name},Jam\n").encode()
        imp = kpis.save_import(s, "stops.csv", import_mes(rows, kind="downtime"))
        assert (imp.matched_rows, imp.waiting_rows) == (1, 0)
        assert s.conn.execute(text("select machine_id from downtime_event where import_id = :i"),
                              {"i": imp.id}).scalar_one() == filler.id
        bare = b"Start,End,Machine,Reason\n2026-12-02 06:00,2026-12-02 06:10,Filler,Jam\n"    # no line: a real tie
        tied = kpis.save_import(s, "bare.csv", import_mes(bare, kind="downtime"))
        assert (tied.matched_rows, tied.waiting_rows) == (0, 1) and other.id != ln.id
