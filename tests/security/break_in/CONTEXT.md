# break_in

One job: attack our own running platform as an outsider or the wrong insider would (brief 370). Never a hosted site, a customer or anyone else's service.

## Reads
- `contracts/openapi.json` (every route in it is attacked, so a new route is too), the seeded demo company and a second sample company. Synthetic data only.

## Does
- `test_break_in_walk.py` (every PR, under 5 minutes): stranger, revoked key, expired sign-in, the other company's owner, an operator, a stolen collector key. An answer for another company's id is compared with the answer for an id nobody has.
- `test_break_in_links.py`, `test_break_in_uploads.py`, `test_break_in_plant_pc.py` (weekly, and on a PR that changes them): links and sign-in, hostile files and CSV output, the collector against a false server, a changed update and a foreign config.
- `test_break_in_rules.py`: the walk's own generator and judge; no database.
- `bi_known.py` lists what is open: what and where, never how.

## Writes
A throwaway database, and `tests/stack/out/break_in_report.json`.

## May import
Tests may import any package.

## Checked by
`.github/workflows/break-in.yml`; the tests that need no database also run in the `security` job of `ci.yml`. The running platform needs `BREAK_IN_DATABASE_URL`; without it those tests skip.

See also: [tests/CONTEXT.md](../../CONTEXT.md), [sign-in and tenancy](../../../map/processes/sign-in-and-tenancy.md).
