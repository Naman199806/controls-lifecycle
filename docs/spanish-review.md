# Spanish text review

**Status: every Spanish text in Racklore is not yet reviewed by a person.** This is noted here and in the sheet, not on
screen.

The sheet is [spanish-review.csv](spanish-review.csv): one row per screen message, with its key, the English, the
Spanish, the files that use it, and the review status. It covers both catalogs (`apps/web/messages/` and
`apps/web/lib/i18n/`).

## For the reviewer

Open the CSV in a spreadsheet and check the Spanish column as you would say it at the machine. Words in `{braces}` are
filled in by the app; keep them. Part numbers, tag names, PLC addresses and fault codes are never translated. The plant
words (falla, refacción, paro) are listed in `data/glossary/es.yml`, which also waits for review. Send back the sheet
with your changes and name.

Not in this sheet: safety text and answers written by the troubleshoot feature (`packages/ai`), and data that comes
from the plant or the server (machine names, stop reasons, suggestions, error messages).

## For developers

Change the catalogs, then run `cd apps/web && npm run export:spanish`. `glossary-export.test.ts` fails when the words
in the sheet differ from the catalogs.
