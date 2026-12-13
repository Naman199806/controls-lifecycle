# 187 One place to bring data in, and see if it is fresh

Why: imports live in several places (Add data, Import, Upload, Onboard, table import, watched folders). A pilot team cannot tell what is in, what is stale and what failed.

Own: `app/add-data/**`, `app/import/**`, `app/upload/**`, `features/ingest/**`, `features/table-import/**` (web views only), `features/connections/**` status views, browser specs under your own names. Keep old URLs working (redirect to the hub).

1. One "Data" hub: a row per source (stop log, work orders, asset list, PLC exports, storeroom, manuals, live connections, watched folders): last import, rows in, rows skipped (link to why), how fresh (green under 24 h, amber under 7 days, red older), and one action (Import, Re-import, Fix).
2. Import history per source: who, when, file name, result; re-open a past preview.
3. Errors in plain words with the fix ("Column 'End' missing: map 'Stop end' or give a duration"); never a stack trace.
4. Freshness feeds the inbox (brief 182): a source going red creates one item.
5. Tests first: specs for the hub rows, a failed import's explanation, a redirect from an old URL.

Done means: web tests, tsc, lint, your specs and the import specs pass, one file at a time with `--workers=1`. Normal PR. Report under 200 words.
