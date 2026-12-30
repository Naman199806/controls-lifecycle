"""Siemens S7comm (ISO-on-TCP, port 102), read-only. Only the S7 "read var" function (0x04) is built.

Address:  DB<n>.DBX<byte>.<bit> | DB<n>.DBB<byte> | DB<n>.DBW<byte> | DB<n>.DBD<byte>      data blocks
          M / I / Q  with X (M0.0), B (MB1), W (MW2), D (MD4)                               flags, inputs, outputs
          optional  :<type>  u8 i8 u16 i16 u32 i32 real   (defaults: B u8, W u16, D u32; use :real for REAL)
          optional  *<scale>  and  +<offset>

S7-1200 / S7-1500: the PLC refuses S7comm unless the project enables "Permit access with PUT/GET communication"
and the DB is non-optimised (absolute addressing). Ask the controls engineer to enable both; the collector only
reads. S7-300/400: set rack and slot (usually 0 and 2). S7-1200/1500: rack 0, slot 0 or 1.
"""
from __future__ import annotations

import asyncio
import re
import struct
from typing import Any, Optional

from collector.sources.plc.base import PlcSource
from collector.sources.plc.errors import PlcBadAddress, PlcProtocolError

AREAS = {"DB": 0x84, "M": 0x83, "I": 0x81, "Q": 0x82}
_ADDR = re.compile(r"^(?:DB(\d{1,5})\.DB|([MIQ]))([XBWD])(\d{1,6})(?:\.([0-7]))?(?::([a-z0-9]+))?(?:\*(-?[\d.]+))?(?:\+(-?[\d.]+))?$")
_SIZE = {"X": 1, "B": 1, "W": 2, "D": 4}
_FMT = {"u8": "B", "i8": "b", "u16": ">H", "i16": ">h", "u32": ">I", "i32": ">i", "real": ">f"}
_DEFAULT = {"B": "u8", "W": "u16", "D": "u32"}
RC = {0x01: "hardware fault", 0x03: "access to the object is not allowed (enable PUT/GET and use a non-optimised DB)",
      0x05: "address out of range", 0x06: "data type not supported", 0x07: "data type inconsistent",
      0x0A: "object does not exist (check the DB number and size)"}
HEADER_ERR = "the PLC refused the request; on S7-1200/1500 enable 'Permit access with PUT/GET' (docs/collector.md)"


class Addr:
    __slots__ = ("raw", "area", "db", "unit", "byte", "bit", "type", "scale", "shift", "size")

    def __init__(self, raw: str) -> None:
        m = _ADDR.match(re.sub(r"^([MIQ])(\d+\.\d)", r"\1X\2", raw.strip().upper()).replace(":REAL", ":real").replace(":U", ":u").replace(":I", ":i"))
        if not m:
            raise PlcBadAddress(f"bad S7 address {raw!r}; expected e.g. DB1.DBX0.0, DB1.DBW4, DB2.DBD8:real, M0.0")
        self.raw = raw
        self.db = int(m[1]) if m[1] else 0
        self.area = "DB" if m[1] else m[2]
        self.unit, self.byte = m[3], int(m[4])
        self.bit = int(m[5]) if m[5] is not None else None
        self.size = _SIZE[self.unit]
        if (self.unit == "X") != (self.bit is not None):
            raise PlcBadAddress(f"bad S7 address {raw!r}: bit addresses are X<byte>.<bit>, nothing else has a bit")
        t = m[6] or ("bool" if self.unit == "X" else _DEFAULT[self.unit])
        if self.unit != "X" and (t not in _FMT or struct.calcsize(_FMT[t]) != self.size):
            raise PlcBadAddress(f"bad S7 address {raw!r}: type {t!r} does not fit {self.unit}")
        if self.unit == "X" and m[6]:
            raise PlcBadAddress(f"bad S7 address {raw!r}: bit addresses take no type")
        self.type = t
        self.scale = float(m[7]) if m[7] else None
        self.shift = float(m[8]) if m[8] else 0.0

    def decode(self, data: bytes) -> Any:
        if self.unit == "X":
            return bool(data[0] & 1)
        v = struct.unpack(_FMT[self.type] if self.size > 1 else "<" + _FMT[self.type], data[:self.size])[0]
        if self.scale is not None or self.shift:
            v = v * (self.scale if self.scale is not None else 1.0) + self.shift
        return round(v, 6) if isinstance(v, float) else v


def _tpkt(payload: bytes) -> bytes:
    return struct.pack(">BBH", 3, 0, len(payload) + 4) + payload


class SiemensSource(PlcSource):
    kind = "siemens"

    def _data_type(self, address: str) -> Optional[str]:
        """The type the address declares (u16, i32 ...). A scaled value is not the counter's own number."""
        try:
            a = Addr(address)
        except PlcBadAddress:
            return None
        return None if a.scale is not None or a.shift else a.type
    default_port = 102

    def __init__(self, host: str, *, rack: int = 0, slot: int = 2, **kw: Any) -> None:
        super().__init__(host, **kw)
        if not (0 <= rack <= 7 and 0 <= slot <= 31):
            raise PlcBadAddress("rack must be 0..7 and slot 0..31")
        self.rack, self.slot = rack, slot
        self._rw: Optional[tuple[asyncio.StreamReader, asyncio.StreamWriter]] = None
        self._ref = 0

    async def _recv(self) -> bytes:
        r = self._rw[0]  # type: ignore[index]
        head = await r.readexactly(4)
        if head[0] != 3:
            raise PlcProtocolError("not an ISO-on-TCP reply")
        return await r.readexactly(struct.unpack(">H", head[2:4])[0] - 4)

    async def _open(self) -> None:
        r, w = self._rw = await asyncio.open_connection(self.host, self.port)
        tsap = 0x0100 | (self.rack << 5) | self.slot
        cr = bytes([0x11, 0xE0, 0, 0, 0, 1, 0, 0xC1, 2, 0x01, 0x00, 0xC2, 2]) + struct.pack(">H", tsap) + bytes([0xC0, 1, 0x0A])
        w.write(_tpkt(cr))
        await w.drain()
        cc = await self._recv()
        if len(cc) < 2 or cc[1] != 0xD0:
            raise PlcProtocolError("PLC refused the connection (check rack and slot)")
        self._ref = 0
        params = bytes([0xF0, 0, 0, 1, 0, 1, 0x03, 0xC0])
        w.write(_tpkt(b"\x02\xf0\x80" + struct.pack(">BBHHHH", 0x32, 1, 0, self._next(), len(params), 0) + params))
        await w.drain()
        resp = await self._recv()
        if len(resp) < 15 or resp[3] != 0x32 or resp[4] != 3:
            raise PlcProtocolError(f"unexpected S7 setup reply; {HEADER_ERR}")
        if len(resp) < 15 or struct.unpack(">H", resp[13:15])[0]:
            raise PlcProtocolError(HEADER_ERR)

    def _next(self) -> int:
        self._ref = (self._ref + 1) & 0xFFFF
        return self._ref

    async def _close(self) -> None:
        if self._rw:
            self._rw[1].close()
            self._rw = None

    async def _read_items(self, items: list[Addr]) -> list[Any]:
        r, w = self._rw  # type: ignore[misc]
        params = bytes([0x04, len(items)])
        for a in items:
            if a.unit == "X":
                tsz, length, pos = 0x01, 1, a.byte * 8 + a.bit
            else:
                tsz, length, pos = 0x02, a.size, a.byte * 8
            params += bytes([0x12, 0x0A, 0x10, tsz]) + struct.pack(">HH", length, a.db) + bytes([AREAS[a.area]]) + pos.to_bytes(3, "big")
        w.write(_tpkt(b"\x02\xf0\x80" + struct.pack(">BBHHHH", 0x32, 1, 0, self._next(), len(params), 0) + params))
        await w.drain()
        resp = await self._recv()
        if len(resp) < 15 or resp[3] != 0x32 or resp[4] != 3:
            raise PlcProtocolError("unexpected S7 reply")
        plen, dlen = struct.unpack(">HH", resp[9:13])
        err = struct.unpack(">H", resp[13:15])[0]
        if err:
            raise PlcProtocolError(f"S7 error 0x{err:04X}: {HEADER_ERR}")
        data = resp[15 + plen:15 + plen + dlen]
        out: list[Any] = []
        pos = 0
        for a in items:
            if pos + 4 > len(data):
                out.append(PlcProtocolError("short S7 reply"))
                continue
            rc, _tsz, ln = data[pos], data[pos + 1], struct.unpack(">H", data[pos + 2:pos + 4])[0]
            nbytes = (ln + 7) // 8 if _tsz == 3 else ln // 8 if _tsz in (4, 5) else ln
            body = data[pos + 4:pos + 4 + nbytes]
            pos += 4 + nbytes + (nbytes & 1)
            out.append(a.decode(body) if rc == 0xFF and len(body) >= 1 else PlcProtocolError(f"S7 {RC.get(rc, f'return code 0x{rc:02X}')}"))
        return out

    async def _read_szl(self, szl: int) -> list[bytes]:
        """One system status list: userdata, CPU functions, "read SZL" (a read). [] when the CPU does not offer it."""
        r, w = self._rw  # type: ignore[misc]
        params = bytes([0x00, 0x01, 0x12, 0x04, 0x11, 0x44, 0x01, 0x00])
        data = b"\xff\x09\x00\x04" + struct.pack(">HH", szl, 0)
        w.write(_tpkt(b"\x02\xf0\x80" + struct.pack(">BBHHHH", 0x32, 7, 0, self._next(), len(params), len(data))
                      + params + data))
        await w.drain()
        resp = await self._recv()
        if len(resp) < 13 or resp[3] != 0x32 or resp[4] != 7:
            raise PlcProtocolError("unexpected S7 reply")
        plen, dlen = struct.unpack(">HH", resp[9:13])
        got = resp[13 + plen:13 + plen + dlen]
        if len(got) < 12 or got[0] != 0xFF:
            return []
        size = struct.unpack(">H", got[8:10])[0]
        body = got[12:]
        return [body[i:i + size] for i in range(0, len(body) - size + 1, size)] if size >= 28 else []

    async def _identity(self) -> dict[str, Any]:
        # SZL 0x001C component identification (34-byte records), 0x0011 module identification (28-byte records):
        # Siemens "System Software for S7-300/400, System and Standard Functions", SZL-ID W#16#xy1C and W#16#xy11
        parts = {struct.unpack(">H", x[:2])[0]: x[2:34].split(b"\0", 1)[0].strip() for x in await self._read_szl(0x001C)}
        modules = {struct.unpack(">H", x[:2])[0]: x for x in await self._read_szl(0x0011)}
        order = modules[1][2:22].split(b"\0", 1)[0].strip() if 1 in modules else b""
        fw = modules.get(7)
        return {"manufacturer": parts.get(4), "serial": parts.get(5),
                "product": b" ".join(x for x in (parts.get(7), order) if x),
                "version": f"V{fw[25]}.{fw[26]}.{fw[27]}" if fw is not None and fw[24:25] == b"V" else None}

    async def _read_batch(self, addresses: list[str]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        parsed: list[Addr] = []
        for s in addresses:
            try:
                parsed.append(Addr(s))
            except PlcBadAddress as e:
                out[s] = e
        for i in range(0, len(parsed), min(self.budget.max_tags_per_packet, 12)):
            part = parsed[i:i + min(self.budget.max_tags_per_packet, 12)]
            try:
                got = await self._read_items(part)
            except PlcProtocolError as e:
                got = [e] * len(part)
            for a, v in zip(part, got):
                out[a.raw] = v
        return out


__all__ = ["Addr", "SiemensSource"]
