"""Rockwell Logix (ControlLogix / CompactLogix) over EtherNet/IP CIP, read-only.

The only CIP services ever built are Read Tag (0x4C), Multiple Service Packet (0x0A, wrapping reads only) and
Unconnected Send (0x52, the routing envelope). There is no encoder for Write Tag, Forward Open with a data
connection, program download, mode change or alarm acknowledge.

Address: a symbolic controller tag exactly as in Studio 5000:  Line1_Speed   Filler.State   Recipe.Step[3].Time
         Program:MainProgram.Count   (UDT members and array elements are plain paths, read one by one)
         optional  *<scale>  and  +<offset>
Atomic types BOOL SINT INT DINT LINT USINT UINT UDINT REAL LREAL come back as numbers. Reading a whole structure is
refused with a clear message: name the members you want. Multi-tag packets batch up to `max_tags_per_packet` reads.
"""
from __future__ import annotations

import asyncio
import logging
import re
import struct
from typing import Any, Optional

from collector.sources.base import Node
from collector.sources.plc.base import PlcSource
from collector.sources.plc.errors import PlcBadAddress, PlcProtocolError

log = logging.getLogger("collector.sources.plc")

TYPES = {0xC1: "?", 0xC2: "<b", 0xC3: "<h", 0xC4: "<i", 0xC5: "<q", 0xC6: "<B", 0xC7: "<H", 0xC8: "<I",
         0xCA: "<f", 0xCB: "<d"}
STATUS = {0x04: "tag name not found or malformed (check spelling and scope)", 0x05: "tag path destination unknown",
          0x08: "service not supported", 0x13: "not enough data in request", 0x1E: "embedded service error",
          0x26: "path size invalid", 0x0F: "permission denied on this tag", 0x10: "device state conflict",
          0x01: "connection failure", 0x06: "reply too large (lower max_tags_per_packet)"}
_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(?::[A-Za-z_][A-Za-z0-9_]*)?(\[\d+(,\d+){0,2}\])*(\.[A-Za-z_][A-Za-z0-9_]*(\[\d+(,\d+){0,2}\])*|\.\d{1,2})*$")
_SPLIT = re.compile(r"^(.*?)(?:\*(-?[\d.]+))?(?:\+(-?[\d.]+))?$")
MAX_MSG = 480


def split(raw: str) -> tuple[str, Optional[float], float]:
    m = _SPLIT.match(raw.strip())
    name = m[1]
    if not name or len(name) > 400 or not _NAME.match(name):
        raise PlcBadAddress(f"bad Logix tag name {raw!r}; use the tag path from Studio 5000, e.g. Filler.State or Recipe.Step[3].Time")
    return name, (float(m[2]) if m[2] else None), (float(m[3]) if m[3] else 0.0)


def tag_path(name: str) -> bytes:
    out = b""
    for part in re.split(r"\.(?![0-9]+$)", name):
        m = re.match(r"^([^\[]+)((?:\[[\d,]+\])*)$", part)
        sym = m[1].encode("ascii")
        out += b"\x91" + bytes([len(sym)]) + sym + (b"\x00" if len(sym) & 1 else b"")
        for idx in re.findall(r"\d+", m[2]):
            i = int(idx)
            out += (b"\x28" + bytes([i]) if i < 256 else b"\x29\x00" + struct.pack("<H", i) if i < 65536
                    else b"\x2a\x00" + struct.pack("<I", i))
    return out


def read_tag_request(name: str) -> bytes:
    p = tag_path(name)
    return bytes([0x4C, len(p) // 2]) + p + struct.pack("<H", 1)


NAMES = {0xC3: "INT", 0xC4: "DINT", 0xC7: "UINT", 0xC8: "UDINT"}


def reply_type(reply: bytes) -> Optional[str]:
    """The integer type a good read reply names, for a counter's limit."""
    if len(reply) < 4 or reply[2]:
        return None
    data = reply[4 + reply[3] * 2:]
    return NAMES.get(struct.unpack("<H", data[:2])[0]) if len(data) >= 2 else None


def decode_reply(reply: bytes) -> Any:
    """One CIP reply (service|0x80, reserved, status, ext size, ext..., data) to a value, or PlcProtocolError."""
    if len(reply) < 4:
        return PlcProtocolError("short CIP reply")
    status, ext = reply[2], reply[3]
    if status:
        return PlcProtocolError(f"Logix status 0x{status:02X}: {STATUS.get(status, 'read refused')}")
    data = reply[4 + ext * 2:]
    if len(data) < 2:
        return PlcProtocolError("short CIP reply")
    t = struct.unpack("<H", data[:2])[0]
    if t == 0x02A0:
        return PlcProtocolError("that tag is a structure; address its members (Tag.Member)")
    fmt = TYPES.get(t & 0x00FF)
    if fmt is None or len(data) < 2 + struct.calcsize(fmt):
        return PlcProtocolError(f"unsupported Logix data type 0x{t:04X}")
    return struct.unpack(fmt, data[2:2 + struct.calcsize(fmt)])[0]


class RockwellSource(PlcSource):
    kind = "rockwell"
    types: Optional[dict[str, str]] = None

    async def browse(self, path: Optional[str] = None) -> list[Node]:
        """The tags set up on this PC, each read once so its type is known."""
        try:
            await self.read(list(self.tags))
        except Exception:                                 # not reachable now: listed without types
            log.debug("plc types not read", exc_info=True)
        return await super().browse(path)

    def _data_type(self, address: str) -> Optional[str]:
        return (self.types or {}).get(address)
    default_port = 44818

    def __init__(self, host: str, *, slot: int = 0, **kw: Any) -> None:
        super().__init__(host, **kw)
        if not 0 <= slot <= 16:
            raise PlcBadAddress("slot must be 0..16")
        self.slot = slot
        self._rw: Optional[tuple[asyncio.StreamReader, asyncio.StreamWriter]] = None
        self._session = 0

    async def _enip(self, cmd: int, data: bytes) -> bytes:
        r, w = self._rw  # type: ignore[misc]
        w.write(struct.pack("<HHII8sI", cmd, len(data), self._session, 0, b"\0" * 8, 0) + data)
        await w.drain()
        head = await r.readexactly(24)
        c, ln, sess, status = struct.unpack("<HHII", head[:12])
        body = await r.readexactly(ln)
        if c != cmd or status:
            raise PlcProtocolError(f"EtherNet/IP error 0x{status:X}")
        if cmd == 0x65:
            self._session = sess
        return body

    async def _open(self) -> None:
        self._rw = await asyncio.open_connection(self.host, self.port)
        self._session = 0
        await self._enip(0x65, struct.pack("<HH", 1, 0))

    async def _close(self) -> None:
        if self._rw:
            self._rw[1].close()
            self._rw = None

    async def _send(self, message: bytes) -> bytes:
        """Wrap `message` in Unconnected Send routed to the CPU slot, return the CIP reply bytes."""
        pad = b"\x00" if len(message) & 1 else b""
        us = (b"\x52\x02\x20\x06\x24\x01\x0a\xf0" + struct.pack("<H", len(message)) + message + pad
              + bytes([1, 0, 1, self.slot]))
        body = await self._enip(0x6F, struct.pack("<IHH", 0, 8, 2) + struct.pack("<HH", 0, 0)
                                + struct.pack("<HH", 0xB2, len(us)) + us)
        n = struct.unpack("<H", body[6:8])[0]
        off = 8
        for _ in range(n):
            tid, ln = struct.unpack("<HH", body[off:off + 4])
            if tid == 0xB2:
                return body[off + 4:off + 4 + ln]
            off += 4 + ln
        raise PlcProtocolError("no CIP data in reply")

    async def _identity(self) -> dict[str, Any]:
        """Get_Attributes_All (0x01, a read) on the CPU's Identity object, class 1 instance 1 (CIP Vol 1, 5-2)."""
        reply = await self._send(b"\x01\x02\x20\x01\x24\x01")
        if len(reply) < 4 or reply[2]:
            raise PlcProtocolError("the identity request was refused")
        d = reply[4 + reply[3] * 2:]
        vendor, _type, _code, major, minor, _status, serial, n = struct.unpack("<HHHBBHIB", d[:15])
        return {"manufacturer": "Rockwell Automation" if vendor == 1 else f"vendor id {vendor}",     # ODVA vendor 1
                "product": d[15:15 + n], "version": f"{major}.{minor}", "serial": f"{serial:08X}"}

    async def _read_batch(self, addresses: list[str]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        jobs: list[tuple[str, str, Optional[float], float]] = []
        for raw in addresses:
            try:
                name, scale, shift = split(raw)
                jobs.append((raw, name, scale, shift))
            except PlcBadAddress as e:
                out[raw] = e
        group: list = []
        size = 0
        groups = []
        for j in jobs:
            ln = len(read_tag_request(j[1])) + 2
            if group and (len(group) >= self.budget.max_tags_per_packet or size + ln > MAX_MSG - 16):
                groups.append(group)
                group, size = [], 0
            group.append(j)
            size += ln
        if group:
            groups.append(group)
        for g in groups:
            reqs = [read_tag_request(j[1]) for j in g]
            if len(reqs) == 1:
                replies = [await self._send(reqs[0])]
            else:
                offs, pos = [], 2 + 2 * len(reqs)
                for q in reqs:
                    offs.append(pos)
                    pos += len(q)
                msg = (b"\x0a\x02\x20\x02\x24\x01" + struct.pack("<H", len(reqs))
                       + b"".join(struct.pack("<H", o) for o in offs) + b"".join(reqs))
                rep = await self._send(msg)
                if len(rep) < 6 or rep[2]:
                    err = PlcProtocolError(f"Logix status 0x{rep[2]:02X}: {STATUS.get(rep[2], 'read refused')}" if len(rep) > 2 else "short CIP reply")
                    for j in g:
                        out[j[0]] = err
                    continue
                cnt = struct.unpack("<H", rep[4:6])[0]
                o = [struct.unpack("<H", rep[6 + 2 * i:8 + 2 * i])[0] + 4 for i in range(cnt)]
                o.append(len(rep))
                replies = [rep[o[i]:o[i + 1]] for i in range(cnt)]
            for j, rp in zip(g, replies):
                v = decode_reply(rp)
                kind = reply_type(rp)
                if kind and j[2] is None and not j[3]:           # a scaled value is not the counter's own number
                    self.types = {**(self.types or {}), j[0]: kind}
                if not isinstance(v, PlcProtocolError) and isinstance(v, (int, float)) and not isinstance(v, bool) and (j[2] is not None or j[3]):
                    v = v * (j[2] if j[2] is not None else 1.0) + j[3]
                    v = round(v, 6)
                out[j[0]] = v
        return out


__all__ = ["RockwellSource", "decode_reply", "read_tag_request", "split", "tag_path"]
