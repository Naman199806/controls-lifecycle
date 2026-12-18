"""Coverage for api.routes.ingest_registry: each handler happy path and its error paths (synthetic parser fixtures)."""
from __future__ import annotations

from pathlib import Path

import pytest

from api.routes import ingest_registry as reg

FIX = Path(__file__).resolve().parents[3] / "packages" / "parser" / "tests" / "fixtures"


def test_registry_extensions():
    assert set(reg.REGISTRY) == {".l5x", ".aml", ".csv"}


def test_l5x_ok():
    res = reg.REGISTRY[".l5x"]((FIX / "sample_controller.L5X").read_bytes())
    assert res.source_type == "l5x"
    assert res.devices


def test_aml_ok_and_controller_found_or_unknown():
    res = reg.REGISTRY[".aml"]((FIX / "s7_1500_line4.aml").read_bytes())
    assert res.source_type == "aml"
    assert res.controller.name


def test_gxworks_ok():
    res = reg.REGISTRY[".csv"]((FIX / "robust_gx_works3_quoted.csv").read_bytes())
    assert res.source_type == "gxworks_csv"


def test_controller_unknown_when_no_cpu():
    assert reg._controller([]).name == "Unknown controller"


def test_wrong_content_not_xml():
    with pytest.raises(reg.WrongContent):
        reg._l5x(b"hello")
    with pytest.raises(reg.WrongContent):
        reg._aml(b"\xef\xbb\xbf  not xml")


def test_parser_errors_become_parsererror():
    with pytest.raises(reg.ParserError):
        reg._l5x(b"<NotRSLogix/>")
    with pytest.raises(reg.ParserError):
        reg._l5x(b"<RSLogix5000Content><broken")
    with pytest.raises(reg.ParserError):
        reg._aml(b"<NotAml/>")
    with pytest.raises(reg.ParserError):
        reg._aml(b"<a><broken")
    with pytest.raises(reg.ParserError):
        reg._gxworks(b"\x00\x01 totally not a gx csv")


def test_l5x_rejects_entities():
    evil = b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "b">]><RSLogix5000Content>&a;</RSLogix5000Content>'
    with pytest.raises(reg.ParserError):
        reg._l5x(evil)
