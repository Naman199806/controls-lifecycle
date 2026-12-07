import pytest

from rules import CandidatePart


def test_candidate_splits_series():
    c = CandidatePart(catalog_number=" 1756-en2t / d ")
    assert (c.catalog_number, c.series) == ("1756-EN2T", "D")


def test_candidate_explicit_series():
    c = CandidatePart(catalog_number="1756-EN2T", series="d")
    assert c.series == "D"


def test_candidate_contradiction():
    with pytest.raises(ValueError):
        CandidatePart(catalog_number="1756-EN2T/D", series="C")


def test_mitsubishi_suffix_not_series():
    c = CandidatePart(catalog_number="FX3U-32MR/ES")
    assert (c.catalog_number, c.series) == ("FX3U-32MR/ES", None)
