"""HMI alarm configuration exports -> alarm map (alarm number, text, trigger tag, bit).

Supported (fixed rules, no AI):
  * FactoryTalk View ME/SE alarm XML (``<triggers>`` + ``<messages>``). A ``bit`` trigger's message with
    trigger-value N is bit N-1 of the trigger word (FactoryTalk View "Bit" trigger type); a ``value``
    trigger's message is active while the tag equals its trigger value. The alarm number is the
    message ``identifier`` when present, else its trigger value.
  * FactoryTalk Alarms and Events tag-based alarm XML: ``DigitalAlarm`` (InputTag + Condition) and
    ``AnalogAlarm`` (level alarms, decoded by the server). The alarm name is its number.
  * WinCC (TIA Portal) alarm list export, CSV or XLSX: ID, alarm text, trigger tag, trigger bit.
  * Weintek EasyBuilder and Pro-face GP-Pro EX alarm CSV (simple bit / word-compare alarms): the row
    number is the alarm number; a bit address like ``D-200.5`` is split into tag and bit.
XML is parsed with defusedxml only (entities and DTDs are refused). Rows that cannot be mapped are
reported in ``bad_rows``; nothing is guessed.
"""
from __future__ import annotations

import re
from typing import Optional

from defusedxml import DefusedXmlException
from defusedxml.ElementTree import fromstring

from ._table import find_header, norm, parse_int, read_rows, split_bit, to_bytes
from .model import (
    AlarmDef, AlarmMapResult, HmiParseError, MAX_ALARMS, MAX_BIT, MAX_NUMBER, MAX_TAG, MAX_TEXT,
)

_CONFIG_ALIASES = {
    "id": "number", "no": "number", "number": "number", "alarmid": "number", "alarmnumber": "number",
    "alarmno": "number", "messagenumber": "number", "msgnumber": "number", "identifier": "number",
    "alarmtext": "text", "text": "text", "message": "text", "content": "text", "messagetext": "text",
    "alarmmessage": "text", "description": "text",
    "triggertag": "tag", "tag": "tag", "readaddress": "tag", "bitaddress": "tag", "address": "tag",
    "triggeraddress": "tag", "wordaddress": "tag",
    "triggerbit": "bit", "bit": "bit", "bitnumber": "bit",
    "triggervalue": "value", "condition": "condition",
    "class": "severity_text", "priority": "severity_text", "severity": "severity",
}
_ME_TRIGGER = {"bit": "bit", "value": "value", "lsbit": "bit"}


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def _clean_tag(exp: Optional[str]) -> Optional[str]:
    """``{[PLC1]Filler_Alarms}`` / ``{::[PLC1]X}`` -> ``[PLC1]Filler_Alarms``."""
    if not exp:
        return None
    t = exp.strip().strip("{}").strip()
    if t.startswith("::"):
        t = t[2:]
    return t[:MAX_TAG] or None


def _text(v: Optional[str]) -> str:
    return " ".join((v or "").split())[:MAX_TEXT]


def _add(res: AlarmMapResult, seen: set[str], a: AlarmDef) -> None:
    if len(res.alarms) >= MAX_ALARMS:
        raise HmiParseError(f"more than {MAX_ALARMS} alarms in one file", details={"max_rows": MAX_ALARMS})
    if a.number in seen:
        res.bad_rows.append({"row": a.source_row, "reason": f"duplicate alarm number {a.number}; first kept"})
        return
    seen.add(a.number)
    res.alarms.append(a)


def _xml_root(data: bytes):
    try:
        return fromstring(data, forbid_dtd=True)
    except DefusedXmlException as exc:
        raise HmiParseError("the XML declares a DTD or entities, which are refused") from exc
    except Exception as exc:  # ParseError
        raise HmiParseError(f"the XML cannot be read: {type(exc).__name__}") from exc


def parse_factorytalk_alarm_xml(data: bytes | str) -> AlarmMapResult:
    root = _xml_root(to_bytes(data))
    elems = list(root.iter())
    digital = [e for e in elems if _local(e.tag) in ("digitalalarm", "analogalarm")]
    if digital:
        return _parse_ae(digital)
    triggers = {}
    for e in elems:
        if _local(e.tag) == "trigger" and e.get("id"):
            triggers[e.get("id")] = (_ME_TRIGGER.get((e.get("type") or "bit").lower()), _clean_tag(e.get("exp")))
    messages = [e for e in elems if _local(e.tag) == "message"]
    if not messages:
        raise HmiParseError("no alarm messages found (expected FactoryTalk View <messages> or A&E alarms)")
    res = AlarmMapResult(format="factorytalk_view")
    seen: set[str] = set()
    for pos, m in enumerate(messages, start=1):
        trig_id = (m.get("trigger") or "").lstrip("#")
        kind, tag = triggers.get(trig_id, (None, None))
        if trig_id not in triggers:
            res.bad_rows.append({"row": pos, "reason": f"message refers to undefined trigger {trig_id or '(none)'}"})
            continue
        if kind is None:
            res.bad_rows.append({"row": pos, "reason": f"trigger {trig_id} has an unsupported type"})
            continue
        tv = (m.get("trigger-value") or "").strip()
        tv_int = parse_int(tv)
        if tv_int is None:
            res.bad_rows.append({"row": pos, "reason": f"trigger value {tv!r} is not a whole number"})
            continue
        child = next((c.text for c in m if _local(c.tag) in ("text", "msg")), None)
        text = _text(m.get("text") or m.get("message") or child)
        number = (m.get("identifier") or "").strip() or str(tv_int)
        severity = parse_int(m.get("severity") or "")
        if kind == "bit":
            if not 1 <= tv_int <= MAX_BIT + 1:
                res.bad_rows.append({"row": pos, "reason": f"bit trigger value {tv_int} is out of range 1-64"})
                continue
            a = AlarmDef(number=number[:MAX_NUMBER], text=text, tag=tag, bit=tv_int - 1, trigger="bit",
                         severity=severity, source_row=pos)
        else:
            a = AlarmDef(number=number[:MAX_NUMBER], text=text, tag=tag, bit=None, trigger="value",
                         trigger_value=str(tv_int), severity=severity, source_row=pos)
        _add(res, seen, a)
    return res


def _parse_ae(elems) -> AlarmMapResult:
    res = AlarmMapResult(format="factorytalk_ae")
    seen: set[str] = set()
    for pos, e in enumerate(elems, start=1):
        name = (e.get("Name") or e.get("name") or "").strip()
        if not name:
            res.bad_rows.append({"row": pos, "reason": "alarm without a name"})
            continue
        tag, bit = split_bit(_clean_tag(e.get("InputTag") or e.get("inputtag")) or "")
        kind = "digital" if _local(e.tag) == "digitalalarm" else "analog"
        _add(res, seen, AlarmDef(
            number=name[:MAX_NUMBER], text=_text(e.get("Message") or e.get("message") or name), tag=tag or None,
            bit=bit, trigger=kind, trigger_value=(e.get("Condition") or None) if kind == "digital" else None,
            severity=parse_int(e.get("Severity") or ""), source_row=pos))
    return res


def _tabular_format(keys: set[str]) -> str:
    if "readaddress" in keys or "content" in keys or "addresstype" in keys:
        return "weintek"
    if "bitaddress" in keys:
        return "proface"
    if "triggertag" in keys:
        return "wincc"
    return "generic"


def parse_tabular_alarm_list(data: bytes | str) -> AlarmMapResult:
    rows, _ = read_rows(to_bytes(data))
    idx, cols, keys = find_header(rows, _CONFIG_ALIASES, ("text", "tag"))
    fmt = _tabular_format(keys)
    res = AlarmMapResult(format=fmt)
    seen: set[str] = set()
    body = [(n, r) for n, r in enumerate(rows[idx + 1:], start=idx + 2) if any(c.strip() for c in r)]
    if len(body) > MAX_ALARMS:
        raise HmiParseError(f"more than {MAX_ALARMS} alarms in one file", details={"max_rows": MAX_ALARMS})

    def cell(row: list[str], name: str) -> str:
        p = cols.get(name)
        return row[p].strip() if p is not None and p < len(row) else ""

    for alarm_no, (line, row) in enumerate(body, start=1):
        number = cell(row, "number")
        if "number" not in cols:
            number = str(alarm_no)                        # Weintek / Pro-face: the row is the alarm number
        number = re.sub(r"\.0$", "", number)
        if not number:
            res.bad_rows.append({"row": line, "reason": "missing alarm number"})
            continue
        raw_tag = cell(row, "tag")
        if not raw_tag:
            res.bad_rows.append({"row": line, "reason": "missing trigger tag"})
            continue
        text = _text(cell(row, "text"))
        bit: Optional[int]
        if "bit" in cols and cell(row, "bit"):
            tag, bit = raw_tag, parse_int(cell(row, "bit"))
            if bit is None or not 0 <= bit <= MAX_BIT:
                res.bad_rows.append({"row": line, "reason": f"trigger bit {cell(row, 'bit')!r} is not 0-{MAX_BIT}"})
                continue
        else:
            tag, bit = split_bit(raw_tag)
        value = cell(row, "value")
        cond = norm(cell(row, "condition"))
        trigger, trigger_value = "bit", None
        if value and bit is None and cond not in ("", "bt:1", "bt:0", "bt1", "bt0", "on", "off"):
            trigger, trigger_value = "value", value
        sev = parse_int(cell(row, "severity"))
        _add(res, seen, AlarmDef(number=number[:MAX_NUMBER], text=text, tag=tag[:MAX_TAG], bit=bit,
                                 trigger=trigger, trigger_value=trigger_value, severity=sev, source_row=line))
    if not res.alarms and not res.bad_rows:
        raise HmiParseError("the alarm list has a header but no rows")
    return res


def detect_config_format(data: bytes | str, filename: Optional[str] = None) -> str:
    raw = to_bytes(data)
    head = raw[:4096].lstrip(b"\xef\xbb\xbf \t\r\n")
    if head.startswith(b"<") or (filename or "").lower().endswith(".xml"):
        root = _xml_root(raw)
        if any(_local(e.tag) in ("digitalalarm", "analogalarm") for e in root.iter()):
            return "factorytalk_ae"
        return "factorytalk_view"
    rows, _ = read_rows(raw)
    _, _, keys = find_header(rows, _CONFIG_ALIASES, ("text", "tag"))
    return _tabular_format(keys)


def parse_alarm_config(data: bytes | str, filename: Optional[str] = None) -> AlarmMapResult:
    """Any supported alarm configuration export, detected from its content (the file name is a hint)."""
    raw = to_bytes(data)
    if not raw.strip():
        raise HmiParseError("file is empty")
    head = raw[:4096].lstrip(b"\xef\xbb\xbf \t\r\n")
    if head.startswith(b"<") or (filename or "").lower().endswith(".xml"):
        return parse_factorytalk_alarm_xml(raw)
    return parse_tabular_alarm_list(raw)


__all__ = ["detect_config_format", "parse_alarm_config", "parse_factorytalk_alarm_xml", "parse_tabular_alarm_list"]
