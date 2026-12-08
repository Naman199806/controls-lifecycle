"""Synthetic OEM manuals with alarm / fault tables (brief 73). Every code, text and model is made up.

Shared by parser, ai, api, worker and e2e tests (imported by path). Built with ``manual_pdfs.build_pdf``.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from manual_pdfs import build_pdf  # noqa: E402

FAULT_COLS = (40, 100, 230, 380)          # code, meaning, cause, remedy (points)
FAULT_HEADER = ["Code", "Meaning", "Possible cause", "Remedy"]

# A servo press manual: cover, an alarm table that continues onto the next page (with a wrapped
# remedy line), a parts page (must not be read as faults) and a page of faults in running text.
SP200_FAULT_PAGES = [
    ["Model SP-200 Servo Press", "Alarm and fault reference", "Revision C, synthetic test document"],
    ["12 Alarm list",
     FAULT_HEADER,
     ["E-101", "Servo overcurrent", "Shorted motor cable", "Check motor cable insulation"],
     ["", "", "", "and connector X3."],
     ["E-102", "Encoder lost", "Loose encoder plug; noise", "Reseat encoder plug X5"],
     ["E-205", "Guard door open", "Door switch S12 open", "Close guard door; check S12"]],
    [FAULT_HEADER,
     ["E-310", "Low air pressure", "Supply below 5 bar", "Check regulator and filter"],
     ["E-411", "DC bus overvoltage", "Braking resistor open", "Replace resistor R-BR-750"],
     "All alarms are reset with the RESET key."],
    ["8 Recommended spare parts",
     "Item   Part No.   Description",
     "Use only original spare parts."],
    ["13 Warnings shown on the HMI",
     "W-07 Lubrication due: grease the ram guide every 500 hours.",
     "W-09 Light curtain muted: check muting sensors B21 and B22."],
]


def sp200_fault_manual() -> bytes:
    return build_pdf(SP200_FAULT_PAGES, cols=FAULT_COLS)
