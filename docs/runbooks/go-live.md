# Go live in 30 minutes

The live stack is Render (API), Netlify (web) and Supabase (Postgres, sign-in, file storage), all on free plans.
This page is the path through it, in order. It ends with the **go-live doctor** all green.
[deploy-free.md](deploy-free.md) explains why the stack looks like this and what the free tiers mean for a pilot.

**Rules for every step**
- You create every account yourself, with your own email. Nobody else does it for you, Claude included.
- Paste a secret **only** into the host dashboard named in the step. Never put one in the repo, an issue, a PR or a chat.
- When something fails, run the doctor (step 9). It names the check that failed and the fix. It shows names and
  results only, never a value, so its output is safe to paste anywhere.

Render and Netlify wording below was checked against their docs on **2026-12-09**:
render.com/docs/infrastructure-as-code, render.com/docs/blueprint-spec, render.com/docs/deploy-hooks,
render.com/docs/environment-variables, render.com/docs/free and docs.netlify.com/environment-variables/get-started.
Dashboards change. If a button has moved, look for the same words nearby.

Keep a scratch note **on your own laptop** while you go (not in the repo). You will copy about 15 values from one site
to another.

---

## 1. Supabase: the database, sign-in and storage (8 min)

Use the existing "Racklore" project at supabase.com.

1. **Database URL.** Click **Connect** at the top of the project. Copy the **Session pooler** connection string (it
   works over IPv4, which Render needs). Replace `[YOUR-PASSWORD]` with the database password.
   → note it as `DATABASE_URL`.
2. **Project ref.** In the project URL `https://<project-ref>.supabase.co`, the `<project-ref>` part is your ref.
   → note `SUPABASE_JWT_ISS` = `https://<project-ref>.supabase.co/auth/v1`
   → note `SUPABASE_JWKS_URL` = `https://<project-ref>.supabase.co/auth/v1/.well-known/jwks.json`
   If **Project Settings > JWT Keys** says the project still uses the *legacy JWT secret*, copy that secret as
   `SUPABASE_JWT_SECRET` instead of `SUPABASE_JWKS_URL`. The doctor tells you if you picked the wrong one.
3. **Storage bucket.** **Storage > New bucket**, name `documents`, **private**.
4. **Storage keys.** **Storage > Settings > S3 Connection**: turn the S3 protocol on.
   → note **Endpoint** as `S3_ENDPOINT_URL` and **Region** as `S3_REGION`.
   Click **New access key**. → note `S3_ACCESS_KEY_ID` and `S3_SECRET_ACCESS_KEY`. The secret is shown once.
5. **Key for the web app.** **Project Settings > API Keys**: copy the **anon / publishable** key.
   → note `NEXT_PUBLIC_SUPABASE_ANON_KEY`, and `NEXT_PUBLIC_SUPABASE_URL` = `https://<project-ref>.supabase.co`.

## 2. The platform admin key (1 min)

The deploy workflow and you use this key to run the doctor against the live API. On your laptop, in the repo:

```
python scripts/doctor.py --new-admin-key
```

It needs no packages and prints two things, once:
- the **key** → goes in GitHub only, as the secret `STAGING_ADMIN_API_KEY` (step 7);
- a one-line **`API_KEYS_JSON`** value: a SHA-256 hash, not the key → goes in Render (step 3).

## 3. Render: the API (7 min)

1. Go to render.com and **sign in with GitHub**. Allow Render to read this repository.
2. In the Render Dashboard click **New > Blueprint**. Click **Connect** next to this repo.
3. Set **Blueprint Path** to `infra/render/render.yaml`. Keep the branch `main`. Give it any Blueprint name.
4. Render lists the service `controls-lifecycle-api-staging` (Docker, free plan, health check `/ready`) and asks for
   each value the Blueprint leaves blank. Fill them from your note:

   | Variable | Value |
   |---|---|
   | `DATABASE_URL` | step 1.1 |
   | `SUPABASE_JWKS_URL` | step 1.2 (leave blank if you use `SUPABASE_JWT_SECRET`) |
   | `SUPABASE_JWT_ISS` | step 1.2 |
   | `SUPABASE_JWT_SECRET` | step 1.2, only for the legacy secret; else blank |
   | `S3_ENDPOINT_URL`, `S3_REGION`, `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY` | step 1.4 |
   | `API_KEYS_JSON` | step 2 (the JSON line) |
   | `CORS_ORIGINS`, `PUBLIC_WEB_URL` | leave blank for now: the Netlify URL comes in step 4 |
   | `ANTHROPIC_API_KEY` | optional. Blank is fine: AI features degrade cleanly |

   Everything else (`APP_ENV=staging`, `JOBS_MODE=inline`, `DOCUMENT_STORE=s3`, `S3_BUCKET=documents`...) is already
   in the Blueprint. Render sets `RENDER_EXTERNAL_URL` (the service's own URL) by itself.
5. Click **Deploy Blueprint**. The first build takes a few minutes.
6. When it is live, copy the service URL, like `https://controls-lifecycle-api-staging.onrender.com`.
   → note it as the **API URL**.
7. On the service: **Settings > Deploy > Deploy Hook**, copy the URL. It is a secret.
   → note it as `RENDER_DEPLOY_HOOK_URL`.
8. Optional, so the workflow can wait for "live": **Account Settings > API Keys > Create API Key**
   → `RENDER_API_KEY`; and the `srv-...` part of the service's dashboard URL → `RENDER_SERVICE_ID` (not a secret).

## 4. Netlify: the web app (6 min)

1. Go to netlify.com and **sign in with GitHub**.
2. **Add new project > Import an existing project**, pick GitHub and this repo. Set **Base directory** to `apps/web`.
   The build settings come from `apps/web/netlify.toml`.
3. **Project configuration > Environment variables**: add
   - `NEXT_PUBLIC_INGEST_URL` = the API URL (step 3.6)
   - `NEXT_PUBLIC_SUPABASE_URL` and `NEXT_PUBLIC_SUPABASE_ANON_KEY` (step 1.5)

   These are baked in at build time: a change needs a new deploy to take effect.
4. **Project configuration > Build & deploy > Continuous deployment**: **Stop builds**. Deploys come from the GitHub
   workflow from now on.
5. Copy the site URL, like `https://<site>.netlify.app`. → note it as the **web URL**.
6. **Project configuration > General**: copy the **Project ID** (`NETLIFY_SITE_ID`). **User settings > Applications >
   Personal access tokens > New access token** → `NETLIFY_AUTH_TOKEN`.

## 5. Render again: the web URL (2 min)

Render asks for blank Blueprint values only when it first creates the service, so set these on the service itself:
**your service > Environment**, edit

- `CORS_ORIGINS` = the web URL, exactly, **no trailing slash**
- `PUBLIC_WEB_URL` = the same web URL

Save. Render redeploys.

## 6. Supabase again: where sign-in sends people back (1 min)

**Authentication > URL Configuration**: set **Site URL** to the web URL and add `https://<site>.netlify.app/**` to the
**Redirect URLs**.

To open the go-live page as yourself, your user needs the `admin` scope: in **SQL Editor** run (with your email)

```sql
update auth.users
set raw_app_meta_data = raw_app_meta_data || '{"scopes": ["admin"]}'::jsonb
where email = '<your email>';
```

Sign out and in again so the new scope is in your token. If you already have other scopes, add `admin` to the list
instead of replacing it.

## 7. GitHub: the workflow's secrets (3 min)

**Settings > Environments > staging** (create it if it is missing):

| Kind | Name | Value from |
|---|---|---|
| secret | `RENDER_DEPLOY_HOOK_URL` | step 3.7 |
| secret | `RENDER_API_KEY` (optional) | step 3.8 |
| variable | `RENDER_SERVICE_ID` (optional) | step 3.8 |
| variable | `STAGING_API_URL` | the API URL, step 3.6 |
| secret | `NETLIFY_AUTH_TOKEN`, `NETLIFY_SITE_ID` | step 4.6 |
| secret | `STAGING_DATABASE_URL` | step 1.1 (the same value as `DATABASE_URL`) |
| secret | `STAGING_ADMIN_API_KEY` | step 2 (the key, not the JSON) |

## 8. Deploy (2 min, then wait)

**Actions > deploy-staging > Run workflow**: target `free`, tick **migrate** (the first time, and whenever
`db/migrations` changes), keep **deploy_web** ticked.

It applies the migrations, deploys the API, builds and deploys the web app, then ends with `/ready` and the doctor.
The run fails with the doctor's list if anything is wrong; the list is also on the run's summary page.

## 9. Run the doctor: all green

Any of the three, they run the same checks:

- **The page:** sign in on the web URL and open `/admin/go-live`. **Run again** after each fix. **Copy diagnosis**
  copies the names and results only.
- **Your laptop:** `DOCTOR_API_KEY=<the key from step 2> python scripts/doctor.py --api <API URL>`
  (PowerShell: `$env:DOCTOR_API_KEY="<key>"; python scripts/doctor.py --api <API URL>`).
  The first call after 15 idle minutes waits about a minute while Render wakes the service.
- **The workflow:** the `go-live-doctor` job at the end of every free deploy.

What it checks, one line each: every variable above is set (names only), the database connects, the migrations are at
the repo's latest number, the Supabase sign-in keys load, storage takes, returns and deletes a 1-byte test object,
`JOBS_MODE` agrees with Redis being set or not, CORS allows the web URL, and the web build points at this API.
Exit code 0 only when every line says PASS.

**Done means: the doctor says "All N checks pass".** Now sign in on the web URL and upload a file.

## When a line says FAIL

Fix the first failing line first: later checks often fail only because of an earlier one. Common ones:

| Line | Usual cause |
|---|---|
| `env X missing` | not typed in Render, or typed with a space: **your service > Environment** |
| `database could not connect` | direct connection string instead of the Session pooler, or a wrong password |
| `migrations database at 00NN` | run the workflow with **migrate** ticked |
| `auth keys JWKS loaded but lists no keys` | the project uses the legacy secret: set `SUPABASE_JWT_SECRET` |
| `storage write refused` | bucket not named `documents`, S3 protocol off, or an old access key |
| `cors ... trailing slash` | `https://<site>.netlify.app/` → remove the `/` |
| `web target ... different API` / `no NEXT_PUBLIC_INGEST_URL` | set it in Netlify and run the workflow again |
| `web target did not answer (HTTP 307)` | the web app is older than the doctor, or `/admin/go-live/target` sits behind sign-in: deploy main |
| `doctor endpoint HTTP 401` | the `API_KEYS_JSON` line and the key are from different `--new-admin-key` runs |
