# web

One job: the Next.js product: pages, line tabs and the generated API client.

## Reads
- The HTTP API only, through `lib/api/` types generated from `contracts/openapi.json`.
- Nav and tab tables: `components/shell/nav-items.ts`, `features/lines/tabs.ts`.

## Does
Renders screens per `app/<route>` with feature code under `features/<name>/`. Product words differ from route names: see [map/CONTEXT.md](../../map/CONTEXT.md).

`features/machine-card/` (brief 309) is the shared card popover for one machine (`MachineCard`), used from the plants list and by the line maps.

`features/layout-editor/` (brief 311) is `/lines/[id]/layout-editor`: corrects the line's drawing, autosaves drafts and publishes (307). Desktop edits; phones view.
`features/line-map/` (brief 310) is `/lines/[id]/map` (Equipment › Line map; `?kiosk=1` for a floor TV): the published layout and `/lines/{id}/live` drawn as SVG, a list on phones. The "holding the line back" mark is `features/line-map/state.ts` (active-period method). Read-only.

## Writes
Browser requests to the API. No direct database access.

## May import
Not a Python package, so `.importlinter` does not cover it. Rule from `docs/ARCHITECTURE.md`: talk to the API through the generated client only.
(From `.importlinter`; `lint-imports` in the CI job `boundaries` enforces it.)

## Checked by
CI job `web` (lint, unit tests with coverage, build) in `ci.yml`; browser specs in `.github/workflows/ci-browser.yml` (`browser-mock`).
Next.js here has breaking changes: read [AGENTS.md](AGENTS.md) in this folder first.

See also: [map/AGENTS.md](../../map/AGENTS.md) (what a change here hits), [docs/ARCHITECTURE.md](../../docs/ARCHITECTURE.md).
