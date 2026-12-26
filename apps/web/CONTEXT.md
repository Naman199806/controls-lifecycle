# web

One job: the Next.js product: pages, line tabs and the generated API client.

## Reads
- The HTTP API only, through `lib/api/` types generated from `contracts/openapi.json`.
- Nav and tab tables: `components/shell/nav-items.ts`, `features/lines/tabs.ts`.

## Does
Renders screens per `app/<route>` with feature code under `features/<name>/`. Product words differ from route names: see [map/CONTEXT.md](../../map/CONTEXT.md).

`features/write-access/` (brief 328): `<Needs action="…">` switches off what the signed-in person may not change and says who can; pages that are all setup are listed in `logic.ts` `PAGE_GATES`, mixed pages wrap their setup forms. Never wrap floor work.
`features/add-files/` (brief 329) is `/add-data/files`, "Add your files": fixed rules say what a dropped file is (`detect.ts`), an in-memory handoff takes it to the screen that already reads it (`handoff.ts`, `useHandoff`), and `NameQuestions` asks "Is this the same line?" wherever a file's name differs from ours. A new importer needs a kind in `detect.ts` and a `useHandoff` call.

`features/admin-data/` (brief 303) is export, two-person deletion and retention: the cards on Settings > Security and the retention list on `/trust`. `features/manuals/`: a scanned page that looks like a table but gave no rows is named on its manual with why (`scan-logic.ts` `unreadNotice`, brief 348).

`features/ai-switch/` (brief 321): the AI features card on Settings > Security and the "AI is off" banner in the shell.

`features/machine-card/` (brief 309) is the shared card popover for one machine (`MachineCard`), used from the plants list and by the line maps.

`features/layout-editor/` (briefs 311, 349) is `/lines/[id]/layout-editor`: draws the line's floor, autosaves drafts and publishes (307). A save made over a draft someone else saved meanwhile is refused, and the person keeps theirs as a new draft or loads the other (324). 768 px and up edits (mouse or finger); phones view. Picking and arranging (brief 350) is pure logic in `arrange.ts` (several items, line up, copy, lock, sizing), `guides.ts` (snapping) and `say.ts` (screen reader words). A drag does not redraw the floor: the picked items ride a layer over it (`layers.tsx`), which keeps 260 items at 30 frames a second (`tests/browser/specs/layout-drag.perf.spec.ts`).
The floor fills the screen; a bar at what is picked (`picked.tsx`) holds what can be done to it; a belt's flow settings open by picking it; versions, floor size, snap, the length unit and all numbers are behind More (`panel.tsx`). Checks run on the drawing as it is (`logic.ts` `liveChecks`): overlap and outside the floor stop publishing, as on the server, the rest is advice. Lengths are metres or feet and inches per browser (`units.ts`, `use-unit.ts`); millimetres only in the numbers panel. Saving is `use-saving.ts`, gestures `canvas.tsx` with the maths in `view.ts`. `?sample=N` (offline build) opens a made-up long line.
Brief 352: machines land at their best known size with its source (`sizes.ts`, `use-sizes.ts`), guesses stay marked and counted, shapes and floor parts are drawn over the canvas (`overlay.tsx`, `art.ts`), and a sister line's layout can be the start (`copy-line.ts`). Brief 351: a belt is a flow link drawn by a conveyor item (`link.belt`: that item, a width, kept corners). It is pulled from a dot on a picked machine's side (or "Belt to"), re-routed after every change (`belts.ts`, the way itself in `route.ts`: straight, else square corners around machines and walls), splits when a machine is dropped on it, and is reversed with its link. Loose conveyors of an old drawing are only offered "Attach". Offline, the line map shows what was published in the editor in this session. Brief 353: "See in 3D" draws the draft with the real 3D stage beside the floor (`draft-3d.tsx`, lazy); Publish shows what changes first (`compare.ts`, `publish-dialog.tsx`) or sends it to someone who may publish; versions can be named, compared and printed to scale (`versions.tsx`, `compare-view.tsx`, `print-view.tsx`), all loaded when first used. An item under 48 px on screen has no handles.

`features/layout-import/` (brief 317) is that page's "Import floor plan": upload a DXF, match footprints, set the scale, open the result as a draft (unticked footprints stay in the drawing behind); large drawings are a job you can leave and return to. It also draws the plan faintly behind the editor and the 2D map (`use-floor-plan.ts`).

`features/draft-layout/` (brief 343) is `/lines/[id]/draft-layout` for a line with no floor plan: the order step, "Use this draft", confirming sizes, and the "Draft: not to scale" notice (`notice.tsx`, shown by the line tabs on the map, 3D view and editor, on the floor TV and on the plant map). The picture to trace is `features/layout-import/picture.tsx`.
`features/line-map/` (brief 310) is `/lines/[id]/map` (Equipment › Line map; `?kiosk=1` for a floor TV): the published layout and `/lines/{id}/live` drawn as SVG, a list on phones. The "holding the line back" mark is `features/line-map/state.ts` (active-period method). Read-only.
A stopped machine's card there (brief 344, `fix-card.tsx`) shows the earlier fixes, the part and where it is, the first step from an approved source, "I'm on it" (a mark on the map and floor TV), closing with the cause, and Ask. With no signal it waits in the offline queue (kind `machine_help`).

`features/map-overlays/` (brief 313) is the overlays (minutes lost, PM due, data health, constraint) and the shift replay, shared by the 2D map and the 3D view: the rules are pure (`overlays.ts`, `replay.ts`), `useMapOverlays` holds the state and `OverlayControls` draws the switches. A view draws `marks` on its machines and, while `frame` is set, that past moment instead of the live line.

`features/line-3d/` (brief 312) is `/lines/[id]/3d` (Equipment › 3D view): the same layout raised to its heights with three.js (loaded only there), sharing the 2D map's states, constraint rule (`use-line-map.ts`) and machine card. A device without WebGL2, or a weak one, gets the 2D map. A machine's own GLB model wins (`models.ts`, read by `machine-models`), tipped and turned as its card set it; otherwise it is a shape of its kind built from simple parts (`shapes.ts`, brief 338; unknown, and every machine on a weak device, is a plain block). Machines are neutral; the state is a stack light and a floor outline, with its word on the label. Shapes are instanced per kind and merged by material (at most about 30 draw calls, whatever the line's length), it draws only when the picture changes, and on a slow device the labels are put away while the view moves. Around the machines (brief 339, `surroundings.ts`, pure): walls, guarding, doors, columns and aisles only where the published layout has a wall or area saying so by name, or the floor plan behind it marks the line's layer; conveyors are a belt, rails and legs along their footprint; walls and machines of 2 m and more fade when they stand between the camera and what is looked at. A capable device gets a concrete floor with soft shadows painted once into one texture (`floor.ts`, no shadow pass); a weak one keeps plain blocks and a grid. Looks: light, dark and high contrast (`?look=contrast`, also on the 2D floor TV), from the person's choice or the device; the address wins. Read-only.

Both maps share `features/line-map/line-view.tsx` (brief 340): areas for lines over 12 machines (`areas.ts`: a fixed rule from the product links and distance, approved by the line owner through `areas-editor.tsx`), labels only for what matters and never over each other (`focus.ts`, `arrange.ts`), the strip of every machine, Go to the problem, Find a machine and the machine's card beside the picture, with `?area=` and `?machine=` in the address. `?sample=N` (offline build) draws a made-up line.

`features/line-areas/` (brief 346) is the one area filter: `use-line-area.ts` keeps `?area=` in the address, `area-filter.tsx` draws the picker and the "filter is on" bar, `area-numbers.tsx` the table on the KPI page, `my-area-card.tsx` the default on My overview. Every filtered count is labelled "<area>, n of m machines". A page that loads numbers waits for `ready`.
`features/floor-mode/` (brief 304) applies glove mode and the glare theme to the floor pages outside `/floor` (my work, capture, handover, the capture sheet) and holds the language/glove/glare card on Me › Settings. Brief 319: signed in, those three are the person's account (`account.ts`, mounted in the shell by `account-sync.tsx`) and the browser is only a cache. Floor-page words live in `messages/{en,es}.json` (merged with `lib/i18n/`); the app shell's live in `messages/shell/` and are read with `useShellT` so no other words travel on every page. `npm run export:spanish` writes the review sheet `docs/spanish-review.csv`. `i18n-coverage.test.ts` fails on a new English-only string in any file it lists, so add new floor-page files to that list. Pure logic takes `t: Translate`, English by default, and stored ticket text stays English. Languages (brief 348): English is bundled and is the fallback. Spanish is one file, `/i18n/es.json` (`app/(files)/`, built from the three catalogs by `lib/i18n/words-es.ts`), loaded only when chosen: the script in `lib/i18n/early.ts` asks for it from the head of the page, `es-words.ts` holds it, and `public/sw.js` keeps it so the floor app switches and reopens in Spanish with no signal. `useLocale().locale` is what is on screen (English until the words arrive), `chosen` is the person's pick. Never import `words-es` or `all` from a page or the shell; tests and scripts that need Spanish import `lib/i18n/all`.
`features/pilot-command/` (brief 306) is `/admin/pilot-command`: one page per pilot for Racklore staff. It only words what the API returned; the note is edited and copied by a person.
`components/shell/bare-page` (brief 324): every `data-bare-page` element holds `<BarePage />`, which marks the body so the shell chrome hides.

`features/plant-map/` (brief 316) is `/plants/[id]/map` (the plant's Map tab, linked from the portfolio): every line on the plant's CAD floor plan by state (`/plants/{id}/map/live`) and OEE, a list on phones, and the plan import. A line opens its line map.

`features/machine-models/` (briefs 314, 318) is a machine's 3D model: the "3D model" card on the machine page (`model-card.tsx`: upload STEP/IGES, converting/ready/failed, preview, tip, turn, replace, remove; hidden where the page is read-only), the line's list of models and built-in shapes under the 3D view (`line-list.tsx`), `getMachineModels` for that view, and each machine's shape (brief 338: the rule in `shape.ts`, the card's choice in `shape-field.tsx`, read by `shape-api.ts`). Offline it runs on sample data (`mock.ts`).

`lib/auth/auth-provider.tsx` registers the token source when it loads, not in an effect, so a page's first requests are signed (brief 325).

## Writes
Browser requests to the API. No direct database access.

## May import
Not a Python package, so `.importlinter` does not cover it. Rule from `docs/ARCHITECTURE.md`: talk to the API through the generated client only.
(From `.importlinter`; `lint-imports` in the CI job `boundaries` enforces it.)

## Checked by
CI job `web` (lint, unit tests with coverage, build) in `ci.yml`; browser specs in `.github/workflows/ci-browser.yml` (`browser-mock`).
Next.js here has breaking changes: read [AGENTS.md](AGENTS.md) in this folder first.

See also: [map/AGENTS.md](../../map/AGENTS.md) (what a change here hits), [docs/ARCHITECTURE.md](../../docs/ARCHITECTURE.md).

Jobs (briefs 330, 335): a member with no job is told who can give one (`features/personas/no-job-notice.tsx`). `features/personas/jobs.ts` (operator to controls, mirrors `store.tenants`), the invite and team table in `features/line-members/`, and `features/home/operator-home.tsx` (their line, the current stop, the handover).
