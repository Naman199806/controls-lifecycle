# 256 Capture in two taps

Why: noting a stop, a fault or an idea should cost less than remembering it. `features/capture` and the voice FAB exist but are separate and buried.

Own: `features/capture/**`, `features/voice/voice-fab.tsx`, and `components/shell/new-ticket-button.tsx`.

1. **One + button** in the shell (bottom-right on phone, top bar on desktop). It opens a sheet with Stop, Fault, Idea, Note and Photo. One tap picks the kind; the second saves.
2. **Prefill from context:** current line, machine, shift and time. The last-used line is remembered per device.
3. **Voice and photo** in the same sheet. Voice goes through the existing `voice` logic; the transcript is editable before save.
4. **Offline:** queue it and show a 'sending when online' badge, using the existing offline code.
5. **Afterwards:** a toast shows where it went, with Undo (252) and 'add detail' to open the full item.
6. **Tests:** prefill logic unit tests; spec `specs/capture-two-taps.spec.ts` at 390 and 1440 (stop logged in 2 taps, shows on the line).

Done means: your own unit tests, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own browser spec with `--workers=1`. Use the 248 tokens, 249 charts, 250 DataTable and 252 form kit. Read the existing feature first and improve it; do not build a second one. Normal PR, report under 200 words.
