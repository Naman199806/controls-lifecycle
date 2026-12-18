# 259 Shift handover in two minutes

Why: handover (`features/shift/handover*`) still means typing from memory at the end of a long shift.

Own: `features/shift/handover*` and its API.

1. **Auto-draft from the shift's own data:** top stops by minutes, open tickets and work orders, PMs done or missed, round findings, changeovers, and alerts still open. Each line links to its source. Fixed rules only; AI may only rephrase, behind `packages/ai` with FakeLLM in tests.
2. **The engineer edits:** tick off or strike lines, add a note by voice or text, and pin 'watch this'.
3. **Send** to the next shift's inbox (258 if merged, else the existing notifications); the incoming lead acknowledges with one tap. 'Unacknowledged' already exists, so reuse it.
4. **Print and TV:** the 251 line-screen layout shows the last handover.
5. **Tests:** draft-builder unit tests with synthetic shifts; spec `specs/handover-two-minutes.spec.ts` (draft, edit, send, acknowledge).

Done means: your own unit tests, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own browser spec with `--workers=1`. Use the 248 tokens, 249 charts, 250 DataTable and 252 form kit. Read the existing feature first and improve it; do not build a second one. Normal PR, report under 200 words.
