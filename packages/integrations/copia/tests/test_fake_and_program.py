"""The fake server drives the real client; program extraction is bounded; name matching proposes only."""
from __future__ import annotations

import uuid

import pytest
from conftest import make_zip

from integrations.copia import (
    CopiaInvalidResponse, CopiaLimitError, FakeCopiaServer, MachineName, extract_program, propose, score,
)
from integrations.copia import program as program_mod


def test_fake_backup_becomes_a_revision_with_program_message_and_author(l5x_v1, l5x_v2):
    server = FakeCopiaServer(org="acme")
    dev = server.add_device("Line 1", "Filler 3 PLC")
    c = server.client()
    obj = next(o for o in c.list_objects() if o.kind == "device")
    assert c.new_revisions(obj, last_seen=None) == []                  # no backup yet
    server.backup(dev, l5x_v1, message="Baseline", author="Dana Ortiz")
    [r1] = c.new_revisions(obj, last_seen=None)
    server.backup(dev, l5x_v2, message="Raise jam timer", author="Sam Lee")
    [r2] = c.new_revisions(obj, last_seen=r1.revision)
    assert (r2.message, r2.author, r2.program.data) == ("Raise jam timer", "Sam Lee", l5x_v2)
    assert r2.url.endswith(f"/commit/{r2.revision}")
    assert c.new_revisions(obj, last_seen=r2.revision) == []
    assert {r.method for r in server.sent} == {"GET"}


def test_fake_refuses_a_wrong_token():
    from integrations.copia import CopiaAuthError, CopiaClient

    server = FakeCopiaServer()
    with pytest.raises(CopiaAuthError):
        CopiaClient("wrong", org=server.org, base_url="https://copia.fake.example", transport=server).list_repos()


def test_extract_program_picks_first_l5x_and_lists_names(l5x_v1):
    prog, names = extract_program(make_zip({"b/Second.L5X": b"<x/>", "a/First.l5x": l5x_v1, "readme.txt": b"r"}))
    assert prog.filename == "First.l5x" and prog.data == l5x_v1
    assert names == ["a/First.l5x", "b/Second.L5X", "readme.txt"]
    assert extract_program(make_zip({"x.ACD": b"raw"})) == (None, ["x.ACD"])


def test_extract_program_rejects_bad_and_oversized_archives(monkeypatch):
    with pytest.raises(CopiaInvalidResponse):
        extract_program(b"not a zip")
    monkeypatch.setattr(program_mod, "MAX_PROGRAM_BYTES", 100)
    with pytest.raises(CopiaLimitError):
        extract_program(make_zip({"big.L5X": b"a" * 1000}))
    monkeypatch.setattr(program_mod, "MAX_ENTRIES", 2)
    with pytest.raises(CopiaLimitError):
        extract_program(make_zip({"1": b"", "2": b"", "3": b""}))


def test_zip_bomb_ratio_guard():
    blob = make_zip({"bomb.L5X": b"\0" * (5 * 1024 * 1024)})          # compresses > 200:1
    with pytest.raises(CopiaLimitError):
        extract_program(blob)


def test_name_scores():
    assert score("Filler-3 PLC", "filler 3 plc") == (1.0, "same name")
    assert score("Filler 3", "Filler 3 PLC")[0] == 0.8
    assert score("Line 1 Capper 2", "Capper 2 controller")[0] >= 0.6
    assert score("Mixer", "Oven")[0] == 0.0


def test_propose_only_unique_best_matches():
    from integrations.copia import CopiaObject

    m = [MachineName(uuid.uuid4(), "Filler 3"), MachineName(uuid.uuid4(), "Capper 2"),
         MachineName(uuid.uuid4(), "Capper 2"), MachineName(uuid.uuid4(), "Labeler")]
    objs = [CopiaObject("device", "device:s/1", "Filler 3 PLC"), CopiaObject("repo", "repo:capper-2", "capper-2"),
            CopiaObject("repo", "repo:misc", "Misc tools")]
    got = propose(objs, m)
    assert [(p.object_ref, p.machine_name) for p in got] == [("device:s/1", "Filler 3")]   # capper is ambiguous
    assert got[0].score == 0.8
