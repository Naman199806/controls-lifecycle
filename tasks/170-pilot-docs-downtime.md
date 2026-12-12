# 170 Pilot documents tell the downtime story

Why: the design-partner pilot kit (Claude Doc, Dec 12) measures downtime minutes recovered per line per month from the stop log, but `docs/pilot/` still describes the older spares-and-installed-base pilot: `pilot-plan.md` success criteria are coverage and spares gaps, `data-request.md` never asks for the stop log, `one-pager.md` leads with obsolescence. Sales and the product must say the same thing.

Own: `docs/pilot/pilot-plan.md`, `docs/pilot/data-request.md`, `docs/pilot/one-pager.md`, `docs/pilot/guided-pilot.md`, `docs/pilot/playbook.md`, `apps/landing/design-partner.html`.

1. `data-request.md`: add the stop / downtime log as item 1 (start, end or duration, machine, reason; MES or line spreadsheet; how the column mapping works), work orders become required. Keep the existing export steps.
2. `pilot-plan.md`: 30 days on one automated line; baseline = 30 days before kickoff; success criteria = downtime minutes recovered per month (rule `impact-1`, at least 10 stops per window), MTTR on repeat faults, answers with every citation checked, discontinued parts with no spare. Keep the read-only and deletion sections.
3. `one-pager.md` and `design-partner.html`: lead with downtime minutes recovered; link the public proof (`proof.html`) with its honest framing (accuracy, not impact); no invented customers.
4. Every number cited must already be in `docs/public-proof/` or `docs/impact-method.md`.

Done means: links checked (`tests/landing` if present, else a quick link check script), no "[__]" placeholders left. Normal PR. Report under 200 words.
