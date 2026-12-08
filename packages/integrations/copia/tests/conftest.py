from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest

FIX = Path(__file__).resolve().parent / "fixtures"
PARSER_FIX = Path(__file__).resolve().parents[3] / "parser" / "tests" / "fixtures"


def make_zip(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return buf.getvalue()


@pytest.fixture
def recording() -> Path:
    return FIX / "copia_recorded.json"


@pytest.fixture
def l5x_v1() -> bytes:
    return (PARSER_FIX / "plc_change_v1.L5X").read_bytes()


@pytest.fixture
def l5x_v2() -> bytes:
    return (PARSER_FIX / "plc_change_v2.L5X").read_bytes()
