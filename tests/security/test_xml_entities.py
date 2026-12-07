"""Check: every XML parser refuses entity expansion (billion laughs) and external entities."""
from __future__ import annotations

import time

import pytest

from parser import analyze_logic, parse_aml, parse_l5x

LAUGHS = b"""<?xml version="1.0"?>
<!DOCTYPE r [
 <!ENTITY a "aaaaaaaaaa">
 <!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;">
 <!ENTITY c "&b;&b;&b;&b;&b;&b;&b;&b;&b;&b;">
 <!ENTITY d "&c;&c;&c;&c;&c;&c;&c;&c;&c;&c;">
 <!ENTITY e "&d;&d;&d;&d;&d;&d;&d;&d;&d;&d;">
 <!ENTITY f "&e;&e;&e;&e;&e;&e;&e;&e;&e;&e;">
 <!ENTITY g "&f;&f;&f;&f;&f;&f;&f;&f;&f;&f;">
]>
<ROOT><Controller Name="&g;"/></ROOT>"""

XXE = b"""<?xml version="1.0"?>
<!DOCTYPE r [<!ENTITY x SYSTEM "file:///etc/passwd">]>
<RSLogix5000Content><Controller Name="&x;"/></RSLogix5000Content>"""


def _wrap(payload: bytes, root: bytes) -> bytes:
    return payload.replace(b"<ROOT>", b"<" + root + b">").replace(b"</ROOT>", b"</" + root + b">")


PARSERS = [
    ("parse_l5x", parse_l5x, b"RSLogix5000Content"),
    ("analyze_logic", analyze_logic, b"RSLogix5000Content"),
    ("parse_aml", parse_aml, b"CAEXFile"),
]


@pytest.mark.parametrize("name,fn,root", PARSERS, ids=[p[0] for p in PARSERS])
@pytest.mark.parametrize("kind", ["laughs", "xxe"])
def test_parser_refuses_entities(name, fn, root, kind):
    payload = _wrap(LAUGHS, root) if kind == "laughs" else XXE.replace(b"RSLogix5000Content", root)
    start = time.monotonic()
    with pytest.raises(Exception) as info:
        fn(payload)
    assert time.monotonic() - start < 2
    assert "root:" not in str(info.value)  # no file contents leaked into the error


def test_collector_prevalidate_refuses_entities(tmp_path):
    from collector.prevalidate import prevalidate
    f = tmp_path / "bomb.L5X"
    f.write_bytes(_wrap(LAUGHS, b"RSLogix5000Content"))
    assert prevalidate(f, 10_000_000) is not None
