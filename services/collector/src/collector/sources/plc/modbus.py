"""Modbus TCP, read-only. Only the read functions 1, 2, 3, 4 and Read Device Identification (0x2B / 0x0E) are ever
built; there is no encoder for any other.

Address:  <table>:<offset>[:<type>][*<scale>][+<offset>]       offset is the 0-based protocol address
    table  co (coils, fc1) | di (discrete inputs, fc2) | hr (holding registers, fc3) | ir (input registers, fc4)
    type   u16 (default) i16 u32 i32 f32, add "s" to swap the two words (u32s, i32s, f32s); bool for co / di
    e.g.   hr:100            hr:100:i16*0.1          ir:10:f32          hr:20:u32s*0.01+5          co:3
"""
from __future__ import annotations

import asyncio
import re
import struct
from typing import Any, Optional

from collector.sources.plc.base import PlcSource
from collector.sources.plc.errors import PlcBadAddress, PlcError, PlcProtocolError

READ_FUNCTIONS = {"co": 1, "di": 2, "hr": 3, "ir": 4}
_TYPES = {"u16": ("H", 1), "i16": ("h", 1), "u32": ("I", 2), "i32": ("i", 2), "f32": ("f", 2), "bool": ("?", 0)}
_ADDR = re.compile(r"^(co|di|hr|ir):(\d{1,5})(?::([a-z0-9]+))?(?:\*(-?[\d.]+))?(?:\+(-?[\d.]+))?$")
EXC = {1: "illegal function", 2: "illegal data address (tag does not exist)", 3: "illegal data value",
       4: "device failure", 6: "device busy"}
MAX_REGS, MAX_BITS, MAX_GAP = 125, 2000, 4


class Addr:
    __slots__ = ("raw", "table", "offset", "type", "swap", "scale", "shift", "words")

    def __init__(self, raw: str) -> None:
        m = _ADDR.match(raw.strip().lower())
        if not m:
            raise PlcBadAddress(f"bad Modbus address {raw!r}; expected e.g. hr:100, ir:10:f32, co:3, hr:7:i16*0.1")
        self.raw, self.table, self.offset = raw, m[1], int(m[2])
        t = m[3] or ("bool" if self.table in ("co", "di") else "u16")
        self.swap = t.endswith("s") and t[:-1] in _TYPES and t != "bool"
        self.type = t[:-1] if self.swap else t
        if self.type not in _TYPES or self.offset > 65535:
            raise PlcBadAddress(f"bad Modbus address {raw!r}: unknown type {t!r} or offset out of range")
        if (self.table in ("co", "di")) != (self.type == "bool"):
            raise PlcBadAddress(f"bad Modbus address {raw!r}: bool goes with co / di only")
        self.scale = float(m[4]) if m[4] else None
        self.shift = float(m[5]) if m[5] else 0.0
        self.words = _TYPES[self.type][1] or 1

    def decode(self, regs: list[int]) -> Any:
        if self.type == "bool":
            return bool(regs[0])
        raw = b"".join(struct.pack(">H", r) for r in (regs[::-1] if self.swap else regs))
        v = struct.unpack(">" + _TYPES[self.type][0], raw)[0]
        if self.scale is not None or self.shift:
            v = v * (self.scale if self.scale is not None else 1.0) + self.shift
        return round(v, 6) if isinstance(v, float) else v


def plan(addrs: list[Addr], max_regs: int) -> list[tuple[str, int, int, list[Addr]]]:
    """Group addresses into (table, start, count, members) read requests: close neighbours share one request."""
    out: list[tuple[str, int, int, list[Addr]]] = []
    for table in READ_FUNCTIONS:
        limit = MAX_BITS if table in ("co", "di") else min(MAX_REGS, max_regs)
        cur: Optional[list] = None
        for a in sorted((a for a in addrs if a.table == table), key=lambda a: a.offset):
            end = a.offset + a.words
            if cur and a.offset - cur[2] <= MAX_GAP and end - cur[1] <= limit:
                cur[2] = max(cur[2], end)
                cur[3].append(a)
            else:
                if cur:
                    out.append((table, cur[1], cur[2] - cur[1], cur[3]))
                cur = [table, a.offset, end, [a]]
        if cur:
            out.append((table, cur[1], cur[2] - cur[1], cur[3]))
    return out


class ModbusSource(PlcSource):
    kind = "modbus"

    def _data_type(self, address: str) -> Optional[str]:
        """The type the address declares (u16, i32 ...). A scaled value is not the counter's own number."""
        try:
            a = Addr(address)
        except PlcBadAddress:
            return None
        return None if a.scale is not None or a.shift else a.type
    default_port = 502

    def __init__(self, host: str, *, unit_id: int = 1, **kw: Any) -> None:
        super().__init__(host, **kw)
        if not 0 <= unit_id <= 255:
            raise PlcBadAddress("unit_id must be 0..255")
        self.unit_id = unit_id
        self._rw: Optional[tuple[asyncio.StreamReader, asyncio.StreamWriter]] = None
        self._tid = 0

    async def _open(self) -> None:
        self._rw = await asyncio.open_connection(self.host, self.port)

    async def _close(self) -> None:
        if self._rw:
            self._rw[1].close()
            self._rw = None

    async def _request(self, fc: int, start: int, count: int) -> bytes:
        assert fc in (1, 2, 3, 4) and self._rw
        r, w = self._rw
        self._tid = (self._tid + 1) & 0xFFFF
        w.write(struct.pack(">HHHBBHH", self._tid, 0, 6, self.unit_id, fc, start, count))
        await w.drain()
        head = await r.readexactly(7)
        tid, pid, length, _unit = struct.unpack(">HHHB", head)
        body = await r.readexactly(length - 1)
        if tid != self._tid or pid != 0 or not body:
            raise PlcProtocolError("unexpected Modbus reply")
        if body[0] & 0x80:
            code = body[1] if len(body) > 1 else 0
            raise PlcProtocolError(f"Modbus exception {code}: {EXC.get(code, 'unknown')}")
        return body[2:2 + body[1]] if body[0] == fc else b""

    async def _identity(self) -> dict[str, Any]:
        """Read Device Identification (function 0x2B, MEI type 0x0E, a read): the basic objects 0-2, then the regular
        ones where the device has them (Modbus Application Protocol 1.1b3, 6.21)."""
        r, w = self._rw  # type: ignore[misc]
        got: dict[int, bytes] = {}
        for code, first in ((1, 0), (2, 3)):
            self._tid = (self._tid + 1) & 0xFFFF
            w.write(struct.pack(">HHHBBBBB", self._tid, 0, 5, self.unit_id, 0x2B, 0x0E, code, first))
            await w.drain()
            tid, pid, length, _unit = struct.unpack(">HHHB", await r.readexactly(7))
            body = await r.readexactly(length - 1)
            if tid != self._tid or pid != 0 or len(body) < 2:
                raise PlcProtocolError("unexpected Modbus reply")
            if body[0] == 0xAB:               # the device does not offer it: a normal answer
                break
            if body[0] != 0x2B or body[1] != 0x0E or len(body) < 7:
                raise PlcProtocolError("unexpected Modbus reply")
            at = 7
            for _ in range(body[6]):
                if at + 2 > len(body):
                    break
                got[body[at]] = body[at + 2:at + 2 + body[at + 1]]
                at += 2 + body[at + 1]
        return {"manufacturer": got.get(0), "product": got.get(4) or got.get(5) or got.get(1), "version": got.get(2)}

    async def _read_batch(self, addresses: list[str]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        parsed: list[Addr] = []
        for s in addresses:
            try:
                parsed.append(Addr(s))
            except PlcBadAddress as e:
                out[s] = e
        for table, start, count, members in plan(parsed, self.budget.max_tags_per_packet * 2):
            try:
                data = await self._request(READ_FUNCTIONS[table], start, count)
            except PlcProtocolError as e:          # one bad address range must not hide the others
                for a in members:
                    out[a.raw] = e
                continue
            if table in ("co", "di"):
                bits = [(data[i // 8] >> (i % 8)) & 1 for i in range(count) if i // 8 < len(data)]
                regs = bits
            else:
                regs = list(struct.unpack(f">{len(data) // 2}H", data))
            for a in members:
                i = a.offset - start
                try:
                    out[a.raw] = a.decode(regs[i:i + a.words])
                except (IndexError, struct.error):
                    out[a.raw] = PlcProtocolError("short Modbus reply")
        return out


__all__ = ["Addr", "ModbusSource", "plan"]
