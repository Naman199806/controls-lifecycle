# 254 Finish forms that forgive

Why: 252 built the form kit (`components/form/**`), Undo (`features/undo/**`), the dialog guard and `ui/drawer.tsx`, and moved new ticket, goal set and split, org position, line-book text editor and alerts mute onto it. The settings pages and the pilot-ready import mapping weren't done, and Undo isn't wired everywhere the brief asked.

Own: the forms below and their tests. Use the 252 kit as it is. Additions to it must be backwards-compatible and listed under "Integration notes". Don't change what any form saves.

1. **Settings pages** (`app/settings/**` and the `features/*/settings*` panels, including line book settings, tenant settings, notification and report settings, and density/theme in Me > Settings):
   - Field, inline errors after blur, and an error summary;
   - SaveBar with an unsaved-changes guard;
   - "Saved" confirmation in words.
2. **Pilot-ready import mapping** (`features/pilot-ready/`):
   - column mapping as a form with per-column errors;
   - a preview of the first 10 rows as they will import;
   - the draft mapping autosaved locally and restored with its time;
   - nothing imports until confirmed.
3. **Undo everywhere it's reversible:** close and reopen ticket, move a project card, archive, remove pin, and mute a rule. Each gets a 10-second Undo that really reverts on the server. Truly destructive actions keep a confirm that names the thing.
4. **Replace `window.confirm`** in the unsaved guard with the 252 dialog.
5. **Tests:**
   - unit tests for the mapping validation and preview;
   - Undo reverting on the server for each action in step 3 (mock and stack);
   - browser spec `specs/forms-finish.spec.ts` for a settings page guard, import mapping draft restore, and Undo on a ticket close.

Done means: tests, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), and your own specs with `--workers=1`. Open a normal PR. Keep your report under 200 words.
