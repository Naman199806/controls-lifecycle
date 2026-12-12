# 172 Ready to host the API the day the account exists

Why: pilots need the API hosted (the demo runs on sample data only). The founder is creating the hosting account; everything else must be ready so that hosting takes one hour, not a week.

Own: `infra/render/render.yaml`, `docs/runbooks/deploy-free.md` (or a new `docs/runbooks/first-deploy.md`), `scripts/smoke_hosted.py` (new), `.github/workflows/deploy-staging.yml` only for a manual-dispatch smoke step.

1. Check `render.yaml` against the current API and worker: start commands, health check path, env var names (names only, never values), Python 3.12, region `virginia`, the free or starter plan.
2. Runbook, step by step for a non-engineer: create the service from the blueprint, set each env var (where its value comes from: Supabase dashboard, Netlify), point the web app's API URL at it, run the smoke script, roll back.
3. `scripts/smoke_hosted.py --base-url ...`: health, auth required on a tenant route, one read-only route with a test tenant, CORS from the Netlify origin. Exits non-zero with a plain reason.
4. Workflow: a `workflow_dispatch` job that runs the smoke script against a URL given as input.

No secret values anywhere; no change to billing or repo settings. Done means: smoke script unit-tested against a local API (`pytest tests/e2e` style), runbook reviewed for missing steps. Normal PR. Report under 200 words.
