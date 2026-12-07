# 43 Parser robustness against real-world files

Own: `packages/parser/tests/robustness/**`, `packages/parser/tests/fixtures/robust_*` (synthetic only), and fixes in
`packages/parser/src/parser/formats/*.py` ONLY for failures you prove with a test.

- L5X variants: Studio 5000 v20 through v36 schema differences (SoftwareRevision attrs, Module/Ports layouts), GuardLogix
  safety controllers and safety I/O (1756-L7xS, 1734-IB8S), CompactLogix with embedded I/O (5069, 1769-L3x), Flex/Point
  I/O adapters with child modules, modules with no CatalogNumber (generic Ethernet), duplicate names across chassis,
  very large exports (generate a 5,000-module synthetic file; must parse in < 5 s and < 300 MB RAM).
- AML: TIA V15-V19 exports, distributed I/O under multiple PROFINET IO systems, missing FirmwareVersion, Unicode names.
- GX: Works2/3 CSVs with extra blank columns, quoted fields with commas, Shift-JIS with half-width katakana.
- Malformed input never raises anything but the format's ParseError (fuzz with hypothesis: truncated files, random
  bytes, deeply nested XML within limits). Add a property test that every Device has normalized catalog numbers.
- Report: `docs/parser-coverage.md` table of variants covered and known gaps.
