from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from collector.config import parse_config

FIXTURES = Path(__file__).parent / "fixtures"
API = "https://api.example.test"


@pytest.fixture
def export_dir(tmp_path: Path) -> Path:
    d = tmp_path / "exports"
    d.mkdir()
    return d


@pytest.fixture
def sample(export_dir: Path) -> Path:
    dst = export_dir / "line1.L5X"
    shutil.copy(FIXTURES / "collector_sample.L5X", dst)
    return dst


@pytest.fixture
def cfg(tmp_path: Path, export_dir: Path):
    return parse_config({"api_url": API, "api_key_env": "COLLECTOR_API_KEY", "folders": [str(export_dir)],
                         "stable_seconds": 10, "state_dir": str(tmp_path / "state")}, base_dir=tmp_path)
