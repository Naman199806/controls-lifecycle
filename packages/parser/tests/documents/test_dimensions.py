"""Brief 352: a machine's size and service clearance, read from the words of its data sheet. Invented sheets only."""
from __future__ import annotations

import pytest

from parser.documents import PdfPage, read_size


def pages(*texts: str) -> list[PdfPage]:
    return [PdfPage(n + 1, tuple(t.splitlines())) for n, t in enumerate(texts)]


@pytest.mark.parametrize("line, expected", [
    ("Dimensions (L x W x H): 2400 x 1200 x 1800 mm", (2400, 1200, 1800)),
    ("Overall dimensions W x D x H  2.4 m x 1.1 m x 2.0 m", (2400, 1100, 2000)),
    ("Machine dimensions (LxWxH) 240 x 120 x 180 cm", (2400, 1200, 1800)),
    ("Dimensions L × W × H: 1,800 × 900 × 2,100 mm", (1800, 900, 2100)),
    ("Footprint: 3.2 m x 1.5 m", (3200, 1500, None)),
    ("Overall dimensions (L x W x H): 96 x 48 x 72 in", (2438, 1219, 1829)),
    ("Dimensions (H x W x L): 2000 x 800 x 3000 mm", (3000, 800, 2000)),
])
def test_dimensions_in_a_stated_order(line, expected):
    got = read_size(pages("SAMPLE data sheet", line))
    assert (got.width_mm, got.depth_mm, got.height_mm) == expected
    assert got.page == 2 and got.quote == line


@pytest.mark.parametrize("line", [
    "Dimensions: 2400 x 1200 x 1800 mm",                       # which number is which is not said
    "Shipping crate dimensions (L x W x H): 2600 x 1400 x 2000 mm",
    "Dimensions (L x W x H): 2400 x 1200 x 1800",              # no unit
    "Dimensions (L x W x H): 2 x 1 x 1 mm",                    # not a machine
    "Carton size handled (L x W x H): 400 x 300 x 200 mm",
    "Product dimensions (L x W x H): 400 x 300 x 200 mm",
    "Nothing about size here",
])
def test_nothing_is_guessed(line):
    assert read_size(pages(line)) is None


@pytest.mark.parametrize("line, mm", [
    ("Service clearance: 800 mm", 800),
    ("Allow a maintenance clearance of 0.8 m on all sides.", 800),
    ("Keep 36 in clear around the machine for service.", 914),
])
def test_clearance(line, mm):
    got = read_size(pages(line))
    assert got.clear_mm == mm and got.width_mm is None and got.quote == line


def test_clearance_that_is_not_for_service_is_left_out():
    assert read_size(pages("Electrical clearance inside the cabinet: 20 mm")) is None


def test_the_first_stated_size_wins_and_takes_the_clearance_with_it():
    got = read_size(pages("Dimensions (L x W x H): 2000 x 1000 x 1500 mm",
                          "Dimensions (L x W x H): 9000 x 9000 x 9000 mm\nService clearance 600 mm"))
    assert (got.width_mm, got.page, got.clear_mm) == (2000, 1, 600)
