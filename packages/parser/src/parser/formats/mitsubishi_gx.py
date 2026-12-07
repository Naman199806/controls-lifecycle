"""Parse Mitsubishi GX Works2/GX Works3 module configuration (I/O assignment) CSV exports.

Only hardware metadata is read: model name, slot and start XY address. Exports vary
by software version and language, so the header row is detected rather than assumed,
and the encoding is sniffed (UTF-8, UTF-8 with BOM, Shift-JIS, cp1252).

Mitsubishi catalog numbers keep their suffixes ("FX3U-32MR/ES" is not a series), so
`normalize_catalog_number` is used as-is for every model name.
"""

from __future__ import annotations

import csv
import io
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from parser.core.catalog import normalize_catalog_number
from parser.core.device import Device
from parser.core.errors import AppError

VENDOR = "Mitsubishi Electric"
HEADER_SCAN_LINES = 20

_CONTROLLER_PREFIXES = ("Q0", "Q1", "L0", "L2", "R0", "R1", "R32", "FX5U")
_EMPTY_MODELS = {"", "-", "--", "—", "EMPTY", "NONE", "N/A", "空き", "空", "未設定"}

# Normalized header text -> canonical column
_ALIASES = {
    "slot": "slot", "スロット": "slot",
    "model": "model", "modelname": "model", "形名": "model", "形式": "model",
    "type": "type", "moduletype": "type", "種別": "type", "タイプ": "type", "ユニット種別": "type",
    "points": "points", "点数": "points",
    "startxy": "start", "startx/y": "start", "start": "start",
    "先頭xy": "start", "先頭x/y": "start",
}

class GXParseError(AppError, ValueError):
    """Raised when a file is not a readable GX Works module configuration CSV."""
    code = "PARSER_GX_INVALID"


@dataclass
class GXResult:
    devices: list[Device] = field(default_factory=list)
    encoding_detected: str = ""
    warnings: list[str] = field(default_factory=list)


def _decode(data: bytes) -> tuple[str, str]:
    if data.startswith(b"\xef\xbb\xbf"):
        return data[3:].decode("utf-8"), "utf-8-sig"
    for enc, label in (("utf-8", "utf-8"), ("cp932", "shift_jis")):
        try:
            return data.decode(enc), label
        except UnicodeDecodeError:
            continue
    try:
        return data.decode("cp1252"), "cp1252"
    except UnicodeDecodeError as exc:
        raise GXParseError("Could not decode file as UTF-8, Shift-JIS or cp1252") from exc


def _nfkc(text: str) -> str:
    """Fold half-width katakana (ｽﾛｯﾄ) and full-width ASCII (ＸＹ, ０) to their usual forms."""
    return unicodedata.normalize("NFKC", text)


def _norm_header(cell: str) -> str:
    return re.sub(r"[\s_]+", "", _nfkc(cell).strip().lower())


def _find_header(rows: list[list[str]]) -> tuple[int, dict[str, int]]:
    for idx, row in enumerate(rows[:HEADER_SCAN_LINES]):
        cols: dict[str, int] = {}
        for pos, cell in enumerate(row):
            canon = _ALIASES.get(_norm_header(cell))
            if canon and canon not in cols:
                cols[canon] = pos
        if "model" in cols and ("slot" in cols or "type" in cols or "start" in cols):
            return idx, cols
    raise GXParseError(
        f"No header row found in first {HEADER_SCAN_LINES} lines "
        "(expected columns like Slot, Model Name, Points, Start XY)"
    )


def _read_source(source: str | Path | bytes) -> bytes:
    if isinstance(source, bytes):
        return source
    if isinstance(source, Path):
        return source.read_bytes()
    if "\n" in source or "," in source or "\t" in source:
        return source.encode("utf-8")
    return Path(source).read_bytes()


def _slot_number(text: str) -> Optional[int]:
    match = re.match(r"\s*(\d+)", text)
    return int(match.group(1)) if match else None


def _address(start: str, type_text: str) -> Optional[str]:
    start = _nfkc(start).strip().upper()
    if not start or start in {"-", "--"}:
        return None
    if start[0].isalpha():
        return start
    kind = _nfkc(type_text).strip().lower()
    # "in"/"out" only as whole words: "Intelligent" / "Intelli." modules use both X and Y
    if re.match(r"(input|in\b|入力)", kind):
        return "X" + start
    if re.match(r"(output|out\b|出力)", kind):
        return "Y" + start
    return start


def parse_gxworks_csv(source: str | Path | bytes) -> GXResult:
    """Parse a GX Works module configuration CSV from a path, text or bytes."""
    try:
        data = _read_source(source)
    except (OSError, ValueError) as exc:  # missing file, bad path (NUL byte, too long)
        raise GXParseError(f"Cannot read file: {exc}") from exc
    if not data.strip():
        raise GXParseError("File is empty")

    text, encoding = _decode(data)
    head = "\n".join(text.splitlines()[:HEADER_SCAN_LINES])
    delimiter = "\t" if head.count("\t") > head.count(",") else ","
    try:
        rows = [[c.strip() for c in r] for r in csv.reader(io.StringIO(text), delimiter=delimiter)]
    except csv.Error as exc:  # e.g. an unterminated quote swallowing the file past the field limit
        raise GXParseError(f"Malformed CSV: {exc}") from exc

    header_idx, cols = _find_header(rows)
    result = GXResult(encoding_detected=encoding)

    def cell(row: list[str], name: str) -> str:
        pos = cols.get(name)
        return row[pos] if pos is not None and pos < len(row) else ""

    for line_no, row in enumerate(rows[header_idx + 1:], start=header_idx + 2):
        if not any(row):
            continue
        model = cell(row, "model")
        if model.strip().upper() in _EMPTY_MODELS:
            continue
        slot_text = _nfkc(cell(row, "slot"))
        catalog, series = normalize_catalog_number(model)
        is_cpu = slot_text.strip().upper() == "CPU" or catalog.startswith(_CONTROLLER_PREFIXES)
        slot = _slot_number(slot_text)
        if slot is None and not is_cpu:
            result.warnings.append(f"Line {line_no}: no slot number for {model!r}")
        result.devices.append(Device(
            name=f"{catalog}@{slot_text.strip() or '?'}",
            catalog_number=catalog,
            series=series,
            raw_catalog_number=model,
            vendor=VENDOR,
            firmware=None,
            parent=None,
            slot=slot,
            address=_address(cell(row, "start"), cell(row, "type")),
            keying=None,
            is_controller=is_cpu,
        ))

    if not result.devices:
        result.warnings.append("Header found but no populated module rows")
    return result
