# First deploy: host the API in one hour

For the day the hosting account exists. You do not need to be an engineer. Follow the steps in order and
stop at the first one that fails: each step says how to check it worked.

This page is the short path. [go-live.md](go-live.md) has the full wording for every dashboard screen,
and [deploy-free.md](deploy-free.md) explains why the stack looks like this. Layout: **Render** runs the API,
**Netlify** serves the web app, **Supabase** keeps the database, sign-in and files.

**Rules.** Create every account yourself. Paste a secret (anything marked secret below) **only** into the
dashboard named in the step: never into the repo, a PR, an issue or a chat. Keep a scratch note on your own
laptop for the values you carry between sites.

What you need before you start (10 min if not yet done): a Render account (sign in with GitHub), the Netlify
site and the Supabase project "Racklore" already exist, and you are an admin of the GitHub repo.

## What the Blueprint sets for you

`infra/render/render.yaml` creates one web service `controls-lifecycle-api-staging`: Docker, Python 3.12,
region `virginia`, plan `free`, health check `/ready`, auto-deploy off. It starts the API with `uvicorn` on
Render's port. There is **no separate worker**: jobs run inside the API (`JOBS_MODE=inline`), which is why
there must be exactly **one** instance. For a pilot that cannot wait a minute for a sleeping service, change
`plan: free` to `plan: starter` in the file before step 3 (that is a billing choice: yours to make).

## Steps

**1. Collect the Supabase values** (go-live.md step 1). Write down: `DATABASE_URL` (secret, Session pooler
string with the password filled in), `SUPABASE_JWT_ISS`, `SUPABASE_JWKS_URL`, `S3_ENDPOINT_URL`, `S3_REGION`,
`S3_ACCESS_KEY_ID` (secret), `S3_SECRET_ACCESS_KEY` (secret). Create the private bucket `documents`.
Check: the Storage page shows `documents` as private.

**2. Make the platform admin key** (go-live.md step 2). On your laptop, in the repo:
`py -3.12 scripts/doctor.py --new-admin-key`. It prints a key (for GitHub only) and an `API_KEYS_JSON` line
(for Render). Save both now: the key is shown once.

**3. Create the service from the Blueprint.** Render > New > Blueprint > pick this repo > Blueprint Path
`infra/render/render.yaml`, branch `main` > fill the values Render asks for from the table below >
Deploy Blueprint. Check: the service goes **Live** (first build takes several minutes) and its page shows a
URL like `https://controls-lifecycle-api-staging.onrender.com`. That is the **API URL**.

| Render asks for | Where the value comes from |
|---|---|
| `DATABASE_URL` (secret) | Supabase > Connect > Session pooler |
| `SUPABASE_JWKS_URL`, `SUPABASE_JWT_ISS` | Supabase, step 1 (JWKS blank only if the project uses the legacy secret) |
| `SUPABASE_JWT_SECRET` (secret) | only with the legacy secret; otherwise blank |
| `S3_ENDPOINT_URL`, `S3_REGION`, `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY` | Supabase > Storage > S3 Connection |
| `API_KEYS_JSON` (secret) | the line from step 2 |
| `CORS_ORIGINS`, `PUBLIC_WEB_URL` | blank for now (step 5) |
| `ANTHROPIC_API_KEY` (secret) | optional; blank is fine |

**4. Point the web app at the API.** Netlify > the site > Project configuration > Environment variables: set
`NEXT_PUBLIC_INGEST_URL` = the API URL (no trailing slash), plus `NEXT_PUBLIC_SUPABASE_URL` and
`NEXT_PUBLIC_SUPABASE_ANON_KEY` from Supabase > Project Settings > API Keys. These are baked in at build time,
so the web app must be **redeployed** (step 7) for them to take effect. Note the site URL: the **web URL**.

**5. Tell the API which web site may call it.** Render > the service > Environment: set `CORS_ORIGINS` and
`PUBLIC_WEB_URL` to the web URL exactly: `https://`, no trailing slash. Save; Render redeploys. Then Supabase >
Authentication > URL Configuration: Site URL = the web URL, and add `<web URL>/**` to Redirect URLs.

**6. Put the deploy secrets in GitHub** (Settings > Environments > `staging`): the table in go-live.md step 7
(`RENDER_DEPLOY_HOOK_URL` from Render > Settings > Deploy Hook, the Netlify token and site ID,
`STAGING_ADMIN_API_KEY`, variable `STAGING_API_URL`).

**7. Deploy.** GitHub > Actions > deploy-staging > Run workflow: `target = free`, tick **migrate** the first
time. It ends with the go-live doctor. Check: every doctor line says PASS.

**8. Make a test key for the smoke test.** The smoke test needs a key that can read one tenant's data. Sign in
to the web app as yourself in a **test tenant** (not a customer's), open Settings > API keys, create a key named
`smoke`, with only the `plant:read` scope, and copy it once. (A key typed into `API_KEYS_JSON` cannot read
database routes: it must be made here.) Optional: save it as the GitHub `staging` secret
`STAGING_SMOKE_API_KEY`.

**9. Run the smoke test.** Either:

- GitHub > Actions > deploy-staging > Run workflow: `target = smoke`, `smoke_url` = the API URL,
  `smoke_origin` = the web URL. It deploys nothing. Or
- on your laptop: `$env:SMOKE_API_KEY="<the key>"; py -3.12 scripts/smoke_hosted.py --base-url <API URL> --origin <web URL>`
  (macOS/Linux: `SMOKE_API_KEY=<key> python3 scripts/smoke_hosted.py ...`).

It checks, in order: `health`, `ready`, `auth` (the tenant route refuses a caller with no key), `read` (the test
key can read), `cors` (the web URL may call the API; a stranger may not). The first call can take about a minute
if the free service was asleep: it waits. Exit code 0 and `SMOKE OK` mean done. Without `SMOKE_API_KEY` the
`read` line says SKIP: finish step 8 and run it again.

**10. Look at it yourself.** Open the web URL: you get a sign-in screen, not sample data. Sign in, upload
`packages/parser/tests/fixtures/sample_controller.L5X` (synthetic) and watch the job reach `succeeded`.

## If a check fails

| The smoke test says | Do this |
|---|---|
| `health ... no answer` / `HTTP 502` | The service is still starting or failed to boot. Render > Logs. A boot error names the missing variable. |
| `ready ... failing jobs` | The process is stopping. Wait a minute and run again. |
| `auth ... tenant data is open` | **Stop.** `APP_ENV` must be `staging`, and `SUPABASE_JWKS_URL` or `SUPABASE_JWT_SECRET` must be set. Suspend the service (Render > Settings > Suspend) until fixed. |
| `read ... refused the test key` | Key typed wrong, revoked, or made without `plant:read`. Make a new one (step 8). |
| `read ... HTTP 500/503` | Database unreachable: run `py -3.12 scripts/doctor.py --api <API URL>`. |
| `cors ... not allowed` | `CORS_ORIGINS` is not exactly the web URL. Fix it (step 5); remove any trailing `/`. |

The doctor (go-live.md step 9) names the cause of most of these.

## Roll back

- **API:** Render > the service > Events (or Deploys) > **Rollback** on the previous deploy. The free plan keeps
  only the last 2; for older, run the workflow again from the older commit. Run the smoke test afterwards.
- **Web:** Netlify > Deploys > pick the previous deploy > **Publish deploy**.
- **Database:** migrations only go forward. Write a new migration that undoes the change; Supabase backups are
  the last resort.
- **Stop everything:** Render > Settings > **Suspend**. The web app then shows "Server not answering".

## Not in this runbook (needs a decision first)

Billing plan, custom domain, a second (paid) instance, and a worker service. The inline-jobs design allows one
instance only.
