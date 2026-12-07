# 03 Storeroom inventory CSV importer and installed-base matcher

Goal: plants already keep parts lists (Excel/SQL/Power BI exports). Import them and match stock to
installed devices.

Own: `services/parser/src/parser/storeroom.py`, `services/parser/tests/test_storeroom.py`, `services/parser/tests/fixtures/storeroom_*`.

Requirements
- `import_storeroom_csv(source, column_map=None) -> StoreroomResult` with `StoreroomItem`
  (catalog_number normalized + raw, series, description, manufacturer, qty_on_hand:int,
  bin_location, min_qty, unit_cost: Decimal|None).
- Auto-detect columns by common header aliases (Part Number/Catalog #/Mfr Part No; Qty/On Hand/
  QOH; Bin/Location; Description; Manufacturer/Mfr; Min; Unit Cost/Price). `column_map` overrides.
- Bad rows go to `rejected` with a reason; never crash on one bad row.
- `match_installed_base(devices, items) -> list[Match]`: deterministic. Exact normalized catalog
  number = "exact"; same base, different series = "series_mismatch" (flag, never treat as a spare);
  no stock = "no_spare". Output per device: match type, qty available, bins.
- No fuzzy/LLM matching. Tests include the sample L5X devices (`parse_l5x` fixture) against a
  synthetic storeroom with an exact match, a series mismatch (1756-ENBT/A vs /B stock) and a miss.
