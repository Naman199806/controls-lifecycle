# Floor plans: start the line map from the plant's CAD drawing

Racklore reads a drawing the plant gives it. It never connects to a CAD system, follows no external reference and
writes nothing until a person confirms.

## What to ask the plant for

| They have | Ask for | What Racklore does |
|---|---|---|
| AutoCAD drawing (DWG) | An **ASCII DXF** export: AutoCAD *Save As > DXF*, or the free Autodesk DWG TrueView *Save As > DXF* | Proposes footprints, names and machines; draws the rest as background |
| DXF | The file as it is (ASCII, not binary) | The same |
| PDF or image (PNG, JPEG) | The file as it is | Background only: you give two points and the real distance between them |

DWG is **not** read directly. Ask for only the line's area: drawings above 20 MB or 200 000 entities are refused, and
above 5 MB the background worker is needed.

## What is read from a DXF

- Units from `$INSUNITS` (mm, cm, m, in, ft). A drawing without units is read as mm and the preview asks you to choose.
- Model space only; layers that are off or frozen are skipped; external references are not followed (bind them first).
- **Proposed items:** closed shapes on machine-like layers (names containing `MACH`, `EQUIP` or `MACHINE`; you can
  change the list), block inserts (not on wall, dimension, grid or door layers, at least 100 mm on each side), and
  lines on layers containing `CONV` (conveyors).
- **Names:** block attributes, then the text on or within 1.5 m of the shape, then the block's name.
- **Machine match:** exact (score 1.0), then ignoring case, spaces, punctuation and leading zeros (0.95), then close
  spelling (below 0.9; never across different numbers, so "Press 2" is not "Press 1"). Each machine is used once.
- **Background:** walls and everything not proposed, as SVG in mm.

## On screen

On a line, **Layout editor > Import floor plan**: choose the DXF, check the layers, footprints and warnings, pick a machine
for each footprint, set the scale from two points if the drawing is wrong, then open it in the editor as a draft. Above
5 MB the drawing is read in the background; you can leave the page and come back.

## API

1. `POST /lines/{id}/layout-import/preview` (multipart: `file`; optional `units`, `machine_layers`; for an image or
   PDF `p1x p1y p2x p2y distance_mm`, in image pixels or PDF points from the top-left). Writes nothing.
2. A person ticks the items and fixes the machine for each.
3. `POST /lines/{id}/layout-import/confirm` returns `drawing`, the body of the layout model's "save a draft"
   (brief 307): millimetres, origin at the drawing's top-left, x right, y down; each footprint is the final outline
   (rotation already applied, at most 64 corners). Saving, checking and publishing belong to brief 307.

## Sample

`parser.cad_plan.write_sample_floor_plan(folder)` writes `L3_floor_plan.dxf` (invented plant, labelled SAMPLE: walls,
5 machines as blocks, 4 conveyors, a label per machine) and `floor_plan_truth.json`.

## Errors

`PARSER_CAD_INVALID`, `PARSER_CAD_TOO_LARGE`, `PARSER_CAD_DWG`: see [error codes](../error-codes.md).

## The whole plant's plan (brief 316)

On **Plant > Map**, upload one DXF of the plant (up to 5 MB) with one closed outline per line on a layer whose name
contains `LINE`, and the line's name written in or beside it. The same reader and matching rules apply to line names.
A person checks which outline is which line before it is saved; walls and everything else become the background.
`POST /plants/{id}/map/preview` writes nothing; `POST /plants/{id}/map/plan` takes the same file with the confirmed
outlines. `python scripts/sample_plant/plant_plan.py <folder>` writes the SAMPLE drawing.
