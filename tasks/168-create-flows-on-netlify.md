# 168 Every "create" button opens what it created, on the hosted demo

Why: on racklore-demo.netlify.app, "Start project" (migration) changed the URL to the new id but the page never came; Next's in-app fetch for the new dynamic id was aborted on Netlify (PR #210 fixed that one button with a full page load). Every other button that creates a record and then goes to its page may have the same bug. A plant manager who clicks "create" and sees nothing stops trusting the product.

Own: the components that create and navigate (find them: `router.push(` / `router.replace(` to a path built from a just-created id under `apps/web/features/**`), a shared helper `apps/web/lib/open-created.ts`, browser specs under your own names.

1. List every flow that creates a record and navigates to it (pilot, plan, work order, project, report, review, line, machine, anything). Put the list in the PR description.
2. Tests first: one browser spec per flow (mock project) asserting the new page actually renders its heading and no button stays busy, plus reload of that URL still shows the record (sample data: persist created records in `sessionStorage` the way `features/migration/center-mock.ts` does).
3. Fix with one helper `openCreated(href)` = full page load (`window.location.assign`), used by every such flow. Leave ordinary links to existing pages alone.

Done means: web tests, tsc, lint, your specs plus the specs for pages you touched pass (`--workers=1`). Normal PR (`gh pr create`, not draft). Report under 200 words.
