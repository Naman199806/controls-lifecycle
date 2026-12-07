from __future__ import annotations

from pathlib import Path

import pytest
from parser.core.device import Device

from rules import load_rules

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="session")
def seed():
    return load_rules(include_synthetic=True)


@pytest.fixture
def device():
    def make(catalog="1756-ENBT", series="A", firmware="6.001", keying="Disabled",
             vendor="Rockwell Automation"):
        return Device(
            name="ENET1", catalog_number=catalog, series=series,
            raw_catalog_number=f"{catalog}/{series}" if series else catalog,
            vendor=vendor, firmware=firmware, parent="Local", slot=2, address=None,
            keying=keying,
        )
    return make
