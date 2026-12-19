# Incident 03: a page shows old numbers

Game-day scenario: `stale_page_data`

## Symptom
The plant says "the screen is wrong" or "it did not update". The synthetic check "data is fresh" fails for the line, but the connection and collector look fine.

## Detect
- Synthetic check detail: "Newest machine data is N min old (limit 15)".
- `/admin/health` Pages and Connections parts disagree (connection fresh, page old).

## Checks
1. Is the data old at the source (connection `last_seen`) or only on the page? Compare `/connections` and `/lines/{id}/live` for the same line.
2. Is the machine mapped (signal map confirmed)? An unmapped signal never appears on the page.
3. Is the browser stuck? Ask the user to reload; if reload fixes it, collect a browser error from `/admin/health` Errors for that page.
4. Does the line's shift or day boundary explain it (a plant that is not running shows the last state)? Check the shift pattern.

## Fixes
1. Mapping missing: finish mapping in the connection, then confirm a value arrives.
2. Source really stale: go to incident 01.
3. Page bug: note the request id from the Errors table, open an issue with the page template and group fingerprint.

## Escalate
Source fresh, mapped, reload does not help: API problem. Search the API log for the `request_id` of the live request.
