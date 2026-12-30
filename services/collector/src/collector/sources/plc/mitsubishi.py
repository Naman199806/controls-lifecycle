"""Mitsubishi MELSEC MC protocol, 3E binary frame over TCP, read-only. Only the commands 0401 (batch read) and 0101 (read type name) are built.

Address:  <device><number>[:<type>][*<scale>][+<offset>]     D100   D100:i16*0.1   D200:f32   M10   X1F   Y20
    D  data register (word)        M  internal relay (bit)
    X  input, Y output (bits; the numbers are hexadecimal, as on the PLC nameplate)
    type for D: u16 (default) i16 u32 i32 f32
"""
from __future__ import annotations

import asyncio
import re
import struct
from typing import Any, Optional

from collector.sources.plc.base import PlcSource
from collector.sources.plc.errors import PlcBadAddress, PlcProtocolError

DEVICES = {"D": (0xA8, False, 10), "M": (0x90, True, 10), "X": (0x9C, True, 16), "Y": (0x9D, True, 16)}
_ADDR = re.compile(r"^([DMXY])([0-9A-F]{1,6})(?::([a-z0-9]+))?(?:\*(-?[\d.]+))?(?:\+(-?[\d.]+))?$")
_T = {"u16": ("H", 1), "i16": ("h", 1), "u32": ("I", 2), "i32": ("i", 2), "f32": ("f", 2)}
END_CODES = {0xC050: "device or points out of range for this CPU", 0xC051: "too many points in one request",
             0xC056: "address out of range", 0xC059: "command or device not supported by this CPU",
             0xC061: "request data length wrong", 0x4031: "that device is not available (bad device number)"}
MAX_WORDS, MAX_BITS, MAX_GAP = 960, 7168, 4


class Addr:
    __slots__ = ("raw", "dev", "num", "bit", "type", "scale", "shift", "words")

    def __init__(self, raw: str) -> None:
        m = _ADDR.match(raw.strip().upper().replace(":U", ":u").replace(":I", ":i").replace(":F", ":f"))
        if not m:
            raise PlcBadAddress(f"bad MC address {raw!r}; expected e.g. D100, D100:i16*0.1, M10, X1F")
        self.raw, self.dev = raw, m[1]
        code, self.bit, base = DEVICES[self.dev]
        try:
            self.num = int(m[2], base)
        except ValueError:
            raise PlcBadAddress(f"bad MC address {raw!r}: {m[2]!r} is not a base-{base} number") from None
        t = m[3] or "u16"
        if self.bit:
            if m[3]:
                raise PlcBadAddress(f"bad MC address {raw!r}: bit devices take no type")
            self.type, self.words = "bool", 1
        else:
            if t not in _T:
                raise PlcBadAddress(f"bad MC address {raw!r}: unknown type {t!r}")
            self.type, self.words = t, _T[t][1]
        self.scale = float(m[4]) if m[4] else None
        self.shift = float(m[5]) if m[5] else 0.0

    def decode(self, vals: list[int]) -> Any:
        if self.bit:
            return bool(vals[0])
        v = struct.unpack("<" + _T[self.type][0], struct.pack("<" + "H" * self.words, *vals))[0]
        if self.scale is not None or self.shift:
            v = v * (self.scale if self.scale is not None else 1.0) + self.shift
        return round(v, 6) if isinstance(v, float) else v


def plan(addrs: list[Addr], max_points: int) -> list[tuple[str, int, int, list[Addr]]]:
    out: list[tuple[str, int, int, list[Addr]]] = []
    for dev in DEVICES:
        limit = min(max_points, MAX_BITS if DEVICES[dev][1] else MAX_WORDS)
        cur: Optional[list] = None
        for a in sorted((a for a in addrs if a.dev == dev), key=lambda a: a.num):
            end = a.num + a.words
            if cur and a.num - cur[2] <= MAX_GAP and end - cur[1] <= limit:
                cur[2] = max(cur[2], end)
                cur[3].append(a)
            else:
                if cur:
                    out.append((dev, cur[1], cur[2] - cur[1], cur[3]))
                cur = [dev, a.num, end, [a]]
        if cur:
            out.append((dev, cur[1], cur[2] - cur[1], cur[3]))
    return out


class MitsubishiSource(PlcSource):
    kind = "mitsubishi"

    def _data_type(self, address: str) -> Optional[str]:
        """The type the address declares (u16, i32 ...). A scaled value is not the counter's own number."""
        try:
            a = Addr(address)
        except PlcBadAddress:
            return None
        return None if a.scale is not None or a.shift else a.type
    default_port = 5007

    def __init__(self, host: str, *, network: int = 0, station: int = 0xFF, **kw: Any) -> None:
        super().__init__(host, **kw)
        self.network, self.pc = network & 0xFF, station & 0xFF
        self._rw: Optional[tuple[asyncio.StreamReader, asyncio.StreamWriter]] = None

    async def _open(self) -> None:
        self._rw = await asyncio.open_connection(self.host, self.port)

    async def _close(self) -> None:
        if self._rw:
            self._rw[1].close()
            self._rw = None

    async def _identity(self) -> dict[str, Any]:
        """Read CPU model name (command 0101, a read): MELSEC Communication Protocol Reference Manual, "Read type name".
        It gives the model name and nothing else."""
        r, w = self._rw  # type: ignore[misc]
        body = struct.pack("<HHH", 0x0010, 0x0101, 0)
        w.write(b"\x50\x00" + bytes([self.network, self.pc]) + struct.pack("<HBH", 0x03FF, 0, len(body)) + body)
        await w.drain()
        head = await r.readexactly(9)
        if head[:2] != b"\xd0\x00":
            raise PlcProtocolError("unexpected MC reply")
        data = await r.readexactly(struct.unpack("<H", head[7:9])[0])
        if struct.unpack("<H", data[:2])[0]:
            return {}                         # this CPU does not offer it
        return {"product": data[2:18].strip()}

    async def _batch_read(self, dev: str, start: int, points: int) -> list[int]:
        code, is_bit, _ = DEVICES[dev]
        r, w = self._rw  # type: ignore[misc]
        body = struct.pack("<HHHBBBBH", 0x0010, 0x0401, 1 if is_bit else 0, start & 0xFF, (start >> 8) & 0xFF,
                           (start >> 16) & 0xFF, code, points)
        w.write(b"\x50\x00" + bytes([self.network, self.pc]) + struct.pack("<HBH", 0x03FF, 0, len(body)) + body)
        await w.drain()
        head = await r.readexactly(9)
        if head[:2] != b"\xd0\x00":
            raise PlcProtocolError("unexpected MC reply")
        data = await r.readexactly(struct.unpack("<H", head[7:9])[0])
        end = struct.unpack("<H", data[:2])[0]
        if end:
            raise PlcProtocolError(f"MC end code 0x{end:04X}: {END_CODES.get(end, 'PLC refused the read')}")
        data = data[2:]
        if is_bit:
            return [((data[i // 2] >> (4 if i % 2 == 0 else 0)) & 1) for i in range(points) if i // 2 < len(data)]
        return list(struct.unpack(f"<{len(data) // 2}H", data))

    async def _read_batch(self, addresses: list[str]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        parsed: list[Addr] = []
        for s in addresses:
            try:
                parsed.append(Addr(s))
            except PlcBadAddress as e:
                out[s] = e
        for dev, start, count, members in plan(parsed, self.budget.max_tags_per_packet * 2):
            try:
                vals = await self._batch_read(dev, start, count)
            except PlcProtocolError as e:
                for a in members:
                    out[a.raw] = e
                continue
            for a in members:
                i = a.num - start
                chunk = vals[i:i + a.words]
                out[a.raw] = a.decode(chunk) if len(chunk) == a.words else PlcProtocolError("short MC reply")
        return out


__all__ = ["Addr", "MitsubishiSource", "plan"]
