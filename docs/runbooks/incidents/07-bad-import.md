# Incident 07: a bad import (a file or table went in wrong)

Game-day scenario: `bad_import`

## Symptom
After an upload the numbers jump or drop: duplicate stops, shifted times, a column read as the wrong field, or an import that failed with a clean error.

## Detect
- A plant complaint, or an `/admin/health` error group with an import route (`/lines/:id/table-import`) or an `PARSER_*` code.
- The import preview showed skipped rows the user ignored.

## Checks
1. What was uploaded, by whom and when (audit log for the line)? Never ask for the customer's file in chat or e-mail; ask what the headers and a few synthetic-looking example rows look like.
2. Replay the **preview** (`POST /lines/{id}/table-import/preview`, writes nothing): which column mapped to which field? Wrong mapping is the usual cause.
3. Time zone or date format (day/month swap)? Compare a known stop's time to the source.
4. Is it a duplicate import of the same file? The saved mapping is reused, but rows are not deduplicated across files.

## Fixes
1. Wrong mapping: correct the column mapping, re-run the preview, then import again. If the earlier import's rows cannot be removed in the app, escalate: never edit the database by hand.
2. Parser rejected the file: send the plant the specific error and the supported formats; never edit their file for them.
3. After the fix, re-check the line's totals against the plant's own report and say what changed.

## Escalate
Rows cannot be removed cleanly or a parser crashes on a valid file: open a bug with the error code and request id only.
