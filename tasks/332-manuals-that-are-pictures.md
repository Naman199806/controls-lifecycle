# 332 Manuals that are only pictures

Two gaps from brief 323: a scanned manual (no text) gives nothing and says too little, and there is no screen to add a manual's part or fault code by hand. Pictures inside PDF and Office files keep their hidden data.

1. Say at upload that a manual is a scan: how many pages have text, how many do not.
2. Read scans with an open-source OCR that runs in our own worker (no outside service, so it also works with AI off). Every value keeps its page and a picture of the place it came from, is marked "read from a scan", and waits for a person's yes. Low confidence is shown, never guessed.
3. Add a part or fault code by hand from the manual's page: pick the page, type, save, with the page as its source.
4. Location and author data in pictures inside PDF, Word, Excel and PowerPoint uploads: remove it where the file still opens the same, or say on the security page that we do not. Prove the choice with real files.
5. A 300-page scan stays inside the worker's memory and time limits, runs as a job with progress and can be left and returned to.

OCR text never decides whether a part is safe to install; a confirmed value goes through the same rules as any other. Owns: the manual reader, its review screen, the image cleaning in documents and tests.

Done means: tests first, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. New pages need a route, access decision and a link. New API routes need `services/api/tests/inventory/<module>.json`. Synthetic data only, labelled as sample. No key-shaped literals, even in tests. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green. Report under 200 words.
