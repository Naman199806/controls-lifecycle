"""The size a machine starts at when it is put on the floor (brief 352), the best known first: its uploaded 3D model, its
data sheet, the same model placed on another line of the company, else the usual size for its kind, marked a guess.

A fixed rule. The usual sizes are the ones of ``rules.draft_layout`` (brief 343); there is no second table. A guess is
never a measurement and stays marked until a person sets or confirms it. ``width_mm`` runs along the line.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from .draft_layout import DraftMachine, size_for

SOURCE = "Racklore brief 352, machine size rule (tasks/352-machines-with-their-real-size.md)"
#: a person's own word for a size; the rule never gives these
PERSON = ("set", "confirmed")
SOURCES = ("model", "data_sheet", "same_model", "guess", *PERSON)
_MIN_MM, _MAX_MM = 100, 100_000


@dataclass(frozen=True)
class Model3D:
    size_mm: tuple[float, float, float]        # width, height, depth as the model file has it
    turn_deg: int = 0
    tip_x_deg: int = 0
    tip_z_deg: int = 0


@dataclass(frozen=True)
class Sheet:
    width_mm: Optional[int]
    depth_mm: Optional[int]
    height_mm: Optional[int]
    clear_mm: Optional[int]
    page: int
    quote: str


@dataclass(frozen=True)
class Sibling:
    """A machine of the same maker and model, drawn on another line with a size that is not a guess."""
    width_mm: float
    depth_mm: float
    height_mm: float
    machine_name: str
    line_name: str


@dataclass(frozen=True)
class StartSize:
    shape: str
    width_mm: int
    depth_mm: int
    height_mm: int
    source: str
    note: str
    clear_mm: Optional[int] = None              # the data sheet's service clearance, offered, never switched on by itself


def _on_the_floor(m: Model3D) -> Optional[tuple[int, int, int]]:
    """Width, depth and height as drawn: a tip changes which side stands up (about z first, then x), a quarter turn
    swaps the two that lie on the floor."""
    w, h, d = m.size_mm
    if m.tip_z_deg % 180:
        w, h = h, w
    if m.tip_x_deg % 180:
        h, d = d, h
    if m.turn_deg % 180:
        w, d = d, w
    if not all(_MIN_MM <= v <= _MAX_MM for v in (w, d, h)):
        return None                             # a model exported in the wrong unit is not a machine's size
    return round(w), round(d), round(h)


def start_size(machine: DraftMachine, *, model: Optional[Model3D] = None, sheet: Optional[Sheet] = None,
               sibling: Optional[Sibling] = None) -> StartSize:
    usual = size_for(machine)
    clear = sheet.clear_mm if sheet else None
    drawn = _on_the_floor(model) if model else None
    if drawn:
        return StartSize(usual.shape, *drawn, "model", "From its uploaded 3D model", clear)
    if sheet and sheet.width_mm and sheet.depth_mm:
        note = f"From its data sheet, page {sheet.page}"
        if not sheet.height_mm:
            note += " (height is the usual one)"
        return StartSize(usual.shape, sheet.width_mm, sheet.depth_mm, sheet.height_mm or usual.height_mm,
                         "data_sheet", note, clear)
    if sibling:
        return StartSize(usual.shape, round(sibling.width_mm), round(sibling.depth_mm),
                         round(sibling.height_mm) or usual.height_mm, "same_model",
                         f"Same model as {sibling.machine_name} on {sibling.line_name}"[:200], clear)
    return StartSize(usual.shape, usual.width_mm, usual.depth_mm, usual.height_mm, "guess", usual.source, clear)


__all__ = ["Model3D", "PERSON", "SOURCE", "SOURCES", "Sheet", "Sibling", "StartSize", "start_size"]
