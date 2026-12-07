import pytest

from rules import FirmwareParseError, compare_firmware, firmware_at_least, parse_firmware


@pytest.mark.parametrize("a,b,expected", [
    ("20.011", "20.11", 0),
    ("20.011", "20.2", 1),      # 11 > 2, not string order
    ("20.2", "20.011", -1),
    ("20", "20.0", 0),
    ("20.0.0", "20", 0),
    ("9.5", "10.1", -1),        # 9 < 10, not string order
    ("V20.011", "20.11", 0),
    ("Rev 3.2", "3.002", 0),
    ("32.012", "32.11", 1),
    (" 21.1 ", "21.001", 0),
])
def test_compare(a, b, expected):
    assert compare_firmware(a, b) == expected


def test_at_least():
    assert firmware_at_least("20.011", "20.11")
    assert firmware_at_least("21", "20.011")
    assert not firmware_at_least("19.99", "20")


@pytest.mark.parametrize("bad", ["", "abc", "20.x", "20..1", "1.2-beta", None])
def test_unparseable(bad):
    with pytest.raises(FirmwareParseError):
        parse_firmware(bad)
