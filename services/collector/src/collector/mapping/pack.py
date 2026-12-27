"""A closed stretch of buffered values as one small blob (brief 362). Lossless: `decode(encode(rows)) == rows`, down to
the text of every time and value.

Column by column, then zlib: ids and times as differences, addresses and time sources as numbers into a list, counters
as the step since the address's last number, decimals as the bits that changed. Anything that does not come back the
same from its compact form is kept as the text it was.
"""
from __future__ import annotations

import struct
import zlib
from datetime import datetime, timedelta, timezone
from typing import NamedTuple, Optional

VERSION = 1
EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
NAIVE_EPOCH = datetime(1970, 1, 1)
US = timedelta(microseconds=1)
NAIVE = 10**6                        # offset code of a time with no zone (real offsets are within +-86400 s)

NONE, FALSE, TRUE, INT, FLOAT, TEXT = range(6)
CONSTANTS = {"null": NONE, "false": FALSE, "true": TRUE}
WORDS = {v: k for k, v in CONSTANTS.items()}


class Row(NamedTuple):
    id: int
    address: str
    ts: str
    value: str                       # the JSON text
    ts_source: str
    read_at: Optional[float]
    gap_at: Optional[str]


def _put(out: bytearray, n: int) -> None:
    """A signed number of any size, small ones in one byte."""
    n = n * 2 if n >= 0 else -n * 2 - 1
    while n > 0x7F:
        out.append(n & 0x7F | 0x80)
        n >>= 7
    out.append(n)


def _put_text(out: bytearray, s: str) -> None:
    b = s.encode("utf-8", "surrogatepass")
    _put(out, len(b))
    out += b


class _Reader:
    def __init__(self, data: bytes) -> None:
        self.data, self.at = data, 0

    def number(self) -> int:
        n = shift = 0
        while True:
            b = self.data[self.at]
            self.at += 1
            n |= (b & 0x7F) << shift
            if b < 0x80:
                return n >> 1 if not n & 1 else -(n >> 1) - 1
            shift += 7

    def take(self, n: int) -> bytes:
        self.at += n
        return self.data[self.at - n:self.at]

    def text(self) -> str:
        return self.take(self.number()).decode("utf-8", "surrogatepass")


def _time(text: str) -> Optional[tuple[int, int]]:
    """(microseconds of the wall clock since 1970, offset code), if the text is exactly what these give back."""
    try:
        d = datetime.fromisoformat(text)
        offset = d.utcoffset()
        micro = (d.replace(tzinfo=None) - NAIVE_EPOCH) // US
        code = NAIVE if offset is None else int(offset.total_seconds())
        return (micro, code) if _time_text(micro, code) == text else None
    except (ValueError, OverflowError):
        return None


def _time_text(micro: int, code: int) -> str:
    d = NAIVE_EPOCH + timedelta(microseconds=micro)
    return (d if code == NAIVE else d.replace(tzinfo=timezone(timedelta(seconds=code)))).isoformat()


def _number(text: str) -> tuple[int, object]:
    """The compact kind of a value's JSON text, and what it holds."""
    if text in CONSTANTS:
        return CONSTANTS[text], None
    try:
        i = int(text)
        if str(i) == text:
            return INT, i
    except ValueError:
        pass
    try:
        f = float(text)
        if repr(f) == text:
            return FLOAT, struct.unpack(">Q", struct.pack(">d", f))[0]
    except ValueError:
        pass
    return TEXT, text


def _bits(f: float) -> int:
    return struct.unpack(">q", struct.pack(">d", f))[0]


def encode(rows: list[Row]) -> bytes:
    names: dict[str, int] = {}
    ids, addr, times, values, source, read, gap = (bytearray() for _ in range(7))
    last_id = last_read = 0
    last_time: dict[int, tuple[int, int, int]] = {}      # address -> (micro, step, offset)
    last_int: dict[int, int] = {}
    last_float: dict[int, int] = {}

    def name(s: str) -> int:
        return names.setdefault(s, len(names))

    for r in rows:
        _put(ids, r.id - last_id)
        last_id = r.id
        a = name(r.address)
        _put(addr, a)
        t = _time(r.ts)
        if t is None:
            times.append(1)
            _put_text(times, r.ts)
        else:
            times.append(0)
            micro, step, offset = last_time.get(a, (0, 0, 0))
            _put(times, t[0] - micro - step)
            _put(times, t[1] - offset)
            last_time[a] = (t[0], t[0] - micro if a in last_time else 0, t[1])
        kind, v = _number(r.value)
        values.append(kind)
        if kind == INT:
            _put(values, v - last_int.get(a, 0))
            last_int[a] = v
        elif kind == FLOAT:
            values += (v ^ last_float.get(a, 0)).to_bytes(8, "big")
            last_float[a] = v
        elif kind == TEXT:
            _put_text(values, v)
        _put(source, name(r.ts_source))
        if r.read_at is None:
            read.append(1)
        else:
            read.append(0)
            bits = _bits(r.read_at)
            _put(read, bits - last_read)
            last_read = bits
        if r.gap_at is None:
            gap.append(0)
        else:
            gap.append(1)
            _put_text(gap, r.gap_at)

    out = bytearray()
    _put(out, len(rows))
    _put(out, len(names))
    for s in names:
        _put_text(out, s)
    for column in (ids, addr, times, values, source, read, gap):
        _put(out, len(column))
        out += column
    return bytes([VERSION]) + zlib.compress(bytes(out), 6)


def decode(blob: bytes) -> list[Row]:
    if blob[0] != VERSION:
        raise ValueError(f"the buffer was packed by a newer collector (format {blob[0]}): update this one again")
    r = _Reader(zlib.decompress(blob[1:]))
    n = r.number()
    names = [r.text() for _ in range(r.number())]
    ids, addr, times, values, source, read, gap = (_Reader(r.take(r.number())) for _ in range(7))
    out: list[Row] = []
    last_id = last_read = 0
    last_time: dict[int, tuple[int, int, int]] = {}
    last_int: dict[int, int] = {}
    last_float: dict[int, int] = {}
    for _ in range(n):
        last_id += ids.number()
        a = addr.number()
        if times.take(1)[0]:
            ts = times.text()
        else:
            micro, step, offset = last_time.get(a, (0, 0, 0))
            now = micro + step + times.number()
            offset += times.number()
            last_time[a] = (now, now - micro if a in last_time else 0, offset)
            ts = _time_text(now, offset)
        kind = values.take(1)[0]
        if kind == INT:
            last_int[a] = last_int.get(a, 0) + values.number()
            value = str(last_int[a])
        elif kind == FLOAT:
            last_float[a] = int.from_bytes(values.take(8), "big") ^ last_float.get(a, 0)
            value = repr(struct.unpack(">d", last_float[a].to_bytes(8, "big"))[0])
        elif kind == TEXT:
            value = values.text()
        else:
            value = WORDS[kind]
        src = names[source.number()]
        read_at = None
        if not read.take(1)[0]:
            last_read += read.number()
            read_at = struct.unpack(">d", struct.pack(">q", last_read))[0]
        gap_at = gap.text() if gap.take(1)[0] else None
        out.append(Row(last_id, names[a], ts, value, src, read_at, gap_at))
    return out


__all__ = ["Row", "decode", "encode"]
