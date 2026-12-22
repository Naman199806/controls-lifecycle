# 317 Upload the floor plan on screen

Gap: the CAD import (308) works through the API only. A plant cannot upload its floor plan from the web app, and the editor (311) draws on a blank page.

1. A screen on the line's Layout page: choose a DXF, pick units if the file has none, see what was read (layers, footprints, warnings), match each footprint to a machine, set scale from two points if needed, confirm. Uses `layout-import/preview` and `/confirm`. Large files come back as a job (202): show progress and let the person leave and return. Plain words for every refusal (too large, not a DXF, a DWG: say how to export DXF).
2. The confirmed drawing opens in the 311 editor as a draft, never published by itself.
3. The plant's own drawing shows faintly behind the editor and the 2D map, with an on/off switch. 307 stores a background document id; add the read route for it (tenant-checked, sanitised SVG, no scripts or external links).
4. An "update my draft" route so autosave stops making a new version every time. Published versions stay immutable and audited.

Owns: `apps/web/features/layout-import/`, the editor's import entry, `routes/layout.py` (draft update, background read) and its tests. An e2e: upload the sample DXF through the real API, match, edit, publish, see it on the map.

Done means: tests first, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. New pages need a route, access decision and a link. New API routes need `services/api/tests/inventory/<module>.json`. Synthetic data only, labelled as sample. No key-shaped literals, even in tests. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green. Report under 200 words.
