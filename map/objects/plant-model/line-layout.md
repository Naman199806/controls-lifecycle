---
type: object
cluster: plant-model
universe: live
status: verified
verified: 2026-12-20 @ ffa4e2a4
description: A line drawn to scale in millimetres, versioned; the 2D map, 3D view, editor and CAD import share it.
entity: db/migrations/0307_line_layout.sql
---

# Line layout

One drawing per line, kept as versions: footprints of machines, conveyors, zones, labels and walls, and the links between them.

## Why this shape

Stored once so every view draws the same floor. A published version is never edited, so restore is a copy and history says who did what. Autosave writes over the person's own newest draft (brief 317) instead of adding a version each time. A draft counts its saves (`revision`), and a save says which one it saw; if someone saved since, it is refused (`STORE_DRAFT_CHANGED`) and the editor offers to keep mine as a new draft or load theirs (brief 324).

## Shape

- `line_layout` (one row per version: draft or published, bounds, origin, background), `layout_item`, `layout_link`.
- Current = the published version with the latest `published_at`.
- `layout_item.locked` (`db/migrations/0350_layout_lock.sql`, brief 350): the editor will not move, size, turn or remove a locked item. The floor-plan import locks walls and columns. It is a guard against slips, not a permission: the API saves whatever drawing it is sent.
- Footprint points are as drawn, in mm; `rotation_deg` is already applied to them.
- Rules: a broken drawing is not saved; bounds and machine overlap above 5% stop a publish only.

Citations: `db/migrations/0307_line_layout.sql:11`; `packages/rules/src/rules/layout_checks.py:1`; `packages/store/src/store/layout.py:1`; `services/api/src/api/routes/layout.py:1`

## Connected to

- **owned-by:** [line](../plant-model/line.md)
- **owns:** nothing; machine items point at a [machine](../plant-model/machine.md)
- **looks-like-but-is-not:** a `line_model` (`0036_line_models.sql:13`): a what-if model, with no positions

## If you change this

- **Hits:** the layout routes and generated web types; the line map, editor, 3D view and floor-plan import (briefs 308, 310-315).
- **Does not hit:** `line_setup` stations: station order is not a position on the floor.

The 2D map (`apps/web/features/line-map/state.ts:1`, brief 310) reads it with `GET /lines/{id}/live`; machine footprints are matched to live states by `machine_id`. Origin is top-left, y down.

The 3D view (`apps/web/features/line-3d/scene.ts:1`, brief 312) raises each footprint to its `height_mm` (a default per kind when 0) with y as the floor's depth, and turns a machine's model by `rotation_deg` plus the model's own `turn_deg`, after standing it up by its tips (see [Machine](machine.md)). A machine without a model is a shape of its kind (`features/line-3d/shapes.ts`, brief 338, see [Machine](machine.md)) fitted to the footprint, height and turn; the state is on a stack light and a floor outline. It shares the 2D map's states and constraint rule.

What else the 3D view draws from the layout (brief 339, `apps/web/features/line-3d/surroundings.ts`): a `wall` is a wall; a wall or zone whose label says guard or fence, door, column or pillar, or aisle or walkway is drawn as that; a `conveyor` footprint becomes a belt with rails and legs; zones are painted on the floor. From the drawing behind the layout it raises the lines the import marked by DXF layer name (`class` wall, column, door, aisle, guard: `packages/parser/src/parser/cad_plan/preview.py`, kept by `safe_svg` in `routes/layout.py`). Renaming an item or a layer changes what stands in the picture.
Overlays and shift replay (brief 313): `apps/web/features/map-overlays/overlays.ts:1` marks each machine; `GET /lines/{id}/replay` (`services/api/src/api/routes/replay.py:1`, `packages/store/src/store/replay.py:1`) reads one stored shift. It also moves with the stop log, `production_run`, tag rollups, the shift calendar, PM tasks and data-quality findings. Idle, starved and blocked states are not stored, only stops.

Proof (brief 315): `tests/e2e/test_from_zero.py:1` imports the sample DXF, publishes it and reads it as the maps and the card do, per role; `tests/browser/specs/stack/z-line-map.stack.ts:1` draws it on the real stack; `tests/browser/specs/line-map.perf.spec.ts:1` (60 machines under 500 ms), `tests/browser/specs/line-map-3d.perf.spec.ts:1` (30 fps) and `tests/perf/test_machine_summary.py:1` (card under 150 ms) hold the speed. The 3D checks skip until the 3D view (brief 312) is in the tree.

## Areas of a line (brief 340)

A line of more than 12 machines is split into named areas in flow order. `apps/web/features/line-map/areas.ts:1` suggests them from the product links and the distance on the drawing; nothing is stored until a person with `plant_settings.lines` approves. `line_area` (`db/migrations/0340_line_areas.sql:1`) keeps one row per line: names, machine ids, who and when. A machine added later joins its neighbour's area when read. A removed machine drops out; changing the product links later does not regroup approved areas.

## Filtering by area (brief 346)

A line's pages can show one approved area; the choice is `?area=<id>|none|all` in the address. Server rule (`packages/rules/src/rules/line_areas.py`): a machine belongs to the area that lists it, else to "not in an area". This differs from the map, which walks a later machine into its neighbour's area when drawing. Offered only above 12 machines with approved areas; a suggestion never counts. Past numbers use the areas as they are now, and the screen says since when (`line_area.approved_at`). Numbers per area (`GET /lines/{id}/area-numbers`) add up to the line. OEE and throughput are not split. "My area" (`line_my_area`, `db/migrations/0346_area_filter.sql`) only sets a person's default filter. An alert rule may be limited to an area (`alert_rule.area_id`).

- **If you change this:** overview, stops, work, tickets, KPIs, rounds, shift and handover pages, the department board, alert rules and the worker job `jobs_alert_rules`, "my area" on My overview.
- Proof: `tests/e2e/test_line_area_filter.py`, `tests/perf/test_area_budgets.py`.

## No floor plan (brief 343)

A fixed rule drafts the drawing from the machine order: rows that turn back, conveyors, side by side and side branches, sizes typical for the machine's shape kind with their source (`packages/rules/src/rules/draft_layout.py:1`). The order comes from the line setup's stations, else existing flow links, else numbers in the names, else what the machines are called. It is an ordinary draft version. `line_draft_layout` (`db/migrations/0343_draft_layout.sql:1`) marks it **not to scale** until a person confirms sizes and places, or a published version comes from a real floor plan (the import keeps the machine-to-machine links; areas and shapes are keyed by machine and stay). A draft is never used for distances or walking routes. A photo or sketch can lie under any drawing as a picture, scaled by one known distance; nothing is read from it.

- **If you change this:** the draft page, the notice on the maps, editor and plant map, the import screen. A new consumer of a layout that needs scale must ask `GET /lines/{id}/draft-layout` first.
- The shape words and types repeat `apps/web/features/machine-models/shape.ts`; change both.
- Proof: `tests/e2e/test_zz_draft_layout.py:1`, `tests/browser/specs/stack/z-draft-map.stack.ts:1`.

## Real sizes and floor parts (brief 352)

A machine starts at the best size known, chosen by `packages/rules/src/rules/machine_sizes.py:1`: its uploaded 3D model, what its data sheet states (`packages/parser/src/parser/documents/dimensions.py:1`, kept in `machine_datasheet`), the same maker and model drawn on another line with a size that is not a guess, else the usual size for its kind (the table of brief 343), marked **guess**. `layout_item` keeps `size_source`, `size_note` and `clear_mm` (service space, 0 is off); a person who sizes or confirms it takes the guess off. A wall or zone may name a `part` (column, door, aisle, guard, workplace, cabinet, storage) that the map and the 3D view draw. The editor's "Copy from another line" matches machines by name for a person to check.

- **If you change this:** the editor's list, overlay and checks; the draft rule (its sizes start as guesses, confirming the draft ends them); the 3D surroundings; the floor plan import's parts.

## Belts that stay attached (brief 351)

`layout_link.belt` (`db/migrations/0351_link_belt.sql`) says which `conveyor` item draws a link, how wide it is and the corners a person dragged; null is a bare link, as before. The link's `path` is the belt's route and the conveyor's footprint a band along it, so the map, the 3D view, areas and the draft rule read what they read before. The editor keeps the two together: `apps/web/features/layout-editor/belts.ts:1` (follow, pull, split, attach an old loose conveyor when asked) and `route.ts:1`. `layout_checks` refuses a belt that is not a conveyor of that drawing or that carries two links (`packages/rules/src/rules/layout_checks.py:1`).

- **If you change this:** anything that copies or pastes items must map `belt.item_id` too (`copy-line.ts`, `arrange.ts`); removing an item or a link takes the other with it (`logic.ts`).

## See it before you publish (brief 353)

- The editor draws the draft with the 3D view's own stage (`features/layout-editor/draft-3d.tsx`, loaded only when "See in 3D" is pressed). A change rebuilds the picture with the camera kept; picking works both ways.
- Publish lists what changes first. The comparison is web-side and pure (`compare.ts`): added, moved, removed, belts, areas, and what is touched (the constraint, approved areas naming a removed machine). Two versions can be laid over each other; a version may have a name and note (`line_layout.name`, `version_note`, `db/migrations/0353_layout_review.sql`).
- Publishing is `plant_settings.publish_layout` (same default roles as `plant_settings.lines`, which still covers drawing). A person who may only draw sends the draft: `line_layout_review`, one open per line, routed like other reviews, published or sent back with a reply.
- Printing is a true-scale sheet with a scale bar (`print-scale.ts`). Drafted maps (343) come with their conveyors attached as belts.
- **If you change this:** a new field a drawing carries must be compared in `compare.ts`, or publishing will not mention it.
- Proof: `tests/e2e/test_zz_see_before_publish.py:1`, `tests/browser/specs/layout-publish.spec.ts:1`.

## From the plant to one machine (brief 342)

- The 3D view fits its camera to the machines and their labels (`apps/web/features/line-3d/fit.ts`); walk height stops at machine footprints, conveyors, walls, columns and guarding (`walk.ts`).
- A view can be saved for yourself or named for the line (`line_view`); a spare part has a place on a machine only when a person tapped it there (`machine_part_place`, shares of the machine's box, with who and when) — both in `db/migrations/0360_line_3d.sql`, read by `services/api/src/api/routes/line_3d.py`. A role that gets no spare parts on the machine card gets and places none.
- `/floor?v=tv&l=<line>` turns between chosen views and jumps to a new stop. `/plants/{id}/map?view=3d` draws every line's published footprints on the plant plan (`apps/web/features/plant-map/scene3d.ts`); a line with no place on a plan stands beside the others and the page says so.
- **If you change this:** what stands on a floor (a new item kind or part) must be added to `walk.ts`'s solids, or people walk through it.
- Proof: `tests/e2e/test_zz_line_3d.py:1`, `tests/browser/specs/line-3d-plant.spec.ts:1`.

## Surfaces

| Surface | Role |
|---|---|
| API `machine-sizes` | each machine's starting size with its source; read the unread data sheets |
| API `layout` | read, save a new draft, update your own newest draft (409 otherwise, and on a clash), publish, restore; keep and read the drawing behind it |
| Web `/lines/[id]/layout-editor` > Import floor plan | upload a DXF, check what was read, match, set scale, open as a draft (brief 317); never publishes |
| Web `/lines/[id]/layout-editor` (More > Check the setup) | place, move, size, turn, draw, pull belts that stay attached (brief 351), with checks while drawing (brief 349); pick several, guides and distances, line up and space evenly, copy, lock, all by keyboard too (brief 350); autosaves drafts and publishes |
| Web `/lines/[id]/map` | read only: the live 2D map, its overlays, shift replay and floor TV view |
| Web `/lines/[id]/3d` | read only: the live 3D view; the 2D map where 3D cannot run |
| API `GET`/`PUT /lines/{id}/areas` | the approved areas; an empty list goes back to the suggestion |
| Web `/lines/[id]/draft-layout` | put the machines in order, use the draft, confirm sizes and places, trace a photo |
| API `draft-layout`, `layout-picture` | status and sizes, draw, confirm, replaced; keep and read the picture to trace |
| API `replay` | one shift of stored stops, records and buffer levels |
| Web `/plants/[id]/map?view=3d`, `/floor?v=tv` | read only: the plant in 3D, and a line on a floor TV (brief 342) |
| API `views`, `named-views`, `part-places` | saved views of a line; where a person placed a part on a machine |
| API `motion` | each machine's parts a minute from its mapped good counter, and buffer levels (brief 341) |

## Motion in 3D (brief 341)

Product on a product link moves at the parts a minute the feeding machine's good counter measured: `packages/rules/src/rules/motion.py:1` (the rule), `packages/store/src/store/motion.py:1` (the read), `services/api/src/api/routes/replay.py:1` (`GET /lines/{id}/motion`), `apps/web/features/line-3d/motion.ts:1` (what may move). No reading, an old one, a quiet collector or a stretch that could not be read gives no rate. A link is followed back through conveyors to the machine that feeds it.

- **If you change this:** the signal map's roles (`good_count`, `run_state`), the connection heartbeat's `collector` states (brief 333), product links of the layout.
- Proof: `tests/e2e/test_line_motion.py:1`, `tests/browser/specs/line-3d-motion.spec.ts:1`.

## The drawing behind the layout (brief 317)

`background_document_id` points at an SVG the server made from the DXF (`POST /lines/{id}/layout/background`, from the file or the finished `import_layout` job). `GET /lines/{id}/layout/background/{document_id}` serves it only if a version of that line uses it, rebuilt from an allow list (`safe_svg`), and the web shows it as an image behind the editor and the 2D map, with a switch. Footprints unticked in the import are drawn into it (brief 324). Proof: `tests/e2e/test_floor_plan_import.py:1`, `tests/browser/specs/stack/z-line-floor-plan.stack.ts:1`.

Two editors at once (brief 324): `tests/browser/specs/stack/z-layout-clash.stack.ts:1`.

## See

- Editor: [apps/web/features/layout-editor/editor.tsx](../../../apps/web/features/layout-editor/editor.tsx)
- Its live checks copy the two publish rules (bounds, 5% overlap) so they show before a save; change `layout_checks.py` and [logic.ts](../../../apps/web/features/layout-editor/logic.ts) together.
- Source: [db/migrations/0307_line_layout.sql](../../../db/migrations/0307_line_layout.sql)
- Sample drawing: [scripts/sample_plant/layout.py](../../../scripts/sample_plant/layout.py)
