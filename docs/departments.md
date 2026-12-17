# Target departments: core manufacturing

These 8 departments are the only ones Racklore builds for. EHS, planning, materials, purchasing, tooling, facilities, IT/OT, HR and finance are out of scope: no catalog entries, KPIs or ticket kinds for them. Briefs 223–227 build on it. The 223 starter catalog uses these names. 224's KPI library covers these KPIs. 227 gives each department its own work intake.

| Department | Owns | KPIs (fixed formula, source) | Work comes in as |
|---|---|---|---|
| Plant leadership | the plant, its goals | all departments' goals; cost of downtime | escalations |
| Production | lines, shifts, operators | OEE, availability, performance, quality rate (ISO 22400-2); schedule attainment | stops, stop reasons, rounds |
| Maintenance and reliability | machines, PM plans, spares | MTTR, MTBF, PM compliance, planned work %, backlog (SMRP) | work orders, PM |
| Quality | holds, inspections, suppliers' quality | first pass yield, scrap %, defect PPM, cost of poor quality | holds, rework, complaints |
| Controls and automation | PLCs, HMIs, data connections | data trust, PLC changes reviewed, alarms per operator hour (ISA-18.2) | PLC changes, connection issues |
| Process engineering | processes, standards, SOPs | Cpk/Ppk (AIAG SPC), cycle time vs standard | engineering changes |
| Continuous improvement | projects, kaizens | verified minutes recovered, verified savings | ideas, projects |
| NPI / launch | new products, launches | gates on time, weeks to rate, PPAP status | launch issues, PPAP items |

Rules that hold for every department:
- Every KPI is a fixed rule with a cited source. Where its data doesn't exist yet, it says "no data yet". No AI in any number.
- Measure lines and work, not people's attendance or activity. Never rank people against each other.

## What each department sees in the sidebar (brief 246)

The sidebar shows a department's own work, not every page it may open. Everyone also gets **Me**. Managers and leads add **My team** and **My department**, and admins add **Setup**. Any other page a person may open is still reachable by search (Ctrl+K).

| Department | Sidebar (in order) |
|---|---|
| Plant leadership | Plant, Departments, Goals, Weekly review, Projects, Tickets, Reports, People |
| Production | My lines, Tickets, Floor view, Operator rounds, Changeovers, Weekly review, Line book, Projects |
| Maintenance and reliability | My machines, Work orders, PM, Spares, Fault history, Machines, Floor view, Incidents |
| Quality | My lines, Tickets, Incidents, Operator rounds, Line book, Weekly review, Reports |
| Controls and automation | Machines, What changed, HMI screens, Connect data, Data health, Tickets, Line book |
| Process engineering | Line book, Engineering changes, Changeovers, Machines, Projects, KPI library, Tickets |
| Continuous improvement | Projects, Ideas, Weekly review, Results, Reports, Tickets |
| NPI / launch | Launches, Launch issues and PPAP, Projects, Line book, Machines, Tickets, Reports |
