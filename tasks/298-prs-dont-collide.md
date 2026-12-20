# 298 Parallel PRs don't collide

Why: every wave, 3-5 PRs conflict on the same files: `tests/browser/playwright.config.ts` (one testMatch list), `contracts/openapi.json` and `apps/web/lib/api/schema.d.ts` (generated), the API router list in `services/api/src/api/main.py`, and the two access inventories. Integration time goes to merge conflicts, not bugs.

Own: `tests/browser/playwright.config.ts`, `services/api/src/api/main.py` (router registration only), `services/api/tests/*inventory*`, `.gitattributes`, `.github/workflows/ci.yml` (generated-file check), `scripts/`.

1. **Browser projects from the spec files:** each spec declares its project with a tag or filename suffix (`.demo.spec.ts`, `.mock.spec.ts`); the config globs instead of listing names. Same tests run in the same projects (prove it: list before and after).
2. **Routers register themselves:** a router registry (one line per route module, sorted, or discovery of `routes/*.py` exporting `router`) so adding a route never edits one long line. Startup fails loudly on a module that defines no router.
3. **Inventories per route file:** split the read-access and permission inventories into one small JSON per route module (`services/api/tests/inventory/<module>.json`); the tests merge them.
4. **Generated files:** mark openapi.json and schema.d.ts `linguist-generated` with a merge driver note; CI regenerates them and fails only if the committed copy differs, with the exact command to fix.
5. **Test:** a script simulates two branches each adding a route and a spec, and merges them with no conflict.

Done means: your own unit tests, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. Every new page needs its route, access-matrix row and a link from somewhere. Synthetic data only, labelled as sample. Update the matching `map/` card and `CONTEXT.md` when you change what a folder reads or writes. Normal PR; then read CI with gh, fix and push until green. Report under 200 words.
