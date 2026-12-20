# Deploy runbook: local stack and staging

> Staging deploys are manual (`workflow_dispatch` on the deploy workflow). For the zero-cost staging setup
> (Render/Koyeb free tier, inline jobs, Supabase Storage) follow [deploy-free.md](deploy-free.md).

## Local: one command

```sh
make up        # postgres, redis, one-shot migrate, api (:8000), worker, web (:3000)
make down      # stop (volumes kept; `docker compose -f infra/docker-compose.yml down -v` wipes them)
make test      # every Python suite + web tests
```

`migrate` applies `db/migrations/*.sql` once each (tracked in `public.schema_migrations`) and
exits 0; api and worker start only after it succeeds. Locally it also loads
`infra/migrate/supabase_shim.sql`, a stand-in for Supabase's `auth` schema and roles. The shim
is never used against real Supabase. Put local overrides in a git-ignored `.env`
(`POSTGRES_PASSWORD`, `ANTHROPIC_API_KEY`, ...). Without `SUPABASE_JWT_SECRET` and with
`APP_ENV=dev`, the api runs in dev auth mode.

## Image size targets

| Image  | Target   | Checked by |
|--------|----------|------------|
| api    | < 350 MB | `docker-build` job (warning in the step summary) |
| worker | < 350 MB | same |
| web    | < 200 MB | same; needs `output: "standalone"` in `next.config.ts` |

## Staging topology

| Piece    | Host                      | Deployed by |
|----------|---------------------------|-------------|
| api      | Fly.io (`infra/fly/fly.api.toml`)    | `deploy-api` job |
| worker   | Fly.io (`infra/fly/fly.worker.toml`) | `deploy-worker` job |
| web      | Vercel (Root Directory `apps/web`)   | `deploy-web` job |
| Postgres | Supabase                  | `migrate` job (runs before both Fly deploys) |
| Redis    | Upstash (or Fly Redis)    | set by hand, see below |

The workflow is `.github/workflows/deploy-staging.yml`. On every PR that touches a Dockerfile or
the code baked into an image, `docker-build` builds all three images. It needs no secrets. On push
to `main`, the deploy jobs also run, but only when the repo variable `STAGING_ENABLED` is
`true`. Until then they show as skipped.

## One-time account setup

1. **Supabase.** Create a project. Note the project ref and the database password. Under
   Settings, then Database, copy the *session pooler* connection string. Under Settings, then
   API, copy the JWT secret, or use the JWKS URL if you use asymmetric keys.
2. **Upstash.** Create a Redis database in the same region as Fly. Copy its `rediss://` URL.
3. **Fly.io.** Create both apps, matching the `app` names in the toml files (region `iad`;
   change both to suit), then create the deploy token:
   ```sh
   fly apps create controls-lifecycle-api-staging
   fly apps create controls-lifecycle-worker-staging
   fly tokens create org        # becomes the FLY_API_TOKEN secret
   ```
   Runtime secrets go on the apps, never in the repo. Values come from steps 1 and 2:
   ```sh
   fly secrets set --app controls-lifecycle-api-staging \
     DATABASE_URL=... REDIS_URL=... SUPABASE_JWT_SECRET=... API_KEYS_JSON='[...]' \
     ANTHROPIC_API_KEY=...
   fly secrets set --app controls-lifecycle-worker-staging \
     DATABASE_URL=... REDIS_URL=... ANTHROPIC_API_KEY=...
   ```
   `APP_ENV` and `LOG_LEVEL` are in the toml `[env]` blocks. Set `AI_PROVIDER` and `AI_MODEL`
   with `fly secrets set` if you need them. There is no Fly volume yet, so `DOCUMENT_ROOT` storage
   is ephemeral on staging. `API_KEYS_JSON` holds SHA-256 *hashes* of collector keys, never
   the keys.
4. **Vercel.** Import the repo and set Root Directory to `apps/web`. Set `NEXT_PUBLIC_INGEST_URL`
   to the Fly api URL for the Preview environment. Then run `vercel link` locally and read
   `.vercel/project.json` for the org and project IDs. Create a token under Account, then
   Tokens.

## GitHub settings (Settings → Secrets and variables → Actions, environment `staging`)

| Kind     | Name | Used by |
|----------|------|---------|
| secret   | `FLY_API_TOKEN` | deploy-api, deploy-worker |
| secret   | `STAGING_DATABASE_URL` | migrate (Supabase connection string, including its password) |
| secret   | `VERCEL_TOKEN`, `VERCEL_ORG_ID`, `VERCEL_PROJECT_ID` | deploy-web |
| variable | `STAGING_ENABLED` = `true` | turns the deploy jobs on |
| variable | `STAGING_WEB_DOMAIN` (optional) | deploy-web aliases the deployment to it |

Set `STAGING_ENABLED` last, after every secret above exists. To pause staging deploys, set it
to `false`.

## What a deploy does

1. `docker-build` builds the api, worker and web images and reports their sizes.
2. `migrate` runs `infra/migrate/migrate.sh` against Supabase. Each new
   `db/migrations/*.sql` runs once, in order, inside a transaction. A failing migration stops
   the deploy before any code ships.
3. `deploy-api` and `deploy-worker` run `flyctl deploy --remote-only` from the repo root, with
   each service's Dockerfile and `Dockerfile.dockerignore`. Fly rolls the deploy and waits for
   health checks.
4. `deploy-web` builds on the runner and deploys the prebuilt output to Vercel (the preview
   environment), aliased to `STAGING_WEB_DOMAIN` if that is set.

Migrations must stay backward compatible with the code still running: add first, remove in a
later release. The old api keeps serving while the new one rolls out.

## Rehearse, migrate safely, roll back (brief 287)

| What | Workflow / command | When |
|---|---|---|
| Rehearsal: build web and API for this commit and the previous release, migrate, smoke 10 routes, roll back | `deploy-rehearsal` (target `rehearsal`) | every PR touching `deploy/`, `infra/migrate/` or an image |
| Staging check: migrate the staging database, smoke 10 routes of the live site | `deploy-rehearsal` (target `staging`) | by hand, before and after a deploy |
| Migration lint + 30 s limit on the load seed | `deploy-migrations` | every PR touching `db/migrations/` |
| Restore drill | `deploy-restore-drill`, see [restore.md](restore.md) | nightly |
| Rollback of web and API | `deploy-rollback`, or `python deploy/release.py rollback` | when a release is bad |

Staging secrets are **repository** secrets and variables the owner sets, never committed: secret `STAGING_DATABASE_URL`,
`RENDER_API_KEY`, `NETLIFY_AUTH_TOKEN`, `NETLIFY_SITE_ID`; variables `RENDER_SERVICE_ID`, `STAGING_API_URL`, `STAGING_WEB_URL`.

**The ten routes** (`python deploy/staging_smoke.py --api URL --web URL`): API `/health`, `/ready`, `/plants`; web `/`,
`/login`, `/plants`, `/lines`, `/machines`, `/my-work`, `/reports`. A page is up when it answers 200 or sends the visitor to
sign in; a 5xx or silence fails.

### Safe migrations

The old release keeps serving while the new one rolls out, so a new migration may only add. `python deploy/migration_check.py lint`
(CI: `deploy-migrations`) fails a PR that adds `DROP TABLE`, `DROP COLUMN`, a rename, a column type change, `SET NOT NULL`,
`DROP SCHEMA` or `TRUNCATE`, or that edits, renames or deletes a migration already on `main`. The way through is two steps,
in two releases:

1. **Expand** (release N): add the new column or table, write to both, backfill. Nothing is removed.
2. **Contract** (release N+1 or later, after the code stopped using the old shape): the drop migration starts with
   `-- contract: 0123_the_expand_migration.sql`. The check requires that file to be already on `main`.

Each new migration is also applied to the base schema loaded with the 274 load seed and must finish in **30 s** or less
(`python deploy/migration_check.py time ...`; PRs use the 0.1 seed, a manual run defaults to the full year). Over the limit:
split it, or backfill in batches from a job.

### Rollback (one command)

```sh
RENDER_API_KEY=... RENDER_SERVICE_ID=... NETLIFY_AUTH_TOKEN=... NETLIFY_SITE_ID=... \
  python deploy/release.py rollback            # add --dry-run to only print the plan
```

or run **deploy-rollback** from the Actions tab (dry run is the default tick; untick it to act; it smokes the 10 routes after).
It points the API at the previous Render deploy that went live and restores the previous Netlify production deploy.
Credentials come from the environment only and are never printed. The database is left alone: because migrations are
backwards-compatible for one release, the previous build runs on the new schema.

The **rehearsal** job proves this on every relevant PR: previous release up, migrate to the new schema, old release still passes
10/10, new release up, `python deploy/release.py rollback --backend docker`, 10/10 again and the running images are the previous ones.
Fly (paid shape) keeps its own commands: `fly releases --app <app>` then
`fly deploy --app <app> --image <previous image ref> --config infra/fly/fly.<svc>.toml`.

- **database:** migrations are forward-only; a bad one is undone by a new migration. Restore from a dump is the last resort ([restore.md](restore.md)).
- **stop the line:** set `STAGING_ENABLED=false`. Merges to main keep building but stop deploying.

## Troubleshooting

- Deploy jobs are skipped: `STAGING_ENABLED` is not `true`, or the run came from a PR. Deploys run on push to main only.
- `migrate` fails on `auth.uid()` or roles: the target is not Supabase. Plain Postgres needs `SUPABASE_SHIM=1` (local only).
- An image is over its target: check that the service's `Dockerfile.dockerignore` excludes `node_modules`, `.venv` and tests.
