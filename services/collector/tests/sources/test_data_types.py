"""Brief 382: a source says which integer type a counter is, so its limit is known. Synthetic addresses."""
from __future__ import annotations

import struct

from collector.sources.plc.modbus import ModbusSource
from collector.sources.plc.rockwell import reply_type
from collector.sources.plc.siemens import SiemensSource


def test_an_address_that_declares_its_type_says_it():
    s = SiemensSource("192.0.2.1")
    assert (s._data_type("DB1.DBW4"), s._data_type("DB1.DBD8:i32"), s._data_type("DB1.DBW4*0.1")) == ("u16", "i32", None)
    m = ModbusSource("192.0.2.1")
    assert (m._data_type("hr:100"), m._data_type("hr:7:i16"), m._data_type("nonsense")) == ("u16", "i16", None)


def test_a_logix_reply_names_its_type():
    ok = bytes([0xCC, 0, 0, 0]) + struct.pack("<Hh", 0xC3, 5)
    assert reply_type(ok) == "INT"
    assert reply_type(bytes([0xCC, 0, 0x04, 0])) is None
