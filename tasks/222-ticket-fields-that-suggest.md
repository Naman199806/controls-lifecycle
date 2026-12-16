# 222 Ticket fields that suggest as you type

Why: the ticket side panel still asks people to type free text: labels, linked tickets, stops or alarms, parts, team, project. People don't remember ticket numbers or alarm codes, and free text breaks filters and reports. Every field should suggest real choices from the plant's own data, with the most likely ones first. It also still shows placeholders from before 198, 200 and 201 merged ("Spares come with brief 198", "Routing to teams comes with brief 200", "Not in a project (brief 201)"): those modules exist now and must be wired in.

Own: `features/tickets/side-panel.tsx` and new `features/tickets/pickers/**`, `components/ui` only for one shared Combobox built on Base UI (`@base-ui/react/combobox`) if 208 didn't add one, small read-only search API routes where a list is missing, browser specs under your own names. 221 (sidebar) runs in parallel: stay in your files.

## Decisions (fixed)
- One combobox pattern everywhere: type to filter, arrow keys, Enter to pick, Escape to close; shows 8 suggestions; 44px rows on phones; works with the keyboard only.
- **Suggestions come first, before typing,** ranked by fixed rules (no AI): this machine/line first, then recent, then most used.
- No free text where a real record exists. Where creating is allowed (labels), "Create label 'xyz'" is the last row and needs rights (206).

## Fields
1. **Labels:** the plant's labels with colour and usage count; recent on this line first; create with rights.
2. **Linked → ticket:** search by number or title (`#10`, `jam`); open tickets on the same machine first, then same line, then recent; shows number, title, status. Relation picker stays (related, blocks, caused by, duplicate of).
3. **Linked → stop or alarm:** recent stops and alarms on this ticket's machine (last 7 days) with time, duration and reason/fault code; search by code or text; picks a real stop/alarm id, not a string.
4. **Parts (198):** parts from this machine's parts list (BOM) first with on-hand stock and bin, then where-used across the line; reserve quantity inline (uses 198's reserve); low or zero stock shown plainly. Remove the "brief 198" placeholder.
5. **Team and assignee (200):** teams with the routed suggestion first ("Controls — rule: servo fault"); people in that team with current open load ("3 open"). Remove the "brief 200" placeholder.
6. **Project (201):** open projects for this line first, then plant-wide; "Add to project" from the panel. Remove the "brief 201" placeholder.
7. **Line and machine:** search by name or asset tag; recent first.
8. Sweep the app for other leftover "comes with brief N" / "until brief N" messages in UI text and wire or remove them; list them in the PR.

## Tests first
Unit tests for ranking rules per field; API tests for any new search route (tenant isolation, permission); browser specs: each picker by mouse and by keyboard, empty state, create label with and without rights, parts reserve from the panel, phone 390px.

Done means: web tests, tsc, touched Python tests, your specs (one file at a time, `--workers=1`, or CI). Do your own integration. Normal PR. Report under 200 words.
