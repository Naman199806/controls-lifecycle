# 196 Add a line, step by step

Why: today "Add line" on the plant page takes only a name. A real line has a product, a flow of stations, machines in order, a bottleneck, shifts and an ideal rate. Without that, KPIs, stops and spares have nothing to hang on.

Own: a new `features/line-setup/**`, `app/lines/new/**` and `app/lines/[id]/setup/**`, the API for line, station and machine create/edit if missing (extend, don't duplicate, `services/api` line/machine routes), browser specs under your own names. Agents for 195, 200, 201, 197, 198, 199 run in parallel: stay in your files.

1. **Wizard, 5 short steps, saved as you go** (leave and resume):
   1. Line basics: name, plant, product(s), shift pattern, ideal rate (units/min), planned stops (breaks, changeover).
   2. Stations in flow order: add, rename, drag to reorder, mark the bottleneck (constraint), buffers between stations (optional).
   3. Machines per station: name, vendor (full names), model, catalog number (via `normalize_catalog_number`), serial, install year, criticality (A/B/C). One station can have several machines.
   4. People: line owner, maintenance lead, members (uses the invite flow from 190).
   5. Check and finish: a list of what's set and what's missing, each with a link back.
2. **Fast paths:** import stations and machines from a CSV/Excel asset list (reuse the import hub, 187), copy an existing line as a template, or start from a sample packaging line (labelled sample).
3. **Line map:** a simple left-to-right flow diagram of stations and machines (bottleneck highlighted), shown on the line overview and editable from Setup. SVG, no heavy library.
4. **Edit later:** `/lines/[id]/setup` reopens any step; renaming or reordering keeps history, stops and work orders attached.
5. Plant page "Add line" opens the wizard; first-day guide (176) step "Add your line" points here.
6. Tests first: unit tests for ordering, validation, template copy; e2e create line → stations → machines → finish; browser specs for the wizard, resume, import, phone 390px.

Done means: web tests, tsc, lint, touched Python tests, your specs (one file at a time, `--workers=1`). Normal PR. Report under 200 words.
