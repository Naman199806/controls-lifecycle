"""Brief 377: identity cleaned to plain text, compared by fixed rules, simulators only by name. Synthetic data only."""
from __future__ import annotations

import pytest

from rules import known_simulators as ks
from rules import source_identity as si

PLC = {"manufacturer": "Sample Maker", "product": "Sample CPU", "version": "1.0", "serial": "S-1", "certificate": "aa"}


def test_rubbish_becomes_short_plain_text():
    got = si.tidy({"manufacturer": b"Sample\x00Maker", "product": "p" * 9000, "version": "a\n\x07 b\u202e",
                   "serial": {"no": 1}, "namespaces": ["n", "n", "", 5] + ["x"] * 500, "junk": "dropped",
                   "nodes": "not a list"})
    assert got == {"manufacturer": "SampleMaker", "product": "p" * si.MAX_TEXT, "version": "a b",
                   "namespaces": ["n", "5", "x"]}
    assert si.tidy(None) == {} and si.clean("<b>x</b>") == "<b>x</b>" and si.clean(True) is None


@pytest.mark.parametrize("after,kind,fields", [
    ({"serial": "S-2"}, si.ANOTHER_DEVICE, ("serial",)),
    ({"version": "1.1"}, si.SOFTWARE_UPDATED, ("version",)),
    ({"certificate": "bb"}, si.CERTIFICATE, ("certificate",)),
    ({"product": "Other"}, si.CHANGED, ("product",)),
])
def test_an_update_is_told_apart_from_another_device(after, kind, fields):
    assert si.compare(PLC, {**PLC, **after}) == si.Change(kind, fields)


def test_without_a_serial_number_or_certificate_it_does_not_say_which():
    bare = {"product": "Sample CPU", "version": "1.0"}
    assert si.compare(bare, {**bare, "version": "2.0"}).kind == si.CHANGED
    cert = {**bare, "certificate": "aa"}
    assert si.compare(cert, {**cert, "version": "2.0"}).kind == si.SOFTWARE_UPDATED
    assert si.compare(cert, {"product": "Other", "certificate": "bb"}).kind == si.ANOTHER_DEVICE
    assert si.compare(cert, {**cert, "certificate": "bb"}).kind == si.CHANGED


def test_what_is_missing_is_not_a_change_and_nodes_add_up():
    assert si.compare(PLC, {}) is None and si.compare({}, PLC) is None
    assert si.compare(PLC, {**PLC, "namespaces": ["new"]}) is None
    a, b = {"nodes": ["g/a"]}, {"nodes": ["g/b", "g/a"]}
    assert si.compare(a, b) is None and si.merged(a, b) == {"nodes": ["g/a", "g/b"]}
    assert si.compare(a, {"nodes": ["g/c"]}) == si.Change(si.CHANGED, ("nodes",))
    assert si.merged(PLC, {"product": "Sample CPU"}) == PLC


def test_only_a_listed_name_reads_as_a_simulator():
    assert ks.match({"product": "IoT Edge OPC UA PLC"}).name == "Microsoft OPC PLC simulator"
    assert ks.match({"namespaces": ["urn:plantsim:line1"]}).name.startswith("Racklore")
    assert ks.match({"nodes": ["SynthPlant/Line1Edge"]}) is not None
    assert ks.match({"product": "Sample CPU", "manufacturer": "Simulator Sample Co"}) is None
    assert ks.match({}) is None and ks.match(None) is None
    assert all(s.source and s.marks and all(w == w.lower() for _f, w in s.marks) for s in ks.KNOWN)
