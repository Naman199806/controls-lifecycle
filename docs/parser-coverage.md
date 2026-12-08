# Parser coverage

What real-world file variants the parsers are tested against, and what they still do not handle.
All fixtures are synthetic (`packages/parser/tests/fixtures/robust_*`, or built in the tests by
`packages/parser/tests/robustness/robust_builders.py`). No customer files.

Tests: `packages/parser/tests/robustness/`. Run with `pytest packages/parser`.

## Rockwell L5X (`parse_l5x`)

| Variant | Covered by | Result |
|---|---|---|
| Studio 5000 v20, v24, v28, v30-v36 (`SoftwareRevision`, `MajorRev/MinorRev`) | `test_software_revisions_v20_to_v36` | Parsed; firmware shown as `33.011` |
| Missing `SoftwareRevision` / `MinorRev` | `test_missing_software_revision_and_minor_rev` | `None` / major only |
| v36 controller extras (`RedundancyInfo`, `Security`, `SafetyInfo`, CDATA `Description`, dual-IP ports) | `robust_l5x_v36_compactlogix.L5X` | Ignored safely; last downstream Ethernet port is the address |
| GuardLogix 1756-L7xS + 1756-LSP partner | `robust_l5x_v20_guardlogix.L5X` | Controller and partner (slot 1) |
| Safety I/O 1734-IB8S / OB8S under a 1734-AENTR (POINT) | same | Parent = adapter, slot = PointBus position |
| CompactLogix 5380 (5069-L3xxER) with 5069 bus I/O | `robust_l5x_v36_compactlogix.L5X` | Slots from `Compact` upstream ports |
| CompactLogix 1769-L3xER with embedded I/O | `robust_l5x_v28_compact_flex.L5X` | Embedded module kept (catalog `EMBEDDEDIQ16`) |
| Flex I/O 1794-AENT adapters with child modules | same | Parent = adapter, slot from `Flex` port |
| Same module name under two chassis | same | Two devices, told apart by `parent` |
| Generic Ethernet module (`ETHERNET-MODULE`) | v36 fixture | Device with its IP |
| Module with no / whitespace-only `CatalogNumber` | v36 fixture | Skipped with a warning (was: empty-catalog Device) |
| Third-party vendor id | `test_third_party_vendor_is_kept_as_vendor_id` | `vendor:<id>` |
| Unicode digits in `Major`/`Minor`/slot (`²`, `١`) | `test_odd_revision_numbers_never_crash` | No crash (was: `ValueError`) |
| Text with BOM or leading blank lines | `test_text_source_with_bom_and_leading_whitespace` | Parsed (was: `OSError`) |
| Missing file, NUL in path, entity declarations | `test_unreadable_or_unsafe_sources_raise_l5x_parse_error` | `L5XParseError` (was: `OSError`/`ValueError`/`EntitiesForbidden`) |
| 5,000 modules, ~4 KB config tag data each (20 MiB) | `test_robust_scale.py` | ~0.4 s, ~80 MiB peak (budget 5 s / 300 MB) |

## Siemens AML (`parse_aml`)

| Variant | Covered by | Result |
|---|---|---|
| TIA V15 / V15.1 / V16 (CAEX 2.15, no namespace) | `test_tia_v15_to_v19_schema_layouts` | Parsed |
| TIA V17 / V18 / V19 (CAEX 3.0, default namespace) | same, `robust_aml_v19_multi_iosystem.aml` | Parsed |
| CPU with two PROFINET interfaces, ET 200SP on two IO systems | `test_distributed_io_under_two_profinet_io_systems` | Each IM gets its own IP; subnets / IO systems are not devices |
| Missing or empty `FirmwareVersion` | `test_missing_or_empty_firmware_is_none_or_from_type_identifier` | `None`, or from `TypeIdentifier` |
| Unicode names (German, Japanese) from path, bytes, text | `test_unicode_names_survive_bytes_text_and_path_sources` | Preserved |
| UTF-16 encoded export | `test_utf16_encoded_export` | Parsed |
| Text with BOM or leading blank lines | `test_text_source_with_bom_and_leading_whitespace` | Parsed (was: `OSError`) |
| `InternalElement` nesting up to 200 levels | `test_deep_but_reasonable_nesting_parses` | Parsed |
| Nesting deeper than `MAX_DEPTH` (200) | `test_nesting_beyond_limit_raises_parse_error_not_recursion_error` | `AMLParseError` (was: `RecursionError`) |
| NUL in path | `test_unreadable_or_unsafe_sources_raise_aml_parse_error` | `AMLParseError` (was: `ValueError`) |

## Mitsubishi GX Works CSV (`parse_gxworks_csv`)

| Variant | Covered by | Result |
|---|---|---|
| GX Works2 export with extra blank columns, `0(*-0)` slots, `64Points` | `robust_gx_works2_blank_columns.csv` | Parsed |
| GX Works3 fully quoted, commas / doubled quotes / newlines in fields | `robust_gx_works3_quoted.csv` | Parsed |
| Shift-JIS with half-width katakana headers (`ｽﾛｯﾄ`, `ﾀｲﾌﾟ`) | `robust_gx_sjis_halfwidth_kana.csv` | Parsed (was: slot and type columns not found) |
| Full-width header / slot / address (`先頭ＸＹ`, `０`) | `test_full_width_header_and_slot_digits` | Parsed (was: no address) |
| Intelligent modules (`Intelli.`, `Intelligent`) | Works2 / Works3 fixtures | Start address kept as-is (was: wrongly prefixed `X`) |
| Tab-delimited with quoted commas | `test_tab_delimited_export_with_quoted_commas` | Parsed |
| Unterminated quote past csv's field limit, NUL in path | `test_unreadable_sources_raise_gx_parse_error` | `GXParseError` (was: `csv.Error` / `ValueError`) |

## Robots: FANUC, ABB and alarm logs (`parser.robots`, brief 74)

Text exports only, uploaded through `POST /machines/{id}/ingest`. Nothing connects to a robot.
Tests: `packages/parser/tests/robots/`. Fixtures: `packages/parser/tests/fixtures/robot_*` (synthetic).

| File | Extension / detection | What is read | Output |
|---|---|---|---|
| FANUC program (ASCII export) | `.ls` (`/PROG` header) | Program name, `/ATTR` COMMENT, `!` comments, numbered `/MN` lines, J/L/C/A motion count (continuation lines counted once), `CALL`/`RUN` targets, DI/DO/RI/RO/GI/GO/AI/AO/UI/UO/SI/SO/WI/WO with inline comments and direction, `UFRAME_NUM`/`UTOOL_NUM` | `RobotProgramSummary`, no devices |
| FANUC controller summary | `.dg` (SUMMARY.DG / VERSION.DG style `Key: value` lines) | Controller, robot model, software version, robot name, F number, I/O boards | Controller `Device` (`is_controller`, firmware = software version) + one `Device` per I/O board, vendor "FANUC" |
| ABB RAPID module | `.mod`, `.modx`, `.sys` (`MODULE` header) | PROC / FUNC / TRAP routines, calls (statements that are not RAPID instructions or keywords), I/O from SetDO/Set/Reset/PulseDO/WaitDI/SetGO/... and DInput()/DOutput()/..., `tooldata` and `wobjdata` declarations | `RobotProgramSummary`, no devices |
| ABB system summary | `.xml` (defusedxml) | `Controller(Name, ControllerType, SerialNumber)`, `RobotWare(Version)`, `Robot(Type)`, `IODevice(Name, Product)` (attributes or element text) | Controller `Device` + I/O devices, vendor "ABB" |
| Robot alarm log | `.csv` whose header has a code + time (+ text or severity) column | Code, text, time (ISO, `Y/m/d`, `d.m.Y`, `d-Mon-y`, `m/d/Y`; or separate Date + Time), severity | `alarms` JSON on the document, newest first, with counts and top codes |

Storage: the parsed summary is saved as `document.metadata` and the document is attached to the machine
(`document.machine_id`, migration 0018). Alarm logs are stored the same way (a JSON doc attached to the
machine) rather than as work orders: they are events, not maintenance actions, and troubleshooting/KPIs
can read `metadata.alarms` directly.

Alarm severity is a fixed keyword map (no AI): FANUC SYSTEM/ABORT/SERVO/STOP/PAUSE and ABB "Error" are
`fault`; FANUC WARN and ABB "Warning" are `warning`; ABB "Information" is `info`; anything else `unknown`.
Times without a zone are read as UTC (warning on the upload).

| Variant | Covered by | Result |
|---|---|---|
| CRLF line endings, text or bytes | `test_ls_accepts_text_and_crlf` | Parsed |
| Missing `/END` (truncated export) | `test_ls_missing_end_warns_but_parses` | Parsed with a warning |
| Compiled `.TP`, NUL bytes, empty, plain text | `test_ls_rejects_*` | `RobotParseError` (`PARSER_ROBOT_INVALID`) |
| Summary with no controller model | `test_summary_without_model_has_no_controller_device` | Facts kept, no controller device, warning |
| RAPID `IF ... THEN` blocks, optional args (`\MaxTime:=3`), `PulseDO\PLength` | `test_module_io_tools_and_work_objects` | Signals found |
| RAPID comments (`! SetDO ...`) and module-level data | `test_sys_module_and_comment_lines_ignored` | Ignored |
| XML entity declarations, other XML | `test_system_summary_rejects_*` | `RobotParseError` |
| FANUC alarm history (comma, `Date/Time`, SERVO/STOP/WARN) | `robot_alarms_fanuc.csv` | Parsed; unreadable times reported as bad rows |
| ABB event log (semicolon, `Date` + `Time`, `d.m.Y`) | `robot_alarms_abb.csv` | Parsed |
| GX Works CSV uploaded as `.csv` | `test_detection` | Still routed to the GX parser |
| Over 5 MB text or 20,000 alarm rows | `test_too_large`, `test_row_limit` | `RobotParseError` with `details.limit` |
| Random bytes / token soup for every extension | `test_garbage_only_raises_typed_error` (hypothesis) | Only `RobotParseError` escapes |

## Malformed input (all three formats)

- `test_robust_fuzz.py` (always runs, fixed seed): truncated, byte-flipped and span-deleted copies of every
  fixture; random bytes; hostile payloads (entity bombs, external DTDs, UTF-16 BOMs, unterminated quotes);
  10,000-deep XML. Only the format's own `ParseError` may escape.
- `test_robust_hypothesis.py` (runs when `hypothesis` is installed): the same properties with generated
  input, plus "every `Device` has a non-empty catalog number equal to
  `normalize_catalog_number(raw_catalog_number)`" for generated L5X, AML and GX files.

## Known gaps

- **Generic modules without a catalog number** are skipped (warning only). They exist on the network but
  never reach the installed base.
- **Third-party vendors in L5X** come out as `vendor:<id>`, not a full vendor name.
- **Full-width model names in GX** (`ＲＸ４０Ｃ７`) are not folded, so they will not match a catalog entry.
  Headers, slots and addresses are folded (NFKC); the model is kept as written.
- **Whole-file memory**: L5X and AML are parsed into a full tree, not streamed. Fine at 20 MiB / 5,000
  modules; a 500 MB export would need `iterparse`.
- **Windows device names** (`CON`, `NUL`) given as a *path string* are opened like files. Callers should
  pass bytes or `Path` objects for uploaded content (the API already passes bytes).
- **L5X schema differences are modeled, not sampled**: the v20-v36 fixtures are synthetic, built from
  documented attributes. A real export from each major version would make this table stronger.
- **AML subnet membership** is not recorded: a device's IO system is not in `Device`, only its IP.
- **hypothesis is not a parser dependency yet**, so CI skips `test_robust_hypothesis.py` until it is added
  (see the PR's integration notes). The seeded fuzz in `test_robust_fuzz.py` always runs.
- **Robots: one file per upload.** A FANUC/ABB backup folder is many files; each program, summary or
  alarm log is uploaded on its own. Zipped backups and binary formats (`.TP`, `.VR`, image backups) are not read.
- **Robots: summary formats are synthetic.** The `.dg` key names and the ABB system XML shape are modeled
  on documented fields, not sampled from real controllers. A real SUMMARY.DG and a RobotStudio backup
  would make these stronger. I/O signals are read from the programs; ABB `EIO.cfg` is not parsed yet.
- **Robots: indirect I/O** (`DO[R[1]]`, RAPID signals held in variables, `CallByVar`, late binding `%"x"%`)
  is not resolved.
