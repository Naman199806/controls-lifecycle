# 329 Setup from one place

Brief 325 clicked through a pilot's first day (`docs/pilot/first-day.md`, "Still not obvious"). Items 1 to 7 are one problem: a person holds a file and does not know which screen wants it, or the file's names do not match ours.

1. One "Add your files" page, first on the setup list: drop any file, it says what the file is (rules, not AI), which screen's reading it uses, and goes to that confirm step. Every file kind in `scripts/sample_plant/` works from here. Existing upload places stay.
2. When names differ ("Line 3", "Juice line 3", "LINE3"), ask once "Is this the same line?" and remember the answer for every later file. The same for machines. Never merge without a person's yes.
3. The floor plan import can create the machines it names, after a tick per machine.
4. PLC and drive rows in an asset register become devices of a machine, not machines, with the person confirming.
5. "Upload storeroom CSV" on Installed base saves, or is removed in favour of the one that does. Installed base lists the devices already read from PLC files.
6. A "no match" message always names what was expected and offers the choice there.

Then rerun the 325 journey through this page and record clicks and seconds before and after in `docs/pilot/first-day.md`.

Owns: the new page, a names-we-know table (migration), the import screens it touches and tests.

Done means: tests first, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. New pages need a route, access decision and a link. New API routes need `services/api/tests/inventory/<module>.json`. Synthetic data only, labelled as sample. No key-shaped literals, even in tests. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green. Report under 200 words.
