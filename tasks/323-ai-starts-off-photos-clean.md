# 323 AI starts off, and photos carry no hidden data

Decisions made: a new company starts with AI **off** and an admin turns it on. Photos lose their hidden data on upload.

1. New companies start with the 321 switch off. Companies that already exist keep their setting. The sample and demo company stays on. Guided setup has a clear step: what AI does, what is sent and to whom, turn it on or not now.
2. With AI off, setup from zero still finishes. Prove it end to end: every file kind read by rules or mapped by hand, with no dead ends.
3. Every image upload (nameplate, capture, ticket, handover, rounds) is re-encoded without EXIF, GPS or embedded thumbnails before it is stored or sent anywhere. Rotation is applied first so the picture stays upright. HEIC gets the same treatment or a plain refusal.
4. A one-off, re-runnable job cleans the images already stored, and reports how many it changed.
5. Update the security overview and questionnaire to match.

Owns: the switch default (migration), the setup step, one shared image-cleaning function used by every upload route, the clean-up job and tests. Test with images that really carry GPS data, and assert on the stored bytes and on what the fake LLM received.

Done means: tests first, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. New pages need a route, access decision and a link. New API routes need `services/api/tests/inventory/<module>.json`. Synthetic data only, labelled as sample. No key-shaped literals, even in tests. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green. Report under 200 words.
