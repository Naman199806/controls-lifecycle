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

## Rollback

- **api / worker:** `fly releases --app <app>` lists releases. Roll back with
  `fly deploy --app <app> --image <previous image ref> --config infra/fly/fly.<svc>.toml`.
- **web:** `vercel rollback <previous deployment url>`, or point the alias back with
  `vercel alias set <previous url> <STAGING_WEB_DOMAIN>`.
- **database:** migrations are forward-only. Write a new migration that undoes the change and
  push it. Supabase PITR or daily backups are the last resort.
- **stop the line:** set `STAGING_ENABLED=false`. Merges to main keep building but stop deploying.

## Troubleshooting

- Deploy jobs are skipped: `STAGING_ENABLED` is not `true`, or the run came from a PR. Deploys run on push to main only.
- `migrate` fails on `auth.uid()` or roles: the target is not Supabase. Plain Postgres needs `SUPABASE_SHIM=1` (local only).
- An image is over its target: check that the service's `Dockerfile.dockerignore` excludes `node_modules`, `.venv` and tests.
