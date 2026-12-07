# 09 L5X program logic: module dependency map

Goal: answer "what in the program depends on this module?" deterministically. This is the ground
truth the migration copilot and chat use; the LLM explains, this code decides.

Own: `services/parser/src/parser/l5x_logic.py`, `services/parser/tests/test_l5x_logic.py`,
`services/parser/tests/fixtures/logic_*.L5X`. Do not edit `l5x.py` or `__init__.py`.

Requirements
- `analyze_logic(source) -> LogicMap` (defusedxml; same inputs as parse_l5x).
- Extract: programs, routines (type RLL/ST/FBD/SFC), tasks and which programs they schedule,
  controller- and program-scoped tags (name, data type, alias-for), Add-On Instructions used.
- For RLL rungs and ST lines, find module I/O references: `Local:<slot>:I|O|C.<member>` and
  `<ModuleName>:I|O|C...`, including through alias tags. Record rung/line number and routine.
- `LogicMap.dependents_of(module_name) -> list[Reference]` and `modules_without_references()`
  (configured but unused cards are a finding).
- Also flag: MSG instructions (comm paths), GSV/SSV on module objects, produced/consumed tags.
- Synthetic fixture: extend the sample controller pattern with one MainProgram, two routines,
  rungs using Local:2:I.Data.0, Local:3:O.Data.5, an alias tag to the VFD, and one ST routine.
- Tests: dependents for each module, alias resolution, unused module detection, ST references,
  non-L5X rejection, entity expansion blocked.
