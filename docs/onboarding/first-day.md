# An engineer's first day

You join to take over. By tonight you should have run the whole platform on your machine, followed one number from a
machine to a screen, and made a first change. Everything here is sample data; the line is **simulated**; nothing writes
to a plant system.

## 0. Set up (15 minutes, once)

You need Python 3.12, Node 22 and either Docker or a Postgres 16 you can write to (`DATABASE_URL`). On Windows run
`make` in WSL 2.

```bash
python3.12 -m venv .venv && source .venv/bin/activate     # Windows without WSL: py -3.12 -m venv .venv
make dev-check        # says exactly what is missing, with the fix for each
make dev-install      # every package editable, plus npm ci in apps/web
make dev              # the whole platform
```

Prefer a ready-made machine? Open the repo in VS Code ("Reopen in Container") or a Codespace: `.devcontainer/` brings
Python, Node, Postgres and Redis, then `make dev`.

`make dev` starts, in order: Postgres (+ Redis), every migration and the demo seed, the API on :8000, the worker
(real Celery when Redis exists, otherwise inside the API), the **sample line** (plantsim's OPC UA server, simulated) read
by the real collector connection, and the web app on :3000. It stops with Ctrl-C. Logs are in `.dev/logs/`.

Sign in: open <http://localhost:3000/login>, enter `demo.owner@lakeside-bottling.example`, then run `make dev-link` in a
second terminal and open the one-time link it prints. (A stand-in for Supabase Auth is running; there is no mailbox.)

## 1. The 30-minute tour

| Minutes | Do | You learn |
|---|---|---|
| 0-5 | Read [AGENTS.md](../../AGENTS.md): the folder table and "how work flows". | Where everything lives; one folder, one job. |
| 5-12 | Read the [system map](../../map/AGENTS.md): the vocabulary line, then the `live-data` cluster and the [live-data flow](../../map/processes/live-data-flow.md). | The nouns (stop, asset, alert vs alarm) and what a change hits. |
| 12-30 | **Follow one flow in the running app** (below). | How a value on a PLC becomes a number a manager trusts. |

### The flow: a jam on the sample line becomes a stop and a KPI

1. **Source.** `scripts/dev/live_line.py` runs plantsim's OPC UA server (`services/plantsim/`). About once a minute the
   simulated Filler jams (fault code F12 or F07) for 10-20 seconds, then runs again.
2. **Collector.** `services/collector/` reads the confirmed signal map (read only: addresses to read, never a value to write)
   and uploads through the API with a key that can only ingest.
3. **See the connection.** In the app open *Settings > Integrations > Connections*
   (`/settings/integrations/connections`). "Sample line (simulated)" is on; open it to see its signals, last values and health.
4. **See the stop.** Open the demo plant's Filler line, then its *Live* tab (`/lines/<id>/live`). Wait for a jam: it shows as
   a stop with the PLC's fault code as the reason.
5. **See the number.** Open the line's *KPIs* tab. Availability and OEE come from the stop log through fixed rules in
   `packages/rules/`, each with a cited source ([KPI library](../../packages/rules/README.md)). Click the number's
   explanation: AI explains, the rule decides.
6. **See what changed it.** Open `.dev/logs/api.log` and find the `POST .../collector/signals` request that carried the jam.

If a step does not show what is described, that is a bug in this guide: fix it in your first PR.

## 2. How a brief becomes a PR

1. The lead architect writes `tasks/NNN-name.md`: why, the files it owns, numbered steps, what done means.
2. One workspace (one agent or one engineer) builds one brief on its own branch: tests first, only the files the brief owns.
   A change needed elsewhere goes under **Integration notes** in the PR description, not into someone else's file.
3. Commit, push, open a normal (not draft) PR to `main` with `gh pr create`. The body says what you built, how many tests,
   the integration notes and open questions.
4. CI runs on GitHub. Fix what is yours and push again. The lead integrates and merges; nothing merges red.

Before you push, `make test-fast` runs only what your changed files need (the same choice CI makes: one job per package).

## 3. How to read CI

```bash
gh pr checks            # one line per job: pass, fail, pending
gh run list --branch "$(git branch --show-current)" --limit 5
gh run view <run-id> --log-failed       # only the failing steps
```

| Job family | Where it is defined | Run it locally with |
|---|---|---|
| One job per package or service (`parser`, `rules`, `api`, `store`, ...) | `.github/workflows/ci.yml` | `make test-fast` |
| Browser specs and the real-stack journeys | `.github/workflows/ci-browser.yml`, see [real-stack tests](../runbooks/real-stack-tests.md) | `npx playwright test <spec> --workers=1` in `tests/browser` |
| Import boundaries (`boundaries`) | `ci.yml` | `lint-imports` |
| System map links | `.github/workflows/map.yml` | `python -I map/_tools/links.py .` |
| `make dev` runs headless in the devcontainer | `.github/workflows/dev-up.yml` | `make dev-ci` |

Read the **first** red step, not the last: later failures are usually its echo. A test that goes red on unrelated branches
and green on rerun is a flake: say so in the PR rather than hiding it.

## 4. Who decides what

- **Rules decide.** Anything that says a part is safe to install, a KPI value, or a verdict is a deterministic rule with a
  cited source in `packages/rules/`. No LLM in parsers, matchers or verdicts.
- **AI explains.** `packages/ai` proposes and explains; it never says a part is compatible. Every AI feature takes an
  `LLMClient`; tests use `FakeLLM`, never the network.
- **People approve.** Controlled changes need the roles in the [permission matrix](../permissions.md); an admin can only tighten it.
- **The lead integrates.** You own the files in your brief; everything else is the lead's.

## 5. The hard rules

Full text in [CLAUDE.md](../../CLAUDE.md). The ones that bite on day one:

1. **Read-only toward plant systems, always.** No code that writes to a PLC, MES or CMMS.
2. **Never commit customer files.** Fixtures are synthetic; `*.ACD` and `customer-data/` stay out.
3. **Untrusted XML goes through `defusedxml`.**
4. **Tests first**, your own tests only before you finish; CI runs the rest.
5. **Python 3.12.** On Windows `python` may be the Store stub: use `py -3.12`.

## 6. Your first week

Five small tasks with known answers, each checked by a test. Do one a day. They run on sample code that mirrors the real
files, so you can break nothing; each task names the real code to read, and your first real PR comes after.

| # | Task | Check |
|---|---|---|
| 1 | [Add a stop reason](exercises/1-stop-reason/TASK.md) | `make first-week N=1` |
| 2 | [Add a KPI with a cited source](exercises/2-kpi-with-source/TASK.md) | `make first-week N=2` |
| 3 | [Add a tag mapping rule](exercises/3-tag-mapping-rule/TASK.md) | `make first-week N=3` |
| 4 | [Add a page with its access row](exercises/4-page-with-access-row/TASK.md) | `make first-week N=4` |
| 5 | [Add a webhook event](exercises/5-webhook-event/TASK.md) | `make first-week N=5` |

Each folder holds `workbook.py` (you edit it), `check.py` (the test) and `solution.py` (the known answer: look after you
tried). CI proves the starter fails and the answer passes, so a check can never go stale silently.

## When something does not start

Run `make dev-check`; it names the missing piece. Then `.dev/logs/<name>.log`. Port in use: is `make dev` already running
(`make dev-down` stops the Docker Postgres and Redis)? Still stuck: the older [quickstart](../quickstart.md) shows the
Docker-only route.
