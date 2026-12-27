# 365 Approve signals in groups

In the rehearsal a controls engineer made 128 clicks to connect 14 machines, most of them approving signals one by one (47 for the largest source). At 60 machines nobody finishes that carefully. Goal: under 30 clicks for the same plant, with a person still approving every signal.

1. Count first: which clicks, on which screen, for what decision. Put the table in the PR.
2. Group what is the same decision: the same signal on machines of the same kind ("Running, on 9 fillers"). A group shows its rule in one sentence, every tag in it and the value read now from each. One approval covers the group; the audit log still names each signal and the person.
3. What does not fit is never in a group: a tag that differs from its neighbours, a value outside what the kind of machine can show, two candidates for one signal, a guess below the "certain" rule. Those come first, one by one, each with why.
4. A group whose live values disagree with its meaning cannot be approved as a group ("Running" is on while the counter stands still). Say which machine.
5. Undo a group in one step; take one machine out of a group without losing the rest.
6. Coming back later: a new machine of a known kind offers the group's choices, not approved.
7. Keyboard and phone work. No approval is preselected, and no button approves everything.

Fixed rules decide what is grouped; AI may suggest a name, never an approval. The rehearsal uses the new screen, counts its clicks and stays green.

Owns: the signal map's approval screen, its route and store functions. Not the collector's reading, not data health (366), not the fleet pages (367).

Done means: tests first, an e2e, tenants stay apart, 390, 768 and 1440 pictures, English and Spanish, `npm run lint` in `apps/web` (the design ratchet in `eslint/allowlist.json` may only go down). New API routes need `services/api/tests/inventory/<module>.json`. Synthetic data only, labelled as sample. No key-shaped literals, even in tests. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green. Report under 200 words.
