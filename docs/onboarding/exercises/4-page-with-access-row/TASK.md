# Exercise 4: add a page with its access row

**Task.** Add the page `/first-day` ("First day") for every role, and link it from `/help`, so a person can reach it
by clicking from Home.

**Why it matters.** In the product a page without a route entry, an access-matrix row and a link is a page nobody can
use (or one that everybody can, by accident). New web routes also need the lead-owned nav files updated; say so in your PR
under "Integration notes" instead of editing them.

**Real code to read first:** `docs/navigation.md`, `docs/module-map.md`, `docs/permissions.md`, `apps/web/components/shell/nav-items.ts`.

**Check.** `make first-week N=4`. **Known answer.** `solution.py`.
