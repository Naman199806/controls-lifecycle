import math

import pytest

from cad import CadParamsInvalid, CadTemplateUnknown, TEMPLATES, get_template
from cad.core.params import ParamSpec, validate

SPECS = (
    ParamSpec("width", "Width", "number", 40, min=10, max=100),
    ParamSpec("holes", "Holes", "integer", 2, unit="pcs", min=1, max=10),
    ParamSpec("thread", "Thread", "choice", "M12", unit="", choices=("M8", "M12")),
)


def test_defaults_fill_the_gaps_and_values_are_normalised():
    assert validate(SPECS, None) == {"width": 40, "holes": 2, "thread": "M12"}
    got = validate(SPECS, {"width": "42.50", "holes": 3.0, "thread": " M8 "})
    assert got == {"width": 42.5, "holes": 3, "thread": "M8"}
    assert isinstance(got["holes"], int)


@pytest.mark.parametrize("raw, param", [
    ({"width": 5}, "width"), ({"width": 101}, "width"), ({"width": "wide"}, "width"), ({"width": True}, "width"),
    ({"width": math.nan}, "width"), ({"width": math.inf}, "width"), ({"holes": 2.5}, "holes"),
    ({"thread": "M10"}, "thread"), ({"colour": "red"}, "colour"), ({"width": [1]}, "width"),
])
def test_bad_values_are_refused_with_the_parameter_named(raw, param):
    with pytest.raises(CadParamsInvalid) as e:
        validate(SPECS, raw)
    assert e.value.code == "CAD_PARAMS_INVALID"
    assert [x["param"] for x in e.value.details["errors"]] == [param]


def test_every_problem_is_reported_at_once():
    with pytest.raises(CadParamsInvalid) as e:
        validate(SPECS, {"width": 1, "holes": 0, "extra": 1})
    assert {x["param"] for x in e.value.details["errors"]} == {"width", "holes", "extra"}
    assert "at least 10 mm" in str(e.value)


def test_unknown_template():
    with pytest.raises(CadTemplateUnknown) as e:
        get_template("rocket")
    assert e.value.details["allowed"] == sorted(TEMPLATES)


def test_every_template_has_typed_ranged_parameters_with_units():
    assert set(TEMPLATES) == {"sensor_bracket", "mounting_plate", "sensor_clamp", "guard_panel", "v_block"}
    for t in TEMPLATES.values():
        names = [p.name for p in t.params]
        assert len(names) == len(set(names))
        assert {"process", "material", "quantity"} <= set(names)
        for p in t.params:
            if p.kind == "choice":
                assert p.default in p.choices
            else:
                assert p.min is not None and p.max is not None and p.min <= p.default <= p.max, (t.key, p.name)
                assert p.unit in ("mm", "deg", "pcs")
        spec = t.to_dict()
        assert spec["params"] and spec["processes"] and spec["materials"]
