# 234 Plant and department hubs: walk the hierarchy both ways

Why (audit, Dec 16): the hierarchy exists in data (company › plant › line › machine from 219, and company › plant › department › team › person from 223) but not in how people move around. Plant overview, Company, Departments, Goals and My team are separate pages with no path between them. Leadership needs one place to drill down either tree.

Own: `app/plant/**`, `features/plant-hub/**`, extend `app/departments/**` (226's pages: add tabs, don't rewrite them), `services/api/src/api/routes/plant_hub.py` (read-only), and specs and e2e under your own names. Reuse 219 roll-ups, 224 KPIs, 225 goal cascade, 226 department pages and My team, 227 queues and 223 org health. 231 owns the sidebar and breadcrumbs: give it the keys `plant` and `department` under Integration notes. 230 decides who can open what.

1. **`/plant/{id}`** has tabs: Overview · Lines · Departments · Goals · People · Health.
   - **Overview:** plant KPIs against goals, cost of downtime, top 3 losses, and departments at risk.
   - **Lines:** every line's card (the 233 format, read-only), drilling into the line, then the machine.
   - **Departments:** the 8 side by side, with goals, KPIs and queue health, drilling into the department page.
   - **Goals:** the 225 cascade tree for the plant.
   - **People:** the 223 org tree for the plant. Click a person to open their scorecard if `can_see`.
   - **Health:** 223 org health (unowned lines, vacancies) and 214 data trust.
2. **Company level** (`/company`, existing): add the same tabs across plants and keep 219's roll-up math.
3. **Department page** (226): add tabs for Lines it owns, Queue (227), Goals and People, so a manager can walk down to a person and back up.
4. **Two-way links everywhere:** every line card shows its owner and their department. Every department shows its lines. Breadcrumbs (231) work from any depth.
5. **Redirects:** "Plant overview" and "Plants and lines" now land on `/plant/{current}`.
6. **Tests first:** the drill paths both ways, the roll-up numbers matching 219 and 224, and the visibility per role through 230. Browser specs for each tab. An e2e scenario.

Done means: tests, tsc, your own specs (`--workers=1`, or let CI run them). Open a normal PR. Keep your report under 200 words.
