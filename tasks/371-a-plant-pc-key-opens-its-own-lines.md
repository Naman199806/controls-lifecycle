# 371 A plant PC key opens its own lines

Brief 370 left findings open as strict xfail tests in `tests/security/break_in`. A key taken from one plant PC can send values to every connection of the company. Close it, and the smaller ones with it.

1. A collector key names the lines it serves (one or more; a plant PC often reads several). It is chosen where the key is made, with the line being connected already filled in. Every collector route then answers only for connections and machines of those lines: "not found" otherwise, the same as for an id that does not exist. Also the older ones: samples, events, watchlist, alarm map, jobs and file upload. A route that cannot be tied to a line is not open to such a key.
2. Lines can be added to or taken from a key by whoever may make keys. It takes effect on the next request and is in the audit log with the person.
3. Keys that exist today keep working for all lines, so no plant PC goes dark. They are marked "opens every line" on the keys page and in the plant PC fleet, with one step to tie them: the lines they really sent for in the last 30 days, proposed, a person confirms. New collector keys must name a line.
4. A person named on a ticket, a team or an incident action must belong to the company; an unknown one gets the same answer as a foreign one. Connecting a chat workspace no longer says whether it is already connected elsewhere.
5. Every xfail this closes becomes a plain test, and its entry leaves `bi_known.py`. Update the paragraph in the security overview.

Owns: `api_keys` in store and API, `core/collector_keys.py`, `core/auth.py`, the keys page, the checks in the ticket, team, incident action and chat routes. Migration number 0371.

Done means: tests first, an e2e, tenants stay apart, 390, 768 and 1440 pictures of every page touched, English and Spanish, `npm run lint` in `apps/web` (the design ratchet in `eslint/allowlist.json` may only go down). New API routes need `services/api/tests/inventory/<module>.json`. Synthetic data only, labelled as sample. No key-shaped literals, even in tests. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green (do not wait for `week (7)`). Report under 200 words.
