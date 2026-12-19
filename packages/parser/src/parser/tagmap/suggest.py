"""Suggest which program tag plays which role on each machine (brief 281).

Fixed rules only (`rules.py`). Each candidate carries the evidence it came from: the name token, the tag comment,
the data type and, for Logix programs, the rung that sets, counts or interlocks it. Nothing here calls an LLM and
nothing talks to a controller: it reads an exported file. AI may later rank or explain the candidates a person
sees; it never adds one.

Inputs: Rockwell L5X (names, comments, UDT members, rung logic), Siemens AML with a PLC tag table, and Mitsubishi
GX device-comment CSV. Untrusted XML goes through defusedxml only.
"""
from __future__ import annotations

import csv
import io
import re
from pathlib import Path
from typing import Iterable, Optional, Sequence

from defusedxml import DefusedXmlException
from defusedxml import ElementTree as ET

from parser.core.errors import AppError
from parser.formats.logic_trace import LogicIndex, build_logic_index, refs_in, _split_ref
from parser.formats.rockwell_l5x import L5XParseError
from parser.tagmap.model import Candidate, Evidence, MachineSuggestion, MappingSuggestions, ROLES, TagRecord
from parser.tagmap.rules import BOOLS, RULES, joined, polarity_of, tokens

TOP_N = 5
MAX_BYTES = 64 * 1024 * 1024


class TagMapError(AppError, ValueError):
    code = "PARSER_TAGMAP_INVALID"


# ---- scoring one tag against one role -----------------------------------------------------------------

def score_tag(role: str, rec: TagRecord) -> Optional[Candidate]:
    """A Candidate when the tag fits the role by name/description/type alone, else None. Rung evidence is added later."""
    rule = RULES[role]
    dtype = (rec.data_type or "").upper()
    toks = tokens(rec.name)
    if not toks or any(t in rule.reject for t in toks):
        return None
    ev: list[Evidence] = []
    j = joined(rec.name)
    strong = next((w for w in rule.name_strong if w in j), None)
    weak = next((w for w in rule.name_weak if w in toks), None) if not strong else None
    if strong:
        ev.append(Evidence("name", f"name contains '{strong}'", f"tag {rec.path or rec.name}", 4))
    elif weak:
        ev.append(Evidence("name", f"name has the word '{weak}'", f"tag {rec.path or rec.name}", 2))
    desc = (rec.description or "").lower()
    dw = next((w for w in rule.desc_words if w in desc), None)
    if dw:
        ev.append(Evidence("description", f"comment says '{dw}': \"{(rec.description or '').strip()[:80]}\"",
                           f"comment on {rec.path or rec.name}", 3))
    if not ev:
        return None
    if dtype and dtype not in rule.types and not (rec.array and dtype in BOOLS and role == "fault_code"):
        return None
    if role == "fault_code" and dtype in BOOLS and not rec.array:
        return None
    if dtype in rule.types or dtype == "COUNTER":
        ev.append(Evidence("type", f"data type {dtype}", f"tag {rec.path or rec.name}", 1))
    if role == "fault_code" and rec.array and dtype in BOOLS:
        ev.append(Evidence("type", "an array of bits (one per fault)", f"tag {rec.path or rec.name}", 2))
    cand = Candidate(address=rec.address, tag=rec.path or rec.name, role=role, score=sum(e.weight for e in ev),
                     evidence=ev, data_type=rec.data_type)
    if role == "e_stop":
        cand.polarity = polarity_of(rec.name, rec.description)
        if cand.polarity is None:
            cand.notes.append("Check the wiring: is this true when the e-stop is pressed, or when the circuit is healthy?")
    return cand


# ---- logic evidence (L5X) -------------------------------------------------------------------------------

def _rung_text(rung) -> str:
    t = " ".join((rung.text or "").split())
    return t if len(t) <= 110 else t[:107] + "..."


def _logic_evidence(ix: LogicIndex, cand: Candidate, program: Optional[str]) -> None:
    _add_logic_evidence(ix, cand, program)
    cand.score = sum(e.weight for e in cand.evidence)


def _add_logic_evidence(ix: LogicIndex, cand: Candidate, program: Optional[str]) -> None:
    accesses = ix.cross_reference(cand.tag.split(".")[0] if cand.data_type == "COUNTER" else cand.tag, program)
    if not accesses:
        return
    role = cand.role
    reads = [a for a in accesses if a.role == "reads"]
    writes = [a for a in accesses if a.role in ("sets", "writes")]

    def ev(a, text: str, w: int) -> Evidence:
        c = f" -- \"{a.rung.comment}\"" if a.rung.comment else ""
        return Evidence("rung", f"{text}: {_rung_text(a.rung)}{c}", a.rung.citation, w)

    if role == "good_count":
        for a in accesses:
            if a.instruction in ("CTU", "CTUD") and a.role == "writes":
                cand.evidence.append(ev(a, "counts up (CTU)", 3))
                return
            if a.instruction == "ADD" and a.role == "writes" and _is_self_increment(a):
                cand.evidence.append(ev(a, "adds to itself (ADD)", 3))
                return
    elif role == "run_state":
        for a in reads:
            if a.instruction in ("CTU", "TON", "ONS") or (a.rung.kind == "rung" and any(
                    i.mnemonic in ("CTU", "ADD") for i in a.rung.instructions())):
                cand.evidence.append(ev(a, "gates a counter or timer", 2))
                break
        if writes:
            cand.evidence.append(ev(writes[0], "driven by logic", 1))
    elif role == "fault_code":
        codes = []
        for a in writes:
            if a.instruction == "MOV" and a.rung.kind == "rung":
                for i in a.rung.instructions():
                    if i.mnemonic == "MOV" and len(i.operands) == 2 and re.fullmatch(r"\d+", i.operands[0]):
                        codes.append(i.operands[0])
        if codes:
            cand.evidence.append(ev(next(a for a in writes if a.instruction == "MOV"),
                                    f"receives fault code {', '.join(sorted(set(codes), key=int)[:5])}", 3))
        elif writes:
            cand.evidence.append(ev(writes[0], "written by logic", 1))
    elif role == "cycle_complete":
        for a in writes:
            if a.rung.kind == "rung" and any(i.mnemonic in ("ONS", "OSR", "OSF") for i in a.rung.instructions()):
                cand.evidence.append(ev(a, "set through a one-shot (a pulse)", 3))
                return
        if writes:
            cand.evidence.append(ev(writes[0], "driven by logic", 1))
    elif role == "e_stop":
        if reads:
            n = len({a.rung.citation for a in reads})
            cand.evidence.append(ev(reads[0], f"interlocks {n} rung{'s' if n != 1 else ''}", 2 if n >= 3 else 1))
        info = ix.resolve(cand.tag, program)
        if info.address:
            cand.evidence.append(Evidence("rung", f"wired to input {info.address}"
                                          + (f" on {info.module}" if info.module else ""), f"alias of {cand.tag}", 1))
    cand.score = sum(e.weight for e in cand.evidence)


def _is_self_increment(a) -> bool:
    for i in a.rung.instructions():
        if i.mnemonic == "ADD" and len(i.operands) == 3 and i.operands[2] == i.operands[0] and i.operands[1] == "1":
            return True
        if i.mnemonic == "ADD" and len(i.operands) == 3 and i.operands[2] == i.operands[1] and i.operands[0] == "1":
            return True
    return False


# ---- reading the three formats -------------------------------------------------------------------------

def _udt_defs(root) -> dict[str, list[tuple[str, str, Optional[str], bool]]]:
    out: dict[str, list[tuple[str, str, Optional[str], bool]]] = {}
    for dt in root.findall("./Controller/DataTypes/DataType"):
        members = []
        for m in dt.findall("./Members/Member"):
            if m.get("Hidden", "false").lower() == "true":
                continue
            d = m.find("Description")
            desc = "".join(d.itertext()).strip() if d is not None else None
            members.append((m.get("Name", ""), m.get("DataType", ""), desc or None, m.get("Dimension", "0") not in ("0", "")))
        out[dt.get("Name", "")] = members
    return out


def _l5x_records(source, ix: LogicIndex) -> tuple[list[TagRecord], dict[str, str]]:
    """Tag records per program/machine, plus a note of which program each controller-scope tag belongs to."""
    from parser.formats.rockwell_logic import _load
    root = ET.fromstring(_load(source))
    udts = _udt_defs(root)
    refs_by_prog: dict[str, dict[str, int]] = {}
    for r in ix.rungs:
        d = refs_by_prog.setdefault(r.program, {})
        for ref in refs_in(r.text if r.kind == "rung" else (r.st_expr_text or "") + " " + (r.st_target or "")):
            base = _split_ref(ref)[0].casefold()
            d[base] = d.get(base, 0) + 1
    # rung operands live in the neutral text; refs_in on the whole rung text also yields instruction-free names
    progs = list(ix.program_tags)
    default_machine = progs[0] if len(progs) == 1 else ix.controller_name

    def machine_of(tag, scope: str) -> str:
        if scope != "controller":
            return scope
        best, n = None, 0
        for p in progs:
            c = refs_by_prog.get(p, {}).get(tag.name.casefold(), 0)
            if c > n:
                best, n = p, c
        return best or default_machine

    recs: list[TagRecord] = []
    for tag in ix.all_tags():
        if tag.tag_type == "Alias" and not tag.description:
            pass
        machine = machine_of(tag, tag.scope)
        prefix = "" if tag.scope == "controller" else f"Program:{tag.scope}."
        dtype = (tag.data_type or "").upper() or None
        array = bool(tag.dimensions and tag.dimensions not in ("0",))
        if tag.tag_type == "Alias" and tag.alias_for:
            target = ix.tag(_split_ref(tag.alias_for)[0], tag.scope if tag.scope != "controller" else None)
            dtype = dtype or ((target.data_type or "").upper() if target else None) or "BOOL"
        if tag.data_type in udts:
            for mname, mtype, mdesc, marr in udts[tag.data_type]:
                recs.append(TagRecord(f"{prefix}{tag.name}.{mname}", mname, mtype.upper(), mdesc or tag.description,
                                      machine, f"{tag.name}.{mname}", marr))
            continue
        if dtype == "COUNTER":
            recs.append(TagRecord(f"{prefix}{tag.name}.ACC", tag.name, "COUNTER", tag.description, machine,
                                  tag.name, False))
            continue
        recs.append(TagRecord(f"{prefix}{tag.name}", tag.name, dtype, tag.description, machine, tag.name, array))
    return recs, {}


def read_aml_tags(source: str | bytes | Path) -> tuple[str, list[TagRecord]]:
    """PLC tags in an AutomationML export: InternalElements with a DataType attribute (name, comment, address)."""
    raw = Path(source).read_bytes() if isinstance(source, Path) else source
    if isinstance(raw, str):
        raw = raw.encode("utf-8")
    try:
        root = ET.fromstring(raw.lstrip(b"\xef\xbb\xbf \r\n\t"))
    except (ET.ParseError, DefusedXmlException) as e:
        raise TagMapError(f"Not a readable AutomationML file: {e}") from e

    def attrs(el) -> dict[str, str]:
        out = {}
        for a in el.findall("Attribute"):
            v = a.find("Value")
            out[(a.get("Name") or "").lower()] = (v.text or "").strip() if v is not None and v.text else ""
        return out

    recs: list[TagRecord] = []
    project = root.get("FileName") or "AML project"

    def walk(el, machine: str, depth: int) -> None:
        if depth > 60:
            return
        for ie in el.findall("InternalElement"):
            a = attrs(ie)
            name = ie.get("Name", "")
            dtype = a.get("datatype") or a.get("data type")
            if dtype and name:
                addr = a.get("logicaladdress") or a.get("address") or name
                recs.append(TagRecord(addr, name, dtype.upper(), a.get("comment") or a.get("description") or None,
                                      machine, name, a.get("arraysize", "") not in ("", "0")))
            else:
                walk(ie, name if a.get("type") in ("Machine", "Station", "Program") or not machine else machine, depth + 1)
                continue
    for h in root.findall("InstanceHierarchy"):
        project = h.get("Name") or project
        walk(h, "", 0)
    return project, recs


_GX_DEVICE = re.compile(r"^([A-Za-z]{1,2})(\w+)$")
_GX_BOOL = {"M", "X", "Y", "B", "L", "F", "S", "SM", "SB", "V"}


def read_gx_comments(text: str, *, project: str = "GX project") -> list[TagRecord]:
    """GX Works device-comment CSV (Device, Comment). The comment is the only name a device has."""
    recs: list[TagRecord] = []
    for row in csv.reader(io.StringIO(text.lstrip("\ufeff"))):
        if len(row) < 2:
            continue
        dev, comment = row[0].strip().strip('"'), row[1].strip()
        m = _GX_DEVICE.match(dev)
        if not m or not comment:
            continue
        prefix = m.group(1).upper()
        dtype = "BOOL" if prefix in _GX_BOOL else "COUNTER" if prefix in ("C", "CN") else "WORD"
        recs.append(TagRecord(dev.upper(), comment, dtype, comment, project, comment, False))
    return recs


# ---- the suggestion -------------------------------------------------------------------------------------

def match_machine(program: str, machines: Sequence[dict]) -> Optional[dict]:
    """The installed-base machine whose name shares the most words with the program name (at least half)."""
    pt = set(tokens(program)) - {"program", "main", "mainprogram", "plc", "line", "cell"}
    best, best_s = None, 0.0
    for m in machines:
        mt = set(tokens(str(m.get("name", "")))) - {"line", "cell"}
        if not pt or not mt:
            continue
        s = len(pt & mt) / min(len(pt), len(mt))
        if s > best_s and s >= 0.5:
            best, best_s = m, s
    return best


def _rank(cands: list[Candidate]) -> list[Candidate]:
    cands.sort(key=lambda c: (-c.score, c.address))
    if len(cands) > 1 and cands[0].score - cands[1].score <= 1:
        cands[0].notes.append(f"Close call with {cands[1].tag}: check which one the machine really uses.")
    return cands[:TOP_N]


def suggest_from_tags(records: Iterable[TagRecord], *, source: str = "", index: Optional[LogicIndex] = None,
                      machines: Sequence[dict] = ()) -> MappingSuggestions:
    by_machine: dict[str, list[TagRecord]] = {}
    for r in records:
        by_machine.setdefault(r.machine, []).append(r)
    out = MappingSuggestions(source=source)
    for machine, recs in by_machine.items():
        found: dict[str, list[Candidate]] = {r: [] for r in ROLES}
        for rec in recs:
            for role in ROLES:
                c = score_tag(role, rec)
                if c is None:
                    continue
                if index is not None:
                    _logic_evidence(index, c, machine if machine in index.program_tags else None)
                if c.score >= RULES[role].min_score:
                    found[role].append(c)
        # one tag, one role: keep it where it scores highest (ties go to the earlier role in ROLES)
        taken: dict[str, tuple[int, str]] = {}
        for role in ROLES:
            for c in found[role]:
                cur = taken.get(c.address)
                if cur is None or c.score > cur[0]:
                    taken[c.address] = (c.score, role)
        roles = {role: _rank([c for c in found[role] if taken[c.address][1] == role]) for role in ROLES}
        roles = {k: v for k, v in roles.items() if v}
        m = match_machine(machine, machines) if machines else None
        out.machines.append(MachineSuggestion(machine, str(m["id"]) if m else None,
                                              str(m["name"]) if m else None, roles))
    out.machines.sort(key=lambda m: m.machine.casefold())
    for ms in out.machines:
        missing = [r for r in ROLES if r not in ms.roles]
        if missing and ms.roles:
            out.warnings.append(f"{ms.machine}: no candidate for {', '.join(missing)}. Map those by hand.")
    return out


def suggest_mappings(source: str | bytes | Path, *, machines: Sequence[dict] = (),
                     fmt: Optional[str] = None, name: str = "") -> MappingSuggestions:
    """Suggest role mappings from an L5X, AML or GX device-comment export. `machines` is the installed base
    ([{id, name}]); programs whose names match one are tied to it."""
    if isinstance(source, Path):
        if source.stat().st_size > MAX_BYTES:
            raise TagMapError("File is too large to map")
        data: str | bytes = source.read_bytes()
    else:
        data = source
    head = (data[:2000].decode("utf-8", "ignore") if isinstance(data, bytes) else data[:2000]).lstrip("\ufeff \r\n\t")
    fmt = fmt or ("l5x" if "RSLogix5000Content" in head else "aml" if "CAEXFile" in head else "gx")
    if fmt == "l5x":
        try:
            ix = build_logic_index(data)
            recs, _ = _l5x_records(data, ix)
        except L5XParseError as e:
            raise TagMapError(str(e)) from e
        s = suggest_from_tags(recs, source=ix.controller_name, index=ix, machines=machines)
        s.warnings.extend(ix.warnings[:20])
        return s
    if fmt == "aml":
        project, recs = read_aml_tags(data if isinstance(data, bytes) else data)
        s = suggest_from_tags(recs, source=project, machines=machines)
        if not recs:
            s.warnings.append("This AutomationML file has no PLC tag table. Export the tags from TIA Portal too.")
        return s
    if fmt == "gx":
        text = data.decode("utf-8", "ignore") if isinstance(data, bytes) else data
        recs = read_gx_comments(text, project=name or "GX project")
        s = suggest_from_tags(recs, source=name or "GX project", machines=machines)
        if not recs:
            s.warnings.append("No device comments found. Export the device comments (Device, Comment) from GX Works.")
        return s
    raise TagMapError(f"Unknown format {fmt!r}")
