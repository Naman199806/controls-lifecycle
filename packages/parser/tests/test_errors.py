import importlib
import pkgutil
import re
from pathlib import Path

import parser
from parser import AppError

DOC = Path(__file__).resolve().parents[3] / "docs" / "error-codes.md"
PKG = "parser"


def _import_all():
    for m in pkgutil.walk_packages(parser.__path__, PKG + "."):
        try:
            importlib.import_module(m.name)
        except ImportError:
            pass  # optional extras (e.g. provider SDKs) may be absent


def _subclasses(cls):
    for sub in cls.__subclasses__():
        yield sub
        yield from _subclasses(sub)


def test_error_codes_unique_formatted_and_documented():
    _import_all()
    doc = DOC.read_text(encoding="utf-8")
    owned = [c for c in _subclasses(AppError) if c.__module__.split(".")[0] == PKG]
    assert owned, "no AppError subclasses found"
    all_codes = [c.code for c in _subclasses(AppError) if "code" in vars(c)]
    for c in owned:
        if "code" not in vars(c):
            continue  # inherits its parent's code
        assert re.match(r"^[A-Z]+(_[A-Z0-9]+)+$", c.code), c
        assert all_codes.count(c.code) == 1, c
        assert "`" + c.code + "`" in doc, f"{c.code} missing from docs/error-codes.md"


def test_app_error_basics():
    e = AppError("boom", details={"k": 1})
    assert str(e) == "boom" and e.details == {"k": 1} and e.retryable is False
