# Zero-cost staging: Render + Netlify + Supabase

This is the real stack with real sign-in, real uploads and real jobs, using no sample data. It
runs on free tiers only. The paid shape (Fly API and worker, Redis, Vercel) is in
[deploy.md](deploy.md). Both use the same workflow with a different `target`.

```
browser ──> Netlify (apps/web, Next.js) ──NEXT_PUBLIC_INGEST_URL──> Render (API + inline jobs)
   │                                                                   │
   └──── Supabase Auth (sign-in, JWT) ◄───── JWKS check ───────────────┤
                                       Supabase Postgres (DATABASE_URL)┤
                                       Supabase Storage (S3 endpoint) ─┘
```

**No Redis and no worker.** The API runs with `JOBS_MODE=inline`. Uploads still return
`202 + job_id`. The job runs in a bounded thread pool inside the API process, using the same
worker code (`worker.local:run_inline`), and `GET /jobs/{id}` works as before. Job status is kept in
Supabase Postgres (table `job_status`, migration 0067) because `DATABASE_URL` is set and `REDIS_URL` is
not, so a restart knows which jobs were running. See `services/api/src/api/core/inline_jobs.py`.

## Why Render, not Koyeb

Terms were checked on 2026-12-07 against render.com/docs/free and koyeb.com/docs/reference/instances.
Check them again before you rely on them.

| | Render free web service | Koyeb free instance |
|---|---|---|
| Size | 0.1 CPU, 512 MB | 0.1 vCPU, 512 MB, 2 GB SSD |
| Sleep | after **15 min** with no inbound traffic | scales to zero after 1 h idle |
| Cold start | "about one minute" | not stated |
| Monthly cap | 750 instance-hours per workspace. A sleeping service uses none. Past the cap, free services are suspended until next month | 1 free instance per organization |
| Docker | yes (Blueprint `runtime: docker`) | yes |
| Disk | ephemeral: wiped on redeploy, restart or sleep | no volumes |
| Other | may restart at any time; one instance; outbound SMTP ports 25/465/587 blocked; rollback only to the 2 most recent deploys | regions: Frankfurt or Washington only |

We chose **Render** for three reasons. It deploys from a Blueprint file kept in the repo
(`infra/render/render.yaml`). It has a deploy hook and an API, so the GitHub workflow can
trigger a deploy and wait for it. Its limits are documented clearly enough to plan around.
Koyeb's longer idle window is better for a demo, but it allows only one free instance and
publishes no cold-start figure.

**What the free tier means for a pilot:**
- The first request after 15 idle minutes takes about a minute. During plant hours the
  [keep-warm workflow](#keep-warm-during-plant-hours) stops that from happening. Outside them, the web app
  says "Waking the server, about a minute" with a progress hint and retries on its own; it never shows a
  generic error for a cold start (`apps/web/lib/api/wake.ts`).
- Jobs that are running when the service sleeps, restarts or redeploys stop with the process, but their
  status survives in Postgres. On the next start the API looks at every job left `queued` or `running`:
  - file imports that are idempotent by file hash (`ingest_file`, `ingest_into_machine`,
    `import_work_orders`) are **re-queued once** automatically, under the same job id, so the uploader's
    screen simply finishes;
  - everything else (and a re-queued job that dies a second time) becomes `interrupted` with code
    `JOB_INTERRUPTED`, and the uploader sees "Interrupted ... Upload again" with one button.
  Uploaded documents are safe: they are in Supabase Storage, not on the Render disk.
- Keep exactly **one** instance. Inline jobs run in one process, and the start-up sweep assumes no other
  process is running them.
- The weekly alerts scan (`celery beat`) does not run on this staging setup. Use the paid
  shape if a pilot needs it.
- Too much load gets a clean failure: once 16 jobs are queued or running, new jobs fail at
  once with code `JOBS_INLINE_BUSY`. They are never queued without limit.

## Accounts Naman creates (and only Naman)

Sign up yourself, using your own email. Paste each secret **only** into the host dashboard named
below. Never put one in the repo, in an issue or PR, or in a chat with anyone (Claude included).

| Account | Plan | What you get from it |
|---|---|---|
| **Supabase** (existing project "Racklore") | Free | Postgres URL, Auth (JWKS), Storage S3 keys |
| **Render** (render.com, sign in with GitHub) | Hobby / Free | the API web service, a deploy hook, an API key |
| **Netlify** (netlify.com, sign in with GitHub) | Starter / Free | the web site, a personal access token |
| GitHub (existing repo) | Free | runs the manual deploy workflow |
| Anthropic or OpenAI (optional) | pay-as-you-go | AI features. Without a key they degrade cleanly; skip it for $0 |

## One-time setup

### 1. Supabase (existing Racklore project)

1. **Database URL.** Click **Connect** and copy the **Session pooler** connection string. It
   works over IPv4, which Render needs. Fill in the database password. This value becomes
   `DATABASE_URL` on Render and `STAGING_DATABASE_URL` in GitHub.
2. **Auth.** Under Authentication, then URL Configuration, set **Site URL** to the Netlify URL
   (step 3), and add `https://<site>.netlify.app/**` to the Redirect URLs. Under Project
   Settings, then JWT Keys:
   - asymmetric signing keys (the default for new projects): set
     `SUPABASE_JWKS_URL=https://<project-ref>.supabase.co/auth/v1/.well-known/jwks.json`
   - the legacy HS256 secret: set `SUPABASE_JWT_SECRET` instead, with the value from that page
   - either way: `SUPABASE_JWT_ISS=https://<project-ref>.supabase.co/auth/v1`
3. **Storage.** Create a **private** bucket named `documents`. Under Storage, then Settings,
   then S3 Connection, turn on the S3 protocol. Copy the **Endpoint**
   (`https://<project-ref>.storage.supabase.co/storage/v1/s3`) and the **Region**, then create
   an access key pair. Those values become `S3_ENDPOINT_URL`, `S3_REGION`, `S3_ACCESS_KEY_ID`
   and `S3_SECRET_ACCESS_KEY`. The secret is shown only once.
4. **API key for the web app.** Under Project Settings, then API Keys, copy the **anon /
   publishable** key. It is meant to be public, but it still goes in Netlify's env settings,
   not in git.

### 2. Render (API)

1. Go to New, then **Blueprint**, and pick this repo. Set **Blueprint Path** to
   `infra/render/render.yaml`. Render creates `controls-lifecycle-api-staging` (Docker, free plan,
   health check `/ready`, auto-deploy **off**).
2. Render asks for every `sync: false` variable. Fill them in from the table below and leave the
   optional ones blank. `CORS_ORIGINS` is the Netlify URL from step 3. You can add it after the
   site exists and then redeploy.
3. Under Settings, then **Deploy Hook**, copy the URL. It is a credential, and it becomes the
   GitHub secret `RENDER_DEPLOY_HOOK_URL`.
4. Optional, but it lets the workflow wait for "live": Account Settings, then **API Keys**, then
   create a key (GitHub secret `RENDER_API_KEY`). The service ID is the `srv-...` part of the
   service URL (GitHub variable `RENDER_SERVICE_ID`). It is not a secret.
5. Note the service URL `https://controls-lifecycle-api-staging.onrender.com` (yours may carry a
   suffix). It becomes the GitHub variable `STAGING_API_URL` and the Netlify variable
   `NEXT_PUBLIC_INGEST_URL`.

### 3. Netlify (web)

1. Go to Add new site, then Import from Git, and pick this repo. Set **Base directory** to
   `apps/web`. Build settings come from `apps/web/netlify.toml`.
2. Under Site configuration, then Environment variables, add `NEXT_PUBLIC_INGEST_URL`,
   `NEXT_PUBLIC_SUPABASE_URL` (`https://<project-ref>.supabase.co`) and
   `NEXT_PUBLIC_SUPABASE_ANON_KEY`.
3. Under Site configuration, then Build & deploy, then Continuous deployment, choose **Stop
   builds**. Deploys then come only from the manual workflow, which builds on GitHub's runner
   and uploads the result with the CLI.
4. Copy the **Site ID** from Site configuration, then General. Create a **personal access
   token** under User settings, then Applications. Both become GitHub secrets.
5. **Mock demo too:** create a second Netlify site from the same repo with *no* env vars. It
   serves sample data with no login, as before.

### 4. GitHub (Settings → Environments → `staging`)

| Kind | Name | Value from |
|---|---|---|
| secret | `RENDER_DEPLOY_HOOK_URL` | Render, step 2.3 |
| secret | `RENDER_API_KEY` (optional) | Render, step 2.4 |
| secret | `NETLIFY_AUTH_TOKEN` | Netlify, step 3.4 |
| secret | `NETLIFY_SITE_ID` | Netlify, step 3.4 |
| secret | `STAGING_DATABASE_URL` | Supabase, step 1.1 (only for the `migrate` option) |
| variable | `STAGING_API_URL` | Render service URL (smoke test) |
| variable | `RENDER_SERVICE_ID` (optional) | Render, step 2.4 |

## Every env var

**Render (API).** Values marked "Blueprint" are already set in `render.yaml`.

| Var | Secret? | Value |
|---|---|---|
| `APP_ENV` | no | `staging` (Blueprint). Never `dev` here: dev turns off auth |
| `LOG_LEVEL` | no | `INFO` (Blueprint) |
| `JOBS_MODE` | no | `inline` (Blueprint and image) |
| `JOBS_INLINE_WORKERS` / `JOBS_INLINE_MAX_PENDING` | no | `2` / `16` (Blueprint). Do not raise them on 512 MB |
| `JOBS_INLINE_RUNNER` | no | `worker.local:run_inline` (image default; leave unset) |
| `DOCUMENT_STORE` | no | `s3` (Blueprint) |
| `S3_BUCKET` | no | `documents` (Blueprint) |
| `S3_FORCE_PATH_STYLE` | no | `true` (Blueprint; Supabase needs path-style) |
| `S3_SSE` | no | `none` (Blueprint; Supabase encrypts at rest itself) |
| `RATE_LIMIT_PER_MIN` | no | `120` (Blueprint) |
| `S3_ENDPOINT_URL` | no | Supabase step 1.3 |
| `S3_REGION` | no | Supabase step 1.3 |
| `SUPABASE_JWKS_URL` | no | Supabase step 1.2 (or use `SUPABASE_JWT_SECRET`) |
| `SUPABASE_JWT_ISS` | no | Supabase step 1.2 |
| `CORS_ORIGINS` | no | Netlify site URL(s), comma separated |
| `DATABASE_URL` | **yes** | Supabase step 1.1 |
| `S3_ACCESS_KEY_ID` / `S3_SECRET_ACCESS_KEY` | **yes** | Supabase step 1.3 |
| `SUPABASE_JWT_SECRET` | **yes** | only with legacy HS256 keys |
| `API_KEYS_JSON` | **yes** | optional: SHA-256 *hashes* of collector keys |
| `ANTHROPIC_API_KEY` (+ `AI_PROVIDER`, `AI_MODEL`) | **yes** | optional |

`REDIS_URL` must stay **unset**. Without it (and with `DATABASE_URL` set), job status is kept in Postgres.
Without `DATABASE_URL` too, it falls back to memory and is lost on restart.

**Netlify (web):** `NEXT_PUBLIC_INGEST_URL`, `NEXT_PUBLIC_SUPABASE_URL` and
`NEXT_PUBLIC_SUPABASE_ANON_KEY`. Leave all three unset for mock mode. They are built into the
bundle, so redeploy after you change them.

## Deploy

On GitHub, go to Actions, then **deploy-staging**, then **Run workflow**. Choose branch `main`
and `target = free`. Tick `migrate` only when the release adds files to `db/migrations/`.

1. `docker-build` builds every image, including `infra/render/Dockerfile`, and boots the staging
   image once with no Redis and no database to prove `/ready` answers in inline mode.
2. `migrate` (optional) runs `infra/migrate/migrate.sh` against Supabase. Each file runs once and
   is tracked in `public.schema_migrations`. Before you first tick it, check that table exists and
   lists the migrations already applied to Racklore. If it does not, the script would replay them all.
3. `deploy-render` calls the deploy hook. With `RENDER_API_KEY` set, it waits until the deploy is
   `live`. Then it smoke-tests `STAGING_API_URL/ready`, allowing for cold-start time.
4. `deploy-netlify` builds `apps/web` with the site's env vars and publishes it.

You can also deploy the API from the Render dashboard with **Manual Deploy**.

## Smoke test (about 3 minutes)

1. `curl https://<api>/health` returns `{"status":"ok"}`. Expect about 60 s if the service was asleep.
   After the first deploy with migration 0067, check Supabase has a `job_status` table.
2. `curl https://<api>/ready` returns `{"status":"ready","checks":["jobs"]}`.
3. Open the Netlify URL. You should see a sign-in screen, not sample data. Sign up or sign in
   (Supabase sends the email), then create a tenant.
4. Upload a **synthetic** L5X, for example `packages/parser/tests/fixtures/sample_controller.L5X`.
   The job should go from `queued` to `succeeded` and list devices.
5. In Supabase, go to Storage, then `documents`. A new object appears under `<tenant_id>/`.
6. In the Render logs, filter by the response's `X-Request-ID`. You should see the request and
   the job lines.

## Keep warm during plant hours

`.github/workflows/keep-warm.yml` pings `STAGING_API_URL/health` every 10 minutes while the plant is
working, so a tech never meets a cold start on shift. Outside the window it does nothing and the service
sleeps. It needs no secrets.

Set these **repository** variables (Settings, then Secrets and variables, then Actions, then Variables).
Repository level, not the `staging` environment: 144 runs a day would each create a deployment record.

| Variable | Default | Meaning |
|---|---|---|
| `STAGING_API_URL` | (none: the job does nothing) | The Render service URL. Same value as the staging variable; not a secret |
| `KEEP_WARM_TZ` | `America/Chicago` | The plant's IANA time zone. Daylight saving is handled; no cron edits |
| `KEEP_WARM_START_HOUR` | `5` | First local hour to keep awake (0-23) |
| `KEEP_WARM_END_HOUR` | `23` | Local hour it may sleep again (1-24). Lower than the start means an overnight window |

**The arithmetic** (Render: 750 free instance-hours a month per workspace; a sleeping service uses none):

| Window | Awake per day | Longest month (31 days) | Fits 750 h? |
|---|---|---|---|
| 05:00-23:00 (default) | 18 h + 0.25 h idle tail before sleep = 18.25 h | 565.75 h | yes, ~184 h left for off-hours visits and other free services |
| 06:00-18:00 (day shift) | 12.25 h | 379.75 h | yes |
| all day (0 to 24) | 24 h | 744 h | only for this one service, with 6 h to spare: not recommended |

Visits outside the window wake the service too and count against the rest. The workflow's first step
prints the month's figure and warns if a window would go over 750 h.

**Limits to know.** The cron is every 10 minutes because Render sleeps after 15; GitHub may delay a
scheduled run by a few minutes, and 10 leaves that margin. This repository is public, so Actions minutes are
free; a private repository would spend about 4,320 minutes a month on this (144 runs a day). GitHub pauses
scheduled workflows after 60 days without repository activity: re-enable it from the Actions tab.
Run it by hand (Actions, then keep-warm, then Run workflow) to check the variables.

## Server status in the web app

The footer shows the server's state: **Server up** with the last sync time, **Waking the server**, or
**Server not answering**. While the server is waking or down, pages show one line: "Showing data from
14:02, the last successful sync". In mock mode (no `NEXT_PUBLIC_INGEST_URL`) the footer says
**Sample data**. Code: `apps/web/features/server-status/` and `apps/web/lib/api/server-status.ts`.

## Roll back

- **API:** in Render, go to the service, then Events or Deploys, and choose **Rollback** on the
  previous deploy. The free tier keeps only the 2 most recent. For anything older, re-run the
  workflow from the older commit (Run workflow, then pick a tag or branch at that commit). Note
  that Render's deploy hook builds the service's branch.
- **Web:** in Netlify, go to Deploys, pick the previous deploy, and choose **Publish deploy**.
- **Database:** migrations only go forward. Write a new migration that reverses the change. Supabase backups are the last resort.
- **Stop everything:** suspend the service in Render (Settings, then Suspend). The Netlify site
  then shows API errors, so point visitors at the mock site.

## Troubleshooting

| Symptom | Look here |
|---|---|
| Render deploy fails at boot with `JOBS_INLINE_RUNNER ... cannot be loaded` | The image is not `infra/render/Dockerfile`. Check `dockerfilePath` |
| `/ready` is 503 with `failing: ["jobs"]` | The pool was shut down (process stopping). Render restarts it |
| Every request is 401 `AUTH_INVALID` | `SUPABASE_JWKS_URL` or `SUPABASE_JWT_ISS` points at the wrong project, or the project uses HS256 and needs `SUPABASE_JWT_SECRET` |
| Browser shows CORS errors | `CORS_ORIGINS` does not list the exact Netlify origin (scheme and host, no trailing slash) |
| Jobs fail with `STORAGE_NOT_CONFIGURED` | `S3_BUCKET` or the S3 endpoint vars are missing |
| Jobs fail with `JOBS_INLINE_BUSY` | More than 16 jobs at once. Wait and retry. This is the designed limit |
| A job ends `interrupted` (`JOB_INTERRUPTED`) | The service slept or restarted mid-job and the job was not safe to repeat. Upload again. Render logs show `JOBS_RECOVERED` with counts at start-up |
| A job stays `queued` forever | `job_status` is missing (migration 0067 not applied) so status fell back to memory, or `REDIS_URL` is set. Run the `migrate` option |
| The web app says "Waking the server" at 2 a.m. | Outside the keep-warm window. Expected; it loads in about a minute. Widen the window if night shifts need it (mind the arithmetic below) |
| Logs show `JOBS_RECOVERY_FAILED` at start-up | The database was unreachable at boot. The API still serves; jobs left from before stay as they were until the next restart |
| Web shows sample data | The `NEXT_PUBLIC_*` vars are missing on that Netlify site, or it was not redeployed after you set them |
| Free services suspended mid-month | 750 instance-hour cap or bandwidth limit reached. See Render's billing page |
