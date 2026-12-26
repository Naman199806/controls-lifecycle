"""SAMPLE manuals, line main notes, fixes and work orders for the search evals (brief 355). Every machine, code,
part number and person here is made up. Nothing in this file imports the search, so a question set can be written
against it without seeing how matching works."""
from __future__ import annotations

from ai.features.troubleshoot.tools import (
    FaultCodeEntry, LineSource, MachineContext, ManualPage, WorkOrderInfo,
)


def _page(doc: str, title: str, n: int, text: str) -> ManualPage:
    return ManualPage(doc, title, n, tuple(text.strip("\n").split("\n")))


CP = ("d-cp40", "SAMPLE CP-40 capper manual")
PK = ("d-pk7", "SAMPLE PK-7 case packer manual")

_CP_PAGES = {
    3: """
3 Clamping station
Clamp does not close
Check that supply air is at least 5.5 bar at the clamp regulator R-2.
Inspect the clamp pads for wear and replace pad set CP40-PAD-2 if the grooves are gone.
Clean the guide rods; dried syrup makes the clamp stick halfway.
""",
    4: """
4 Capping heads
Caps are loose or under-torqued
Set of the magnetic clutch drifts when the head is warm. Verify torque with the torque tester.
Replace the clutch spring CP40-SPR-7 when torque varies by more than 0.2 Nm between heads.
Cross-threaded caps
Align the capping head over the bottle neck; a bent spindle makes caps go on crooked.
""",
    5: """
5 Infeed conveyor
Bottles fall over at the infeed
Lower the guide rails to hold the bottle below the shoulder.
Reduce infeed speed until the starwheel picks up every bottle.
Bottles jam at the starwheel
Remove broken glass and check the starwheel timing mark against the pointer.
The belt slips on the drive pulley
Tension the belt with the take-up screws; 3 mm deflection at mid span.
""",
    6: """
6 Cap feeder
Cap sorter bowl runs empty
Refill the hopper and clean the photoeye PE-31 that starts the elevator.
Caps arrive upside down
Adjust the selector plate so only open-side-down caps pass.
""",
    7: """
7 Vibration and noise
Excessive vibration of the turret
Check that the machine feet are level and locked.
A worn turret bearing 6208-2RS causes rumbling that grows with speed.
""",
    8: """
8 Maintenance schedule
Grease the turret gear every 250 hours with food grade grease G-220.
Change the gearbox oil once a year; capacity 1.2 litres.
Drain the air filter bowl daily.
""",
    9: """
9 Alarm list
C-101  Air pressure low  Supply below 5 bar  Check compressor and regulator
C-102  Cap chute empty  No caps at the escapement  Refill the hopper
C-205  Guard door open  Door switch S4 open  Close the guard door
C-310  Turret drive overload  Jam or seized bearing  Clear the jam and reset the overload
""",
}

_PK_PAGES = {
    2: """
2 Vacuum gripper
Cartons drop during transfer
Check the suction cups PK7-CUP-40 for cracks and replace hardened cups.
Clean the vacuum filter; cardboard dust lowers the vacuum level.
Vacuum must reach -0.6 bar within 0.3 seconds.
""",
    3: """
3 Case erector
Cases are not squared
Set the squaring arms so the flaps meet at ninety degrees.
Blanks stick together in the magazine
Fan the stack before loading and keep blanks dry.
""",
    4: """
4 Glue system
Flaps open after sealing
Check glue temperature: 165 C for adhesive HM-44.
A blocked nozzle gives a thin or missing glue line; clean nozzle tip N-8.
Compression time must be at least 1.5 seconds.
""",
    5: """
5 Pusher and drive
Pusher stops mid stroke
Look for product caught under the pusher plate.
The timing belt PK7-BLT-900 jumps teeth when loose; check tension monthly.
Motor overheats
Clean the fan cover of motor M2 and check for a dragging brake.
""",
    6: """
6 Sensors
No case detected at the loading position
Clean the lens of photoeye PE-12 and realign the reflector.
The proximity switch 871TM-N5 must sit 2 mm from the flag.
""",
    7: """
7 Alarm list
P-014  Vacuum not reached  Leaking cup or blocked filter  Replace cups and clean filter
P-020  Glue temperature low  Heater or thermocouple fault  Check heater fuse F6
P-031  Pusher overtravel  Home sensor missed  Re-home the pusher
""",
}


def _faults(doc: str, title: str, page: int, lines: tuple[str, ...]) -> list[FaultCodeEntry]:
    out = []
    for ln in lines[1:]:
        code, meaning, cause, remedy = ln.split("  ")
        out.append(FaultCodeEntry(f"f-{code}", code, meaning, (cause,), remedy, doc, title, page, ln))
    return out


def context() -> MachineContext:
    """One machine context holding both sample manuals, as a small packaging cell would."""
    pages = [_page(*CP, n, t) for n, t in _CP_PAGES.items()] + [_page(*PK, n, t) for n, t in _PK_PAGES.items()]
    faults = (_faults(*CP, 9, pages[len(_CP_PAGES) - 1].lines)
              + _faults(*PK, 7, pages[-1].lines))
    sources = [
        LineSource("line main", "lm-washdown", "After washdown",
                   "Dry the capper photoeyes after washdown. Water drops on PE-31 give a false cap chute empty."),
        LineSource("line main", "lm-startup", "Cold start on Mondays",
                   "Run the glue system twenty minutes before the first case; cold glue lets flaps open."),
        LineSource("line main", "lm-labels", "Label roll changes",
                   "Splice the new label roll on the red mark so the print stays centred."),
        LineSource("line main", "lm-es-aceite", "Fugas de aceite",
                   "Si hay una fuga de aceite bajo la caja de engranajes, cambie el retén y avise al supervisor."),
        LineSource("draft", "dr-height", "Bottle height changeover",
                   "For the tall bottle, raise the capping turret to mark 7 before starting."),
    ]
    orders = [
        WorkOrderInfo("WO-2001", "2026-02-10", "2026-02-10",
                      "Capper head 3 leaking oil from the lower seal, replaced seal kit CP40-SK-1", None, 90),
        WorkOrderInfo("WO-2014", "2026-04-02", "2026-04-02",
                      "Case packer squealing noise from pusher, bearing seized, replaced bearing 6004-ZZ", None, 120),
        WorkOrderInfo("WO-2033", "2026-05-18", "2026-05-18",
                      "P-014 vacuum fault, cracked suction cup on gripper, swapped cups", "P-014", 25),
        WorkOrderInfo("WO-2047", "2026-07-22", "2026-07-22",
                      "Label wrinkles on bottles, set peel plate angle and cleaned roller", None, 40),
        WorkOrderInfo("WO-2060", "2026-09-03", "2026-09-03",
                      "Conveyor motor tripping breaker, loose terminal in junction box JB-2", None, 75),
    ]
    return MachineContext("m-sample", "SAMPLE packaging cell", "Sample OEM", "CP-40 / PK-7", "packaging",
                          fault_codes=faults, manual_pages=pages, work_orders=orders, line_sources=sources)
