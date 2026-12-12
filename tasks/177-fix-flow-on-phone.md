# 177 From fault to fixed on a phone, in four taps

Why: maintenance techs work at the machine, gloved, on a phone. The fault-to-fix path must work one-handed: find the machine, see the likely cause and steps, check the spare, log what was done.

Own: the machine page's fault and fix views, the stop and work-order "log the fix" form, the QR label landing page (`/floor/labels` targets), `features/where-techs-work/**` if present, browser specs under your own names (390 px viewport).

1. Machine landing from a QR label opens a phone layout: open stops first, then "What's wrong?" (pick the alarm or type the fault code), big targets (at least 48 px), no horizontal scroll.
2. Fault view: likely causes ranked by past fixes on this machine and line (existing data), each with its cited source (manual page, PLC rung, past work order), the steps, and the spare's bin and quantity. Nothing claims a part is compatible or safe: show the cited facts only.
3. Log the fix: what was done (pick from the cause's steps or type), parts used, minutes; saves the stop's end time when the stop is open. Keeps the draft if the page is left or the network drops (local draft, sent when back).
4. Read-only toward plant systems, as always.
5. Tests first: a 390 px spec from QR landing to a logged fix in four taps after the page loads; a spec that the draft survives a reload.

Done means: web tests, tsc, lint, your specs and the floor specs pass (`--workers=1`). Normal PR. Report under 200 words.
