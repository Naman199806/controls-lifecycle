"""Deterministic fuzzing: malformed input never raises anything but the format's ParseError.

Always runs (stdlib `random`, fixed seed). The hypothesis-driven version is in
test_robust_hypothesis.py and runs when hypothesis is installed.
"""
from __future__ import annotations

import random

import pytest

from parser import (
    AMLParseError, GXParseError, L5XParseError, parse_aml, parse_gxworks_csv, parse_l5x,
)
from robust_builders import FIXTURES, assert_normalized, l5x_document, l5x_module

FORMATS = {
    "l5x": (parse_l5x, L5XParseError, sorted(FIXTURES.glob("*.L5X"))),
    "aml": (parse_aml, AMLParseError, sorted(FIXTURES.glob("*.aml"))),
    "gx": (parse_gxworks_csv, GXParseError, sorted(FIXTURES.glob("gx_*.csv")) + sorted(FIXTURES.glob("robust_gx_*.csv"))),
}


def check(fmt: str, data) -> None:
    parse, error, _ = FORMATS[fmt]
    try:
        result = parse(data)
    except error:
        return
    assert_normalized(result.devices)


def _mutations(data: bytes, rng: random.Random, count: int):
    for _ in range(count):
        cut = rng.randrange(len(data) + 1)
        yield data[:cut]                                          # truncated file
        flipped = bytearray(data)
        for _ in range(rng.randint(1, 8)):
            flipped[rng.randrange(len(flipped))] = rng.randrange(256)
        yield bytes(flipped)                                      # corrupted bytes
        start = rng.randrange(len(data))
        yield data[:start] + data[start + rng.randint(1, 64):]    # deleted span


@pytest.mark.parametrize("fmt", sorted(FORMATS))
def test_fixtures_exist_for_every_format(fmt):
    assert FORMATS[fmt][2]


@pytest.mark.parametrize("fmt", sorted(FORMATS))
def test_truncated_and_corrupted_fixtures(fmt):
    rng = random.Random(43)
    for path in FORMATS[fmt][2]:
        data = path.read_bytes()
        for mutated in _mutations(data, rng, 60):
            check(fmt, mutated)


@pytest.mark.parametrize("fmt", sorted(FORMATS))
def test_random_bytes(fmt):
    rng = random.Random(4343)
    for size in [0, 1, 2, 3, 7, 64, 512, 4096] * 8:
        check(fmt, bytes(rng.randrange(256) for _ in range(size)))


@pytest.mark.parametrize("fmt", sorted(FORMATS))
@pytest.mark.parametrize("payload", [
    b"\x00" * 100,
    b"\xff\xfe" + "<a/>".encode("utf-16-le"),
    b'<?xml version="1.0"?>',
    b"<" * 1000,
    b'<!DOCTYPE lol [<!ENTITY lol "lol"><!ENTITY lol2 "&lol;&lol;">]><r>&lol2;</r>',
    b'<!DOCTYPE r SYSTEM "http://example.invalid/x.dtd"><r/>',
    b"<RSLogix5000Content/>",
    b"<CAEXFile/>",
    b"<CAEXFile><InstanceHierarchy><InternalElement/></InstanceHierarchy></CAEXFile>",
    b"<RSLogix5000Content><Controller><Modules><Module/></Modules></Controller></RSLogix5000Content>",
    b"Slot,Model Name\n",
    b'Slot,Model Name\n"unterminated',
    "スロット,形名\n0,R04CPU\n".encode("utf-16"),
])
def test_hostile_payloads(fmt, payload):
    check(fmt, payload)


@pytest.mark.parametrize("fmt,depth", [("l5x", 10_000), ("aml", 10_000), ("aml", 250), ("gx", 10_000)])
def test_deeply_nested_xml(fmt, depth):
    tag = {"l5x": "Module", "aml": "InternalElement", "gx": "x"}[fmt]
    root_open = {"l5x": "<RSLogix5000Content><Controller><Modules>",
                 "aml": "<CAEXFile><InstanceHierarchy>", "gx": ""}[fmt]
    root_close = {"l5x": "</Modules></Controller></RSLogix5000Content>",
                  "aml": "</InstanceHierarchy></CAEXFile>", "gx": ""}[fmt]
    doc = root_open + f"<{tag}>" * depth + f"</{tag}>" * depth + root_close
    check(fmt, doc.encode())


def test_module_attributes_with_hostile_values():
    weird = ["", " ", "\t", "²", "١٢", "-1", "99999999999999999999", "1e3", "V1.0", "0x10", "Ⅻ", "𝟙"]
    modules = [l5x_module(f"M{i}", "1756-IB16", "Local", slot=w, major=w, minor=w2)
               for i, (w, w2) in enumerate((a, b) for a in weird for b in weird)]
    result = parse_l5x(l5x_document(modules))
    assert len(result.devices) == len(weird) ** 2 + 1
    assert_normalized(result.devices)
