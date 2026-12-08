# Public part lookup (brief 80)

A free page at `racklore.ai/lookup/` where anyone types a catalog number and sees its lifecycle status,
when it was last checked, the cited source, and documented replacements with a rule verdict. No login.

| Piece | Where |
|---|---|
| Page (static, Netlify) | `apps/landing/lookup/` (`index.html`, `lookup.js`, `lookup.css`) |
| API route (public, no auth) | `GET /public/parts/lookup?q=<catalog number>` in `services/api/src/api/routes/public_lookup.py` |
| Catalog reads | `store.public_lookup` (`lookup`, `public_session`) |
| Replacement verdicts | `rules.evaluate_replacement` (production rule files only) |

Why the landing site and not `apps/web`: the page has to be public, fast and indexable, and the landing
site is already a static Netlify site with the waitlist form. `apps/web` is the signed-in app (Supabase
auth, tenant shell); a public route there would mean carving an unauthenticated hole into its middleware.

## What it shows, and what it never shows

- Only the shared catalog: `manufacturer`, `catalog_part`, `lifecycle_record`, `successor_link`. Never a
  tenant table (a test fails if the module's SQL names any other table). Reads run in a `READ ONLY`
  transaction.
- Only confirmed facts: a part appears only when it has a lifecycle record (written by the review confirm
  or the catalog bootstrap, both after a person confirmed it), and a successor only when its link has a
  source URL. Pending AI proposals live in the tenant review queue and are never visible.
- The newest lifecycle record wins (`checked_on`, shown as "Last checked").
- Replacements carry a **Rule verdict** from the rules engine. With no installed firmware or keying known,
  a successor alone is `needs_review`, never `compatible`. No LLM is called anywhere on this path.
- `source.quote` is always `null` today: `lifecycle_record` has no quote column, and the quote that
  supported a confirmed proposal sits in tenant `evidence`, which this page must not read. The page shows
  a quote when the field is filled. Rule citations do carry a quote (the rule's `source_note`).

## Abuse limits

| Limit | Value | Config |
|---|---|---|
| Per-IP token bucket, this route only | 30 per minute (bucket of 30) | `PUBLIC_LOOKUP_PER_MIN` (0 disables) |
| Buckets kept in memory | 10,000 (oldest dropped) | `PUBLIC_LOOKUP_MAX_IPS` |
| App-wide limiter (still applies) | `RATE_LIMIT_PER_MIN` | existing |
| Query | 1 to 40 characters, letters, digits, space and `- / . _ +` | fixed |
| Results | 10 parts, 10 replacements each | fixed |

- Over the limit: `429 RATE_LIMITED` with `Retry-After`. Bad input: `422 REQUEST_INVALID`.
  Both send `Cache-Control: no-store`.
- Exact match only (normalized with `normalize_catalog_number`). No prefix, wildcard or list endpoint.
- Cache: hits `public, max-age=3600`, misses `public, max-age=300`. Response has
  `Access-Control-Allow-Origin: *` (public read-only data, no cookies: the page fetches with
  `credentials: "omit"`).
- The limiter is in process memory: with N API instances the effective limit is N times the setting.
  The client IP comes from uvicorn's `--proxy-headers` (already in both Dockerfiles).
- The IP is used only as the bucket key and never logged. A bucket expires from memory once the limiter
  drops it or the process restarts.

## Logs: lookups, misses and the bootstrap list

Every lookup logs one JSON line from logger `api.public_lookup`:

    {"event": "public lookup", "outcome": "hit" | "miss", "catalog_number": "1769-L33ER", "results": 0, "request_id": ...}

No IP, no user agent. Misses are demand for the catalog. To feed them into the catalog bootstrap list:

1. Export the API logs for the period and keep `event == "public lookup"` and `outcome == "miss"`.
2. Count by `catalog_number`; keep the ones asked for more than once.
3. Add them (with the full vendor name) to `data/catalog_seeds/<vendor>.csv` and run the bootstrap
   (`docs/runbooks/catalog-bootstrap.md`). The vendor is not in the log: the person adding the row picks it.

Notify requests ("not in our catalog yet: get notified") arrive in Netlify under Forms → `waitlist`, with
`name = Part lookup` and `company = Part lookup: <catalog number>`.

## Deploy checklist

1. API: include the router in `api/main.py` (lead-owned, see the PR's integration notes). No auth scope.
2. Landing: allow the API origin in the CSP `connect-src` in `apps/landing/netlify.toml` (today `'none'`),
   and set `<meta name="racklore-api">` in `apps/landing/lookup/index.html` to the production API URL
   (it points at staging, `https://controls-lifecycle-api-staging.onrender.com`).
3. Optional: link `/lookup/` from the landing page header or footer.

## Troubleshooting

| Symptom | Check |
|---|---|
| Page says "Could not reach the lookup service" | CSP `connect-src` and the meta API URL; API `/health` |
| Always 503 | `DATABASE_URL` not set on the API |
| A part a tenant confirmed is missing | Is there a `lifecycle_record` row for it? Same manufacturer and normalized number? |
| Many 429s from one office | Shared NAT: raise `PUBLIC_LOOKUP_PER_MIN` |
