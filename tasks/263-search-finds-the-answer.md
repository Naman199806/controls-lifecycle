# 263 Search finds the answer

Why: engineers search by fault code, part number, a half-remembered phrase from the line book, or a typo.

Own: `features/search/rank.ts`, `load.ts` and the search API.

1. **Index:** fault codes and their fix history, part and catalog numbers (with `normalize_catalog_number`), line book text, SOP titles, tickets, work orders, people (name and role only) and machines.
2. **Typo tolerant:** small edit distance, abbreviations and synonyms ('VFD' and 'drive'; 'E-stop' and 'estop').
3. **Answer cards:** a fault code shows its last 3 fixes and the line book page; a part number shows stock, where it's used and alternates (cited rules only).
4. **Access:** results filtered by `can_see`; tests prove no leaks across plants or departments.
5. **Recent and pinned searches.**
6. **Tests:** ranking and fuzzy unit tests, leak tests, spec `specs/search-answers.spec.ts`.

Done means: your own unit tests, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own browser spec with `--workers=1`. Use the 248 tokens, 249 charts, 250 DataTable and 252 form kit. Read the existing feature first and improve it; do not build a second one. Normal PR, report under 200 words.
