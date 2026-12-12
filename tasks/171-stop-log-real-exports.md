# 171 Import the stop logs plants really have

Why: every pilot starts with the plant's stop log, and the first file decides whether the pilot starts on day 1 or day 5. Plants export it from an MES, a downtime tracker or a supervisor's spreadsheet, each shaped differently.

Own: the stop-log import path (`packages/rules/src/rules/table_mapping.py` stop columns and its tests, the web import preview for stops under `apps/web/features/kpis/` or wherever the stop import card lives), synthetic fixtures under `tests/fixtures/stoplogs/` (your own names; never customer files).

Tests first, one synthetic fixture each, then make them import with a clear preview:
1. Duration given as seconds, as `hh:mm:ss`, as decimal minutes or hours (header says which); end time missing but duration given.
2. Excel serial dates and times, dates split across a Date and a Time column, day-first dates (`13/11/2026`), 12-hour clock.
3. One row per stop vs. one row per state change (Running / Stopped / Running): pair the changes into stops.
4. Reason codes in one column and reason text in another; machine named by code or by name.
5. Shift or crew columns are kept as context and never as people's names; a column that looks like a person's name triggers the "remove personal data" warning in the preview.
6. The preview lists every row it left out and why (no end, negative duration, duplicate), and never drops a row silently.

Done means: `pytest packages/rules`, web tests, tsc, lint, and the import browser spec pass. Normal PR. Report under 200 words.
