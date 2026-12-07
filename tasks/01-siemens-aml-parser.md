# 01 Siemens AML (AutomationML / CAEX) parser

Goal: `parse_aml(source) -> AMLResult` turning a TIA Portal "Export CAx data" .aml file into the
same `Device` list the L5X parser produces.

Own: `services/parser/src/parser/aml.py`, `services/parser/tests/test_aml.py`, `services/parser/tests/fixtures/*.aml`.

Requirements
- `defusedxml`; accept path, str or bytes; raise `AMLParseError(ValueError)` on non-CAEX input.
- Walk `InstanceHierarchy` -> `InternalElement` recursively. A device is an element carrying an
  order number attribute (TIA exports use `OrderNumber`; also accept `TypeIdentifier` values like
  `OrderNumber:6ES7 515-2AM01-0AB0`). Firmware from `FirmwareVersion` (e.g. `V2.9`).
- Map: name, catalog_number (normalized, keep raw), vendor="Siemens", firmware, parent (nearest
  ancestor device or rack), slot (`PositionNumber` attribute when present), address (IP from
  `NetworkAddress`/`IPAddress` attributes or a `Communication` child), is_controller for CPUs
  (order numbers starting `6ES7 5`/`6ES7 3`/`6ES7 4` with "CPU" in name or role class, or `6ES7 51x`).
- `AMLResult`: project_name, devices, warnings (unknown structures append a warning, never crash).
- Build a synthetic fixture: S7-1500 CPU 1515-2 PN in rack slot 1, a DI 32x24VDC module slot 2,
  a DQ module slot 3, an ET 200SP interface on PROFINET at 192.168.0.20 with one IO module.
- Tests: device count, CPU detection, slot/firmware/IP, parent links, bytes input, non-CAEX
  rejection, entity-expansion blocked, unknown element produces a warning.
