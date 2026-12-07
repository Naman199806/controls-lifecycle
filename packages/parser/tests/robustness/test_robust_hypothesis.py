"""Property tests (hypothesis): only the format's ParseError escapes, and every Device's
catalog number is the output of normalize_catalog_number. Skipped if hypothesis is absent."""
from __future__ import annotations

import csv
import io

import pytest

hypothesis = pytest.importorskip("hypothesis")
from hypothesis import HealthCheck, given, settings  # noqa: E402
from hypothesis import strategies as st  # noqa: E402

from parser import parse_aml, parse_gxworks_csv, parse_l5x  # noqa: E402
from robust_builders import (  # noqa: E402
    FIXTURES, aml_document, aml_element, assert_normalized, l5x_document, l5x_module,
)
from test_robust_fuzz import FORMATS, check  # noqa: E402

SETTINGS = settings(max_examples=150, deadline=None, suppress_health_check=[HealthCheck.too_slow])
FORMAT_NAMES = st.sampled_from(sorted(FORMATS))

# Text an XML 1.0 attribute or element can hold (no control characters, no surrogates)
XML_TEXT = st.text(
    alphabet=st.characters(blacklist_categories=("Cs", "Cc"), blacklist_characters="￾￿"),
    max_size=30,
)
CATALOGS = st.one_of(
    XML_TEXT,
    # [ \t] rather than \s: Python's \s also matches \x1c-\x1f, which XML 1.0 forbids
    st.from_regex(r"[ \t]*[0-9A-Za-z]{1,6}([- ][0-9A-Za-z]{1,6}){0,3}"
                  r"([ \t]*/[ \t]*[A-Za-z]{1,2}|[ \t]+(Series|SER\.?)[ \t]*[A-Za-z])?[ \t]*",
                  fullmatch=True),
)


@SETTINGS
@given(fmt=FORMAT_NAMES, data=st.binary(max_size=2048))
def test_random_bytes_only_raise_format_error(fmt, data):
    check(fmt, data)


@SETTINGS
@given(fmt=FORMAT_NAMES, fixture_index=st.integers(min_value=0), cut=st.floats(0, 1),
       junk=st.binary(max_size=64))
def test_truncated_fixtures_only_raise_format_error(fmt, fixture_index, cut, junk):
    paths = FORMATS[fmt][2]
    data = paths[fixture_index % len(paths)].read_bytes()
    check(fmt, data[: int(len(data) * cut)] + junk)


@SETTINGS
@given(fmt=st.sampled_from(["l5x", "aml"]), depth=st.integers(0, 3_000),
       tag=st.sampled_from(["Module", "InternalElement", "Modules", "x"]))
def test_deeply_nested_xml_only_raises_format_error(fmt, depth, tag):
    head, tail = {"l5x": ("<RSLogix5000Content><Controller><Modules>",
                          "</Modules></Controller></RSLogix5000Content>"),
                  "aml": ("<CAEXFile><InstanceHierarchy>", "</InstanceHierarchy></CAEXFile>")}[fmt]
    check(fmt, (head + f"<{tag}>" * depth + f"</{tag}>" * depth + tail).encode())


@SETTINGS
@given(text=st.text(max_size=300))
def test_gx_text_with_newline_only_raises_format_error(text):
    check("gx", "Slot,Model Name\n" + text)   # a newline keeps the source from being read as a path


@SETTINGS
@given(catalogs=st.lists(CATALOGS, min_size=1, max_size=8),
       slots=st.lists(st.one_of(st.none(), XML_TEXT), min_size=8, max_size=8))
def test_l5x_devices_have_normalized_catalog_numbers(catalogs, slots):
    modules = [l5x_module(f"M{i}", c, "Local", slot=slots[i]) for i, c in enumerate(catalogs)]
    assert_normalized(parse_l5x(l5x_document(modules)).devices)


@SETTINGS
@given(catalogs=st.lists(CATALOGS, min_size=1, max_size=8), namespace=st.booleans())
def test_aml_devices_have_normalized_catalog_numbers(catalogs, namespace):
    body = aml_element("Rack", role="Rack", children="".join(
        aml_element(f"M{i}", order=c, pos=str(i)) for i, c in enumerate(catalogs)))
    assert_normalized(parse_aml(aml_document(body, namespace=namespace)).devices)


@SETTINGS
@given(catalogs=st.lists(CATALOGS.filter(lambda c: "\x00" not in c), min_size=1, max_size=8),
       encoding=st.sampled_from(["utf-8", "utf-8-sig", "cp932"]))
def test_gx_devices_have_normalized_catalog_numbers(catalogs, encoding):
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["Slot", "Module Type", "Model Name", "Points", "Start XY"])
    for i, c in enumerate(catalogs):
        writer.writerow([str(i), "Input", c, "16", f"{i:04X}"])
    try:
        data = buf.getvalue().encode(encoding)
    except UnicodeEncodeError:
        return
    check("gx", data)


def test_fixture_directory_is_synthetic_only():
    assert not list(FIXTURES.glob("*.ACD"))
