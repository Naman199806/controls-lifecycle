"""E2E (brief 382): a 16-bit counter that starts again loses no parts; the signal says where it starts again, a person
can say otherwise, and the numbers are worked out again. Real Postgres with RLS. SIMULATED plant, synthetic values."""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import text

from counted_once import (MACHINES, Upload, Value, connect, deliver, floor_hour, new_company, new_line, ok, parts,
                          utc, worked_out)
from test_zz_counted_once import api  # noqa: F401 - a fixture
from test_zz_one_downtime_number import engine  # noqa: F401 - a fixture

START = utc(24, 8)
END = START + timedelta(hours=3)


def v(minutes: float, tag: str, value: int) -> Value:
    return Value("Filler", tag, START + timedelta(minutes=minutes), value)


# ideal cycle 2 s: up to 30 parts a minute
VALUES = [v(0, "State", 1), v(0, "Good", 32_700), v(1, "Good", 32_730), v(2, "Good", 32_760), v(3, "Good", -32_750),
          v(4, "Good", -32_730), v(70, "Good", -32_000)]


def test_a_wrap_is_counted_shown_and_can_be_overruled(engine, api):
    client, who, clock = api
    tid, uid = new_company(engine, client, who, clock)
    line_id, ids = new_line(engine, tid, uid)
    p = connect(engine, client, who, clock, tid, uid, line_id, ids, start=START, machines=MACHINES[:1])
    ok(client.post(f"/connections/{p.cid}/collector/browse", json={"ok": True, "items": [
        {"address": "Filler.Good", "data_type": "Int16"}]}))
    deliver([(p, [Upload(tuple(VALUES[:4])), Upload(tuple(VALUES[4:]))])], start=START, end=END)
    true_parts = 30 + 30 + (65_536 - 32_750 - 32_760) + 20 + 730

    def counted() -> int:
        return parts(worked_out(p, floor_hour(END))[1], "Filler")[0]

    assert counted() == true_parts
    url = f"/connections/{p.cid}/counters"
    (got,) = [x for x in ok(client.get(url))["items"] if x["role"] == "good_count"]
    assert (got["data_type"], got["found_limit"], got["seen"], got["set_limit"]) == ("Int16", 32_767, 1, None)

    got = ok(client.put(url, json={"address": "Filler.Good", "reset_by_hand": True}))
    assert (got["reset_by_hand"], got["seen"]) == (True, 0)
    assert counted() == true_parts - (65_536 - 32_750 - 32_760)          # the drop counts nothing now
    log = ok(client.get(f"/connections/{p.cid}/events"))["items"]
    assert [e["detail"]["by"] for e in log if e["kind"] == "counter"] == [uid]

    ok(client.put(url, json={"address": "Filler.Good"}))                  # back to the rule
    assert counted() == true_parts
    assert client.put(url, json={"address": "Filler.State", "limit": 9}).status_code == 422

    # saving the map again keeps the setting and the type
    ok(client.put(url, json={"address": "Filler.Good", "limit": 32_767}))
    items = ok(client.get(f"/connections/{p.cid}/map"))["items"]
    ok(client.put(f"/connections/{p.cid}/map", json={"items": [
        {k: x[k] for k in ("address", "machine_id", "role", "params")} for x in items]}))
    (got,) = [x for x in ok(client.get(url))["items"] if x["role"] == "good_count"]
    assert (got["set_limit"], got["data_type"]) == (32_767, "Int16")

    other = new_company(engine, client, who, clock)                       # another company sees and changes nothing
    from v3_harness import principal

    who.current = principal(tenant=other[0], user=other[1], scopes=frozenset({"plant:read", "plant:write"}))
    assert client.get(url).status_code == 404
    assert client.put(url, json={"address": "Filler.Good", "reset_by_hand": True}).status_code == 404
    with engine.connect() as db:
        assert db.execute(text("select counter_reset_by_hand from signal_map where connection_id = :c and "
                               "address = 'Filler.Good'"), {"c": p.cid}).scalar_one() is False
