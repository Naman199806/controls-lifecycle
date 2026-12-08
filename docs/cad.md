# Fixture and bracket generator (brief 83)

Short-term fixes often need a small part. The CAD page turns a request or an improvement proposal into a
STEP file, an STL, a 3D preview and a one-page PDF drawing the maintenance shop can make today.
Approach inspired by earthtojake/text-to-cad (MIT): models are code, built with build123d (Open CASCADE).

## Trust model

| Step | Who decides |
|---|---|
| Template and parameter values | AI may **propose** (with a reason per value); a person edits |
| Parameter types and ranges | `cad.core.params` (typed, mm, range-checked; unknown names refused) |
| Manufacturability | `cad.dfm` fixed rules, each with a cited source; any failure blocks approval |
| Geometry | code in `cad.templates.*` (build123d); never the model |
| Approval | a person, only when every check passes and files were built from the current parameters (also a DB constraint) |

Nothing labels a part safety-rated or a guard compliant. Every drawing says "DRAFT: verify before use" and
"Not a safety-rated part"; guard panels add a fixed note that a qualified person must assess the guard
against the machine's risk assessment. AI values whose reason claims safety or compliance are dropped.

## Templates (`packages/cad/src/cad/templates/`)

| Key | Part | Processes |
|---|---|---|
| `sensor_bracket` | Bent L-bracket for M8/M12/M18/M30 sensors, slotted base | laser + bend, 3D print, CNC |
| `mounting_plate` | Flat plate, rectangular bolt pattern, optional centre hole | laser, CNC, 3D print |
| `sensor_clamp` | Split clamp block for a smooth sensor body or rod | 3D print, CNC |
| `guard_panel` | Sheet panel with a bent mounting flange and fixing holes | laser + bend |
| `v_block` | V-nest / locating block for round parts | CNC, 3D print |

Each template: `params` (ParamSpec), `features(params)` (plain arithmetic for the checks), `dimensions(params)`
(drawing), `geometry(params)` (build123d, imported lazily). Templates and checks are pure Python, so the API
runs them without the geometry kernel.

## DFM rules (`cad.dfm`, version `cad-dfm-1.0`)

| Rule | Check | Source |
|---|---|---|
| CAD-MAT-1 | Material suits the process | material/process table (`cad.core.materials`) |
| CAD-SHEET-1 | Sheet thickness in shop stock (0.8–6 mm) | process table |
| CAD-WALL-1 | Minimum wall/web per process (print 1.2, CNC 1.0, sheet 1.0 mm) | Protolabs / Xometry design guides |
| CAD-HOLE-1 | Minimum hole diameter (sheet: ≥ thickness) | process table |
| CAD-HOLE-2 | Hole centre to edge ≥ 1.2 d0 | EN 1993-1-8 Table 3.3 |
| CAD-HOLE-3 | Hole pitch ≥ 2.2 d0 | EN 1993-1-8 Table 3.3 |
| CAD-HOLE-4 | Hole edge ≥ 2.5 T + R from a bend | sheet-metal design guides |
| CAD-BEND-1 | Inside bend radius ≥ k × T (steel 1.0, 304 1.0, 5754 1.5) | DIN 6935, EN 10088-2, EN 485-2 |
| CAD-BEND-2 | Flange ≥ 4 T | sheet-metal design guides |
| CAD-SLOT-1 | Slot travel ≥ adjustment needed | template geometry |
| CAD-SLIT-1 | Clamp slit ≥ process minimum | process table |
| CAD-FIT-1 | Template geometry fits (sensor clears the bend, part seats on V flanks…) | template geometry |

Clearance holes follow ISO 273 medium series. Shop limits live in one file (`cad/core/materials.py`);
change them there and bump `CHECKS_VERSION`.

## Flow

1. `POST /cad/suggest` (optional, `ai:use`): request text and/or `proposal_id` → template + values with reasons
   (`ai.features.cad_params`; out-of-range values dropped, never clamped).
2. `POST /cad/check`: validate + run checks, nothing stored. The page calls it as you type.
3. `POST /cad/parts` → draft (`cad_part`, migration 0023). The API recomputes the checks; it never trusts the client.
4. `POST /cad/parts/{id}/build` → job `build_cad_part` (worker, `cad` extra): STEP, STL, GLB, PDF to the document
   store under `cad/<part>/<params hash>/`. A build from parameters that changed meanwhile is discarded.
5. `GET /cad/parts/{id}/files/{step|stl|glb|pdf}`; the page shows the GLB in a small three.js viewer.
6. `POST /cad/parts/{id}/approve` with `confirm: true`. Approved parts are frozen.

## Install

- API (templates, checks, suggestions): `pip install -e packages/cad` (pure Python).
- Worker (geometry): `pip install -e packages/cad -e "services/worker[cad]"` (build123d, reportlab).
  Without it builds fail with `CAD_BUILD_UNAVAILABLE` and the part says why.

## Error codes

`CAD_PARAMS_INVALID` (422, `details.errors: [{param, message}]`), `CAD_TEMPLATE_UNKNOWN` (422),
`CAD_BUILD_UNAVAILABLE` (job, permanent), `CAD_BUILD_FAILED` (job, permanent), `CAD_TEMPLATE_CHANGED` (job:
the template version moved on; save the parameters again).
