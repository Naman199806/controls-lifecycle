# 299 An engineer's first day

Why: when engineers join to take over, they must run the whole platform and make a first change on day one. Today setup is spread across quickstart, READMEs and CI files, and Windows needs special steps.

Own: `.devcontainer/**`, `Makefile`, `scripts/dev/**`, `docs/onboarding/**` (new), `map/` links to it.

1. **One command:** `make dev` (and a devcontainer for VS Code/Codespaces) starts Postgres with migrations and the demo seed, the API, the worker, plantsim streaming a sample line, the collector reading it, and the web app. Works on macOS, Linux and Windows (WSL), with a check script that says exactly what is missing.
2. **`make test-fast`** runs what a PR touching one package needs, picked from the changed files (the same choice CI makes).
3. **First-day guide** (`docs/onboarding/first-day.md`): the 30-minute tour (AGENTS.md, then map, then one flow end to end in the running app), how a brief becomes a PR, how to read CI, who decides what (rules decide, AI explains), the hard rules.
4. **First-week exercises:** 5 small real tasks with known answers (add a stop reason, add a KPI with a cited source, add a tag mapping rule, add a page with access row, add a webhook event), each checked by a test.
5. **Test:** CI runs `make dev` headless in the devcontainer and waits until web, API and live data are healthy.

Done means: your own unit tests, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. Every new page needs its route, access-matrix row and a link from somewhere. Synthetic data only, labelled as sample. Update the matching `map/` card and `CONTEXT.md` when you change what a folder reads or writes. Normal PR; then read CI with gh, fix and push until green. Report under 200 words.
