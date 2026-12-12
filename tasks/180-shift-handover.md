# 180 One shift handover instead of three pages

Why: the shift report, the daily meeting page and "what changed" each cover part of the same moment: one shift handing the line to the next. Supervisors want one page they can go through in five minutes and sign off.

Own: `features/shift/**`, `features/what-changed/**`, the daily meeting page (find it under the line "More" menu), browser specs under your own names.

1. One Handover page per line and shift: what stopped (minutes, top 3 causes), what was fixed and how, what is still open, what to watch (repeat faults, parts low, PM due), notes from the outgoing supervisor. All from existing data; nothing invented.
2. The incoming supervisor acknowledges with one tap; the page records who and when; unacknowledged handovers show on the line Overview.
3. Daily meeting = the same page across all shifts of the last 24 h, with a "decisions and owners" list (text the team types).
4. Print and "Copy as text" for a whiteboard or a chat message.
5. Keep old URLs working (redirect to the Handover).
6. Tests first: specs for a handover with open stops, acknowledgement, the daily view, and old URL redirects.

Done means: web tests, tsc, lint, your specs and the line-hub specs pass (`--workers=1`). Normal PR. Report under 200 words.
