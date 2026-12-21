import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common import load  # noqa: E402

m = load(__file__)


def _def(key):
    return next((d for d in m.DEFS if d.key == key), None)


def test_first_pass_yield_exists_with_a_formula():
    d = _def("first_pass_yield")
    assert d is not None and d.formula_text and d.unit == "%"


def test_it_cites_a_source_we_allow():
    d = _def("first_pass_yield")
    assert any(d.source.startswith(s) for s in m.ALLOWED_SOURCES), d.source


def test_the_number_is_computed_by_a_fixed_rule():
    assert m.compute("first_pass_yield", {"first_pass_good": 95, "started": 100}) == 95.0
    assert m.compute("first_pass_yield", {"first_pass_good": 1, "started": 3}) == 33.3


def test_no_data_says_no_data_not_zero():
    assert m.compute("first_pass_yield", {"first_pass_good": 0, "started": 0}) is None


def test_every_definition_has_a_compute_rule_and_a_source():
    for d in m.DEFS:
        assert d.key in m.COMPUTE and d.source, d.key
