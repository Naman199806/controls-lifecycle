"""Proof that no PLC driver can write (CLAUDE.md hard rule: read-only toward plant systems, always).

1. Source scan: nothing in collector/sources/plc calls a write-like method, other than the socket writer `w.write(...)`
   (which sends the request bytes), and no identifier names a write, download, mode change or acknowledge.
2. Wire scan: the only protocol operations the code can build are reads: Modbus function codes 1-4 and Read Device
   Identification (0x2B / 0x0E), CIP Read Tag (0x4C) inside Multiple Service Packet (0x0A) and Get_Attributes_All
   (0x01) on the Identity object, inside Unconnected Send (0x52), S7 setup + read var + read SZL, MC 0401 and 0101.
3. Public surface: every driver exposes only the read-only Source API.
4. The simulators saw only those operations (asserted per protocol in test_plc_drivers.py).
"""
from __future__ import annotations

import ast
import inspect
import re
from pathlib import Path

import collector.sources.plc as plc_pkg
from collector.sources.base import READ_ONLY_API
from collector.sources.plc import PLC_ADAPTERS

SRC = Path(plc_pkg.__file__).parent
FORBIDDEN_NAME = re.compile(r"write_?tag|writetag|write_?value|download|acknowledge|\back(nowledge)?_|set_mode|run_mode|"
                            r"program_mode|force|\bput\b|\bsend_write|0x4d\b|0x10\b|0x05\b.*write", re.I)
WRITE_CALLS = {"write_value", "write_values", "write_tag", "write_register", "write_coil", "write_registers",
               "write_coils", "set_value", "download", "upload", "acknowledge", "ack", "publish", "put", "patch", "delete",
               "post", "execute", "executemany", "commit", "call_method", "stop_plc", "start_plc"}


def _files():
    return sorted(SRC.glob("*.py"))


def test_no_write_like_calls():
    bad = []
    for f in _files():
        for n in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute):
                a = n.func.attr
                if a in WRITE_CALLS:
                    bad.append(f"{f.name}:{n.lineno} .{a}()")
                if a == "write" and not (isinstance(n.func.value, ast.Name) and n.func.value.id == "w"):
                    bad.append(f"{f.name}:{n.lineno} .write() on something that is not the socket writer")
    assert bad == []


def test_no_write_like_names():
    bad = []
    for f in _files():
        for n in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            name = n.name if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) else \
                n.id if isinstance(n, ast.Name) else n.attr if isinstance(n, ast.Attribute) else None
            if name and FORBIDDEN_NAME.search(name) and name != "w":
                bad.append(f"{f.name}:{n.lineno} {name}")
    assert bad == []


def test_only_read_functions_are_built_on_the_wire():
    modbus = (SRC / "modbus.py").read_text()
    assert "assert fc in (1, 2, 3, 4)" in modbus and set(re.findall(r'"(?:co|di|hr|ir)": (\d)', modbus)) == {"1", "2", "3", "4"}
    assert re.findall(r"0x2B, 0x0E", modbus) == ["0x2B, 0x0E"]                   # read device identification only
    cip = (SRC / "rockwell.py").read_text()
    assert "bytes([0x4C" in cip                                                        # Read Tag
    for write_service in ("0x4D", "0x4E", "0x53", "0x54", "0x4B"):            # write tag, forward close/open, set attrs
        assert write_service.lower() not in cip.lower(), write_service
    mc = (SRC / "mitsubishi.py").read_text()
    assert re.findall(r"0x0401|0x1401|0x0601", mc) == ["0x0401"]       # 1401 = batch write, never present
    assert set(re.findall(r"0x0010, (0x[0-9A-Fa-f]{4})", mc)) == {"0x0401", "0x0101"}   # read, read type name
    s7 = (SRC / "siemens.py").read_text()
    assert "params = bytes([0x04, len(items)])" in s7                        # the only S7 job built: read var
    assert re.findall(r"0x11, 0x44, 0x01", s7) == ["0x11, 0x44, 0x01"]        # userdata: CPU functions, read SZL
    assert "bytes([0x05" not in s7 and "0x1A" not in s7 and "0x28" not in s7  # write var / download / PLC control


def test_every_driver_exposes_only_the_read_only_interface():
    assert set(PLC_ADAPTERS) == {"rockwell", "siemens", "modbus", "mitsubishi"}
    for kind, cls in PLC_ADAPTERS.items():
        public = {n for n, _ in inspect.getmembers(cls) if not n.startswith("_") and callable(getattr(cls, n))}
        assert public <= READ_ONLY_API, (kind, public - READ_ONLY_API)
        assert cls.kind == kind
        for verb in ("write", "put", "set", "download", "acknowledge", "start", "stop", "force", "send"):
            assert not any(n.startswith(verb) for n in dir(cls) if not n.startswith("_")), (kind, verb)
