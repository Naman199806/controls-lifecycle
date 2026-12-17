# 252 Forms and edits that forgive mistakes

Why: dozens of forms (tickets, line book, goals, org, settings, pilot-ready import, alerts settings) each handle validation, saving and leaving differently. Some lose text when you navigate away, some show errors only on submit, and some delete without undo.

Own: new `components/form/**` (Field, FieldGroup, Form with schema, SaveBar, UnsavedGuard), `components/ui/dialog.tsx` and a new `drawer.tsx`, `features/undo/**` (toast with undo), and the migration of forms. List each file in the PR. Don't change what any form saves.

1. **One form system:**
   - fields with label, hint and inline error after blur (not on every keystroke);
   - the error summary on submit links to each field;
   - required fields are marked in words, not just an asterisk;
   - all of it uses 248 tokens.
2. **Never lose work:**
   - drafts autosave locally for long text (line book, A3, ticket description), restored with "Restore your draft from 10:42?";
   - an unsaved-changes guard on navigation and on closing a dialog.
3. **Undo over confirm:**
   - reversible actions (close ticket, move card, archive, remove pin, mute rule) act at once with a 10-second Undo toast;
   - truly destructive actions (delete permanently, remove person from org) keep a confirm that names the thing and its consequences.
4. **Dialog or drawer:** short edits use a centred dialog. Editing a record while you look at the list uses a side drawer. One focus-trap implementation, Escape closes, and focus returns to what opened it.
5. **Migrate:** ticket create and edit, line book edit, goal set, org position, settings pages, alerts settings and pilot-ready import mapping.
6. **Tests:** validation timing, the error summary links, draft restore, the unsaved guard, undo actually reverting on the server, and focus return.

Done means: tests, tsc, your own specs (`--workers=1`, or let CI run them). Open a normal PR. Keep your report under 200 words.
