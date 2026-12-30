"""Synthetic in-process PLC simulators (localhost only) for the four protocols.

libplctag's ab_server and snap7's server are native binaries that GitHub's runners and this Windows box do not
ship; these small responders speak the same wire protocols and are written independently of the drivers (they parse
requests from the spec, not from driver code). Each records every request it sees so tests can prove the collector
sent reads only. `kick()` drops every client (cable pulled); `restart()` is a PLC power cycle (memory is kept).
"""
from __future__ import annotations

import asyncio
import re
import struct
from typing import Any, Awaitable, Callable


class Sim:
    def __init__(self) -> None:
        self.port = 0
        self.seen: list[Any] = []
        self.connections = 0
        self.max_connections = 0
        self._server: asyncio.AbstractServer | None = None
        self._writers: set[asyncio.StreamWriter] = set()
        self.identity: dict[str, Any] | None = None    # brief 377; None: the device offers none
        self.bad_identity: str | None = None           # "rubbish" or "silent"

    async def misbehaves(self, w) -> bool:
        """An identity request answered with bytes that are not the protocol, or not at all."""
        if self.bad_identity == "rubbish":
            w.write(b"<html><body>\x00\xff nonsense</body></html>" * 4)
            await w.drain()
        return self.bad_identity is not None

    async def start(self, port: int = 0) -> "Sim":
        self._server = await asyncio.start_server(self._wrap, "127.0.0.1", port)
        self.port = self._server.sockets[0].getsockname()[1]
        return self

    async def _wrap(self, r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
        self._writers.add(w)
        self.connections += 1
        self.max_connections = max(self.max_connections, len(self._writers))
        try:
            await self.handle(r, w)
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            self._writers.discard(w)
            w.close()

    async def handle(self, r, w) -> None:  # pragma: no cover
        raise NotImplementedError

    async def kick(self) -> None:
        for w in list(self._writers):
            w.close()
        await asyncio.sleep(0.05)

    async def stop(self) -> None:
        if self._server:
            self._server.close()
        await self.kick()
        if self._server:
            await self._server.wait_closed()
            self._server = None

    async def restart(self) -> None:
        await self.stop()
        await self.start(self.port)


# ---------------- Modbus TCP ----------------
class ModbusSim(Sim):
    def __init__(self, holding: dict[int, int] | None = None, inputs: dict[int, int] | None = None,
                 coils: dict[int, int] | None = None, discrete: dict[int, int] | None = None, size: int = 1000) -> None:
        super().__init__()
        self.tables = {3: holding or {}, 4: inputs or {}, 1: coils or {}, 2: discrete or {}}
        self.size = size

    async def handle(self, r, w) -> None:
        while True:
            tid, _p, ln, unit = struct.unpack(">HHHB", await r.readexactly(7))
            pdu = await r.readexactly(ln - 1)
            fc = pdu[0]
            self.seen.append(fc)
            if fc == 0x2B and self.identity is not None:
                if await self.misbehaves(w):
                    continue
                first = pdu[3]
                objs = [(k, v.encode("latin-1")) for k, v in sorted(self.identity.items())
                        if (k < 3) == (pdu[2] == 1) and k >= first]
                out = bytes([0x2B, 0x0E, pdu[2], 1, 0, 0, len(objs)]) + b"".join(bytes([k, len(v)]) + v for k, v in objs)
            elif fc not in (1, 2, 3, 4):
                out = bytes([fc | 0x80, 1])
            else:
                start, count = struct.unpack(">HH", pdu[1:5])
                if start + count > self.size:
                    out = bytes([fc | 0x80, 2])
                elif fc in (1, 2):
                    bits = [self.tables[fc].get(start + i, 0) for i in range(count)]
                    data = bytearray((count + 7) // 8)
                    for i, b in enumerate(bits):
                        data[i // 8] |= b << (i % 8)
                    out = bytes([fc, len(data)]) + bytes(data)
                else:
                    out = bytes([fc, count * 2]) + b"".join(struct.pack(">H", self.tables[fc].get(start + i, 0)) for i in range(count))
            w.write(struct.pack(">HHHB", tid, 0, len(out) + 1, unit) + out)
            await w.drain()


# ---------------- Mitsubishi MC 3E binary ----------------
class McSim(Sim):
    CODES = {0xA8: "D", 0x90: "M", 0x9C: "X", 0x9D: "Y"}

    def __init__(self, mem: dict[tuple[str, int], int] | None = None) -> None:
        super().__init__()
        self.mem = mem or {}

    async def handle(self, r, w) -> None:
        while True:
            head = await r.readexactly(9)
            body = await r.readexactly(struct.unpack("<H", head[7:9])[0])
            _timer, cmd, sub = struct.unpack("<HHH", body[:6])
            if cmd == 0x0101:
                self.seen.append(cmd)
                if await self.misbehaves(w):
                    continue
                end, data = (0xC059, b"") if self.identity is None else (0, self.identity["model"].ljust(16).encode() + b"\x12\x34")
                w.write(b"\xd0\x00" + head[2:7] + struct.pack("<HH", 2 + len(data), end) + data)
                await w.drain()
                continue
            start = int.from_bytes(body[6:9], "little")
            code, points = body[9], struct.unpack("<H", body[10:12])[0]
            self.seen.append(cmd)
            dev = self.CODES.get(code)
            end, data = 0, b""
            if cmd != 0x0401 or dev is None:
                end = 0xC059
            elif dev == "D" and start + points > 8000:
                end = 0x4031
            elif sub & 1:
                bits = [self.mem.get((dev, start + i), 0) for i in range(points)]
                data = bytes((bits[i] << 4) | (bits[i + 1] if i + 1 < len(bits) else 0) for i in range(0, len(bits), 2))
            else:
                data = b"".join(struct.pack("<H", self.mem.get((dev, start + i), 0)) for i in range(points))
            w.write(b"\xd0\x00" + head[2:7] + struct.pack("<HH", 2 + len(data), end) + data)
            await w.drain()


# ---------------- Siemens S7comm ----------------
class S7Sim(Sim):
    def __init__(self, dbs: dict[int, bytearray] | None = None, mem: bytearray | None = None, put_get: bool = True) -> None:
        super().__init__()
        self.dbs, self.mem, self.put_get = dbs or {}, mem or bytearray(64), put_get
        self.tsaps: list[int] = []

    @staticmethod
    def _frame(payload: bytes) -> bytes:
        return struct.pack(">BBH", 3, 0, len(payload) + 4) + payload

    async def _rx(self, r) -> bytes:
        h = await r.readexactly(4)
        return await r.readexactly(struct.unpack(">H", h[2:4])[0] - 4)

    async def handle(self, r, w) -> None:
        cr = await self._rx(r)
        self.tsaps.append(struct.unpack(">H", cr[13:15])[0])
        w.write(self._frame(bytes([0x11, 0xD0, 0, 1, 0, 1, 0, 0xC0, 1, 0x0A, 0xC1, 2, 1, 0, 0xC2, 2, 1, 2])))
        while True:
            pdu = await self._rx(r)
            s7 = pdu[3:]
            ref = s7[4:6]
            if s7[1] == 7:                              # userdata: read SZL
                self.seen.append("szl")
                if await self.misbehaves(w):
                    continue
                szl = struct.unpack(">H", s7[22:24])[0]
                recs = (self.identity or {}).get(szl, [])
                if recs:
                    body = struct.pack(">HHHH", szl, 0, len(recs[0]), len(recs)) + b"".join(recs)
                    data = bytes([0xFF, 9]) + struct.pack(">H", len(body)) + body
                else:
                    data = bytes([0x0A, 0, 0, 0])
                params = bytes([0, 1, 0x12, 8, 0x12, 0x84, 1, 1, 0, 0, 0, 0])
                w.write(self._frame(b"\x02\xf0\x80\x32\x07\x00\x00" + ref + struct.pack(">HH", len(params), len(data))
                                    + params + data))
                await w.drain()
                continue
            func = s7[10]
            self.seen.append(func)
            if func == 0xF0:
                params = bytes([0xF0, 0, 0, 1, 0, 1, 0x03, 0xC0])
                w.write(self._frame(b"\x02\xf0\x80" + b"\x32\x03\x00\x00" + ref + struct.pack(">HHH", len(params), 0, 0) + params))
            elif func == 0x04 and not self.put_get:
                w.write(self._frame(b"\x02\xf0\x80" + b"\x32\x03\x00\x00" + ref + struct.pack(">HHH", 2, 0, 0x8500) + b"\x04\x00"))
            elif func == 0x04:
                n, items, pos = s7[11], [], 12
                for _ in range(n):
                    it = s7[pos:pos + 12]
                    pos += 12
                    tsz, ln, db, area = it[3], struct.unpack(">H", it[4:6])[0], struct.unpack(">H", it[6:8])[0], it[8]
                    items.append((tsz, ln, db, area, int.from_bytes(it[9:12], "big")))
                data = b""
                for k, (tsz, ln, db, area, addr) in enumerate(items):
                    buf = self.dbs.get(db) if area == 0x84 else self.mem if area == 0x83 else bytearray(64)
                    byte, bit = addr // 8, addr % 8
                    if buf is None or byte + (1 if tsz == 1 else ln) > len(buf):
                        item = bytes([0x0A, 0, 0, 0])
                    elif tsz == 1:
                        item = bytes([0xFF, 3, 0, 1, (buf[byte] >> bit) & 1])
                    else:
                        item = bytes([0xFF, 4]) + struct.pack(">H", ln * 8) + bytes(buf[byte:byte + ln])
                    data += item + (b"\x00" if len(item) & 1 and k < len(items) - 1 else b"")
                params = bytes([0x04, n])
                w.write(self._frame(b"\x02\xf0\x80" + b"\x32\x03\x00\x00" + ref + struct.pack(">HHH", 2, len(data), 0) + params + data))
            await w.drain()


# ---------------- Rockwell EtherNet/IP CIP ----------------
def _decode_path(p: bytes) -> str:
    name, i = "", 0
    while i < len(p):
        if p[i] == 0x91:
            ln = p[i + 1]
            seg = p[i + 2:i + 2 + ln].decode()
            name += ("." if name else "") + seg
            i += 2 + ln + (ln & 1)
        elif p[i] == 0x28:
            name += f"[{p[i + 1]}]"
            i += 2
        else:
            raise ValueError("unsupported segment")
    return name


class CipSim(Sim):
    ENC = {"BOOL": (0xC1, "?"), "SINT": (0xC2, "<b"), "INT": (0xC3, "<h"), "DINT": (0xC4, "<i"), "REAL": (0xCA, "<f")}

    def __init__(self, tags: dict[str, tuple[str, Any]] | None = None) -> None:
        super().__init__()
        self.tags = tags or {}
        self.slots: list[int] = []

    def _read(self, req: bytes) -> bytes:
        svc = req[0]
        self.seen.append(svc)
        if svc == 0x0A:
            n = struct.unpack("<H", req[6:8])[0]
            offs = [struct.unpack("<H", req[8 + 2 * i:10 + 2 * i])[0] for i in range(n)]
            base = 6                               # count field starts after 2-byte path header + 4-byte path
            subs = [req[base + o:base + (offs[i + 1] if i + 1 < n else len(req) - base)] for i, o in enumerate(offs)]
            reps = [self._read(s) for s in subs]
            o, pos = [], 2 + 2 * n
            for rp in reps:
                o.append(pos)
                pos += len(rp)
            return bytes([0x8A, 0, 0, 0]) + struct.pack("<H", n) + b"".join(struct.pack("<H", x) for x in o) + b"".join(reps)
        if svc == 0x01 and self.identity is not None:
            i = self.identity
            name = i["product"].encode("latin-1")
            return bytes([0x81, 0, 0, 0]) + struct.pack("<HHHBBHIB", i["vendor"], 14, 55, i["major"], i["minor"], 0,
                                                        i["serial"], len(name)) + name
        if svc != 0x4C:
            return bytes([svc | 0x80, 0, 0x08, 0])
        try:
            name = _decode_path(req[2:2 + req[1] * 2])
        except ValueError:
            return bytes([0xCC, 0, 0x04, 0])
        if name not in self.tags:
            return bytes([0xCC, 0, 0x04, 0])
        typ, val = self.tags[name]
        if typ == "STRUCT":
            return bytes([0xCC, 0, 0, 0]) + struct.pack("<HH", 0x02A0, 0x1234)
        code, fmt = self.ENC[typ]
        return bytes([0xCC, 0, 0, 0]) + struct.pack("<H", code) + struct.pack(fmt, val)

    async def handle(self, r, w) -> None:
        while True:
            head = await r.readexactly(24)
            cmd, ln = struct.unpack("<HH", head[:4])
            data = await r.readexactly(ln)
            sess = 0x1001
            if cmd == 0x65:
                out = struct.pack("<HH", 1, 0)
            elif cmd == 0x6F:
                n = struct.unpack("<H", data[6:8])[0]
                assert n == 2
                ln2 = struct.unpack("<H", data[14:16])[0]
                msg = data[16:16 + ln2]
                assert msg[0] == 0x52, "only Unconnected Send is expected"
                self.seen.append(0x52)
                mlen = struct.unpack("<H", msg[8:10])[0]
                inner = msg[10:10 + mlen]
                self.slots.append(msg[10 + mlen + (mlen & 1) + 3])
                if inner[0] == 0x01 and await self.misbehaves(w):
                    self.seen.append(0x01)
                    continue
                rep = self._read(inner)
                out = struct.pack("<IHH", 0, 0, 2) + struct.pack("<HH", 0, 0) + struct.pack("<HH", 0xB2, len(rep)) + rep
            else:
                break
            w.write(struct.pack("<HHII8sI", cmd, len(out), sess, 0, b"\0" * 8, 0) + out)
            await w.drain()
