"""GX Works CSV variants: blank columns, quoted fields, Shift-JIS with half-width katakana."""
from __future__ import annotations

import pytest

from parser import GXParseError, normalize_catalog_number, parse_gxworks_csv
from robust_builders import FIXTURES


def _summary(result):
    return [(d.catalog_number, d.slot, d.address, d.is_controller) for d in result.devices]


def test_works2_export_with_extra_blank_columns():
    result = parse_gxworks_csv(FIXTURES / "robust_gx_works2_blank_columns.csv")
    assert _summary(result) == [
        ("Q06UDEHCPU", None, None, True),
        ("QX42", 0, "X0000", False),
        ("QY42P", 1, "Y0040", False),
        ("QJ71E71-100", 2, "0080", False),
    ]
    assert result.warnings == []


def test_works3_quoted_fields_with_commas_quotes_and_newlines():
    result = parse_gxworks_csv(FIXTURES / "robust_gx_works3_quoted.csv")
    assert _summary(result) == [
        ("R08CPU", None, None, True),
        ("RX42C4", 0, "X0000", False),
        ("RY42NT2P", 1, "Y0040", False),
        ("RJ71EN71", 2, "0080", False),
    ]


def test_shift_jis_with_half_width_katakana_headers():
    result = parse_gxworks_csv(FIXTURES / "robust_gx_sjis_halfwidth_kana.csv")
    assert result.encoding_detected == "shift_jis"
    assert _summary(result) == [
        ("Q03UDVCPU", None, None, True),
        ("QX40", 0, "X0000", False),
        ("QY40P", 1, "Y0010", False),
        ("QJ71C24N", 2, "0020", False),
    ]


def test_full_width_header_and_slot_digits():
    text = "スロット,種別,形名,点数,先頭ＸＹ\n０,入力,RX40C7,16,0000\n"
    result = parse_gxworks_csv(text.encode("cp932"))
    assert _summary(result) == [("RX40C7", 0, "X0000", False)]


def test_tab_delimited_export_with_quoted_commas():
    text = 'Slot\tModel Name\tStart XY\tComment\n0\tRX40C7\tX0000\t"a, b, c"\n'
    assert _summary(parse_gxworks_csv(text)) == [("RX40C7", 0, "X0000", False)]


@pytest.mark.parametrize("source", [
    "missing.csv",
    "bad\x00path.csv",
    b"",
    b"Slot,Model Name\n0,\"" + b"A" * 200_000,   # one field larger than csv's field limit
    b"\x81\x8d\x8f\x90\x9d" * 10,                   # bytes no supported encoding can decode
    b"just,some,numbers\n1,2,3\n",
])
def test_unreadable_sources_raise_gx_parse_error(source):
    with pytest.raises(GXParseError):
        parse_gxworks_csv(source)


def test_every_catalog_number_is_normalized_in_fixtures():
    for name in ("robust_gx_works2_blank_columns.csv", "robust_gx_works3_quoted.csv",
                 "robust_gx_sjis_halfwidth_kana.csv"):
        for d in parse_gxworks_csv(FIXTURES / name).devices:
            assert (d.catalog_number, d.series) == normalize_catalog_number(d.raw_catalog_number)
