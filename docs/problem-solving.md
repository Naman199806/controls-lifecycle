# Problem-solving reports: 3D / 8D, root cause tools, learning from every incident (brief 89)

After the fire is out, the plant needs a proper record: a **3D** for quick containment reporting, an **8D**
for customer or recurring issues. Racklore drafts it from the incident timeline (brief 88), guides the root
cause work, checks it with fixed rules, and feeds approved root causes back into troubleshooting.

| Piece | Where |
|---|---|
| Report shape, layouts, completeness, 5-Why / fishbone / is-is-not checks, recurrence | `packages/rules/src/rules/problem_solving.py` |
| AI draft from the log and candidate causes (cited, post-checked) | `packages/ai/src/ai/features/problem_report/` |
| Storage, review, approval, versions, confirmed knowledge | `db/migrations/0026_problem_reports.sql`, `packages/store/src/store/problem_reports.py` |
| HTTP + PDF | `services/api/src/api/routes/problem_reports.py` |
| Screens | `apps/web/app/incidents/[id]/report/`, `apps/web/features/problem-reports/` |

## Who decides what

- **AI proposes and cites.** The draft fills discipline fields from the incident's events, action items,
  parts used and downtime; every field cites the log ids it rests on. A field the log has no evidence for is
  left empty, never invented. Lines that call a part compatible or safe, advise a safety bypass or a write to
  a PLC / robot / drive are dropped. Dropped lines are listed on the report. Cause suggestions arrive as
  "suggested" fishbone causes a person accepts (with evidence) or rejects.
- **The record fills what it knows.** Where / when / how much come from the incident itself; containment,
  corrective and preventive actions come from the incident's own action items (containment short-term,
  preventive long-term, corrective short-term until a person retags it).
- **Fixed rules decide** (`rules.problem_solving`, versioned `problem-solving-1.0`). A report cannot go to
  review with: a discipline missing a required field; no root cause, or a root cause without evidence (a
  "hypothesis" is not evidence); a permanent (long-term) action without owner or due date; no verification
  step (3D D3 verification, 8D D6 validation); a 5-Why where a why has neither evidence nor a hypothesis
  flag, or whose last why is still a hypothesis; an accepted fishbone cause without evidence. 8D also needs a
  team, a permanent corrective action and at least one of PM change / standard work / design change.
- **A person approves.** Approval needs `review:write`; the approver, time and a snapshot of that version are
  kept. Reopening an approved report starts the next version; the approved one stays exportable as PDF.

## Recurrence

The same machine with the same fault code (compared trimmed, case-insensitive), or the same root cause
6M category, within a window (default 90 days, 1–730) is a recurrence. History comes from
`store.incidents.list_similar` and earlier reports. A recurring 3D gets "make it an 8D".

## Disciplines

- **3D:** D1 problem (what / where / when / how much), D2 containment, D3 root cause, corrective action, verification.
- **8D:** D0 plan and emergency response, D1 team, D2 problem (is / is not), D3 interim containment, D4 root
  cause (occurrence and escape), D5 permanent corrective actions chosen, D6 implemented and validated, D7
  prevent recurrence (PM change, standard work, design change, lessons learned), D8 closure and recognition.

Long-term actions can link to an improvement proposal (brief 78; cost and payback only ever from
`rules.payback`) and to parts.

## Learning loop: retrieval, not training

When a report is approved, its evidenced root cause, 6M category and permanent fixes are copied out as
**confirmed knowledge** for that machine and fault code. `GET /machines/{id}/confirmed-knowledge` ranks them:
same machine and code, same model (OEM + model) and code, same machine. Troubleshooting (brief 73), Ask the line
(brief 87) and the cause suggestions show these first, cited to the approved report.

**Learning here means retrieval of knowledge people confirmed. No model is trained or fine-tuned on customer
or plant data.** The model only sees the confirmed text in its prompt, for that request, like any other cited fact.

Open long-term actions and recurring problems show on the line (`GET /lines/{id}/problem-solving`).

## Export and sharing

`GET /problem-reports/{id}/export.pdf` renders a portrait A4 PDF in the standard order (header, disciplines with
actions, root cause, 5-Why, fishbone by 6M, is / is-not, approval, method sources) with the shared report PDF
helpers; `?version=N` gives an approved version. The share link (`/incidents/{id}/report?id=...`) opens only for
people signed in to the same company.

## Method sources

Ford TOPS 8D (1987); VDA *Das gemeinsame 8D-Verfahren* (2018); AIAG CQI-20 *Effective Problem Solving* (2018);
T. Ohno, *Toyota Production System* (1988) for 5-Why; K. Ishikawa, *Guide to Quality Control* (1976) for the
fishbone / 6M.

Read-only toward the plant: nothing here writes to a PLC, MES or CMMS.
