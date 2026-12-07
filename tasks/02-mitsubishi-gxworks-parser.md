# 02 Mitsubishi GX Works parameter CSV parser

Goal: `parse_gxworks_csv(source) -> GXResult` for a module configuration / I/O assignment CSV
exported from GX Works2/GX Works3.

Own: `services/parser/src/parser/gxworks.py`, `services/parser/tests/test_gxworks.py`, `services/parser/tests/fixtures/gx_*`.

Requirements
- Exports vary: detect the header row (columns like Slot, Type/Module Type, Model Name, Points,
  Start XY) anywhere in the first 20 lines; tolerate UTF-8, UTF-8-BOM, Shift-JIS and cp1252; tab or comma.
- Map each row to `Device`: name (model + slot), catalog_number from Model Name (normalized),
  vendor="Mitsubishi Electric", slot, address = start XY (e.g. "X0000"), is_controller for CPU rows
  (model starting Q0/Q1/L0/L2/R0/R1/R04/R08/R16/R32/R120/FX5U or slot "CPU").
- Empty slots ("Empty", "-", blank model) are skipped, not errors. Unknown columns ignored.
- `GXResult`: devices, encoding_detected, warnings.
- Fixtures: one GX Works3 iQ-R style (R04CPU, RX40C7, RY40NT5P, RJ71EN71) and one GX Works2
  Q style in Shift-JIS with Japanese headers (スロット, 形名).
- Tests cover both fixtures, empty slots, BOM, header detection, garbage input -> `GXParseError`.
