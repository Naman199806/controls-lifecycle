---
type: object
cluster: plant-model
universe: live
status: verified
verified: 2026-12-21 @ 38ee7727
description: A plant's floor plan from its CAD drawing, with each line's outline on it; the plant map draws it.
entity: db/migrations/0316_plant_map.sql
---

# Plant plan

One drawing per plant: its bounds, a background made from the DXF on the server, and one outline per line.

## Why this shape

Line layouts (307) are drawn per line, each from its own 0,0. Where the lines stand in the building comes from the
plant's drawing, confirmed by a person, so a new upload replaces the plan and its outlines together. No versions.

## Shape

- `plant_plan` (one per plant), `plant_line_place` (one per line at most).
- A line's colour is its worst machine now; its OEE and "not compared" marks are the portfolio's.

Citations: `db/migrations/0316_plant_map.sql:1`; `packages/store/src/store/plant_map.py:1`; `packages/rules/src/rules/plant_map.py:1`; `services/api/src/api/routes/plant_map.py:1`

## Connected to

- **owned-by:** [plant](../plant-model/plant.md)
- **owns:** nothing; an outline points at a [line](../plant-model/line.md) and draws its [line layout](line-layout.md)

## If you change this

- **Hits:** the plant map routes and generated web types; `apps/web/features/plant-map/`.
- **Also moves with:** the CAD reader (`packages/parser/src/parser/cad_plan/`), the portfolio's OEE facts and the live states.
- **Does not hit:** the line map or its stored layouts, which are only read.

## Surfaces

| Surface | Role |
|---|---|
| API `plant_map` | read the map and live states, preview and save the plan |
| Web `/plants/[id]/map` | the plant map and the plan import |

The web shows the background as an image, so `features/plant-map/logic.ts` sets its line widths from the size on screen (brief 324). Phones get the list, not the drawing.

## See

- Source: [db/migrations/0316_plant_map.sql](../../../db/migrations/0316_plant_map.sql)
- Sample drawing: [scripts/sample_plant/plant_plan.py](../../../scripts/sample_plant/plant_plan.py)
