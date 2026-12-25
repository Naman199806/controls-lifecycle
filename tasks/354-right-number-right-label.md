# 354 The right number on the right label

The assistant drops a sentence whose number is not in its source. It does not check what the number is called. Proven on the demo line (Dec 25): the source says availability 95.1% and quality 98.1%, and "Availability was 98.1% and quality was 95.1%" is shown to the user.

Idea from the Financial Claim Verifier in github.com/Shubhamsaboo/awesome-llm-apps (Apache-2.0): bind each number to its row, column and period, then check it by rule. Take the idea, not the code. No new dependency.

1. The model returns each number as a claim: the source id, the field (`availability_pct`), the machine and the period. A rule looks the field up in the tool result and compares. Never the model's own word for it.
2. The label in the sentence must fit the field, in English and Spanish, from one table shared with the KPI library names. Unknown label: the number is shown only as a table row with its own label.
3. Also caught: last week's number called this week's; one machine's number given to another; "up" when it went down; a sum or percentage the model worked out (recompute it by rule or drop it).
4. Same check where a model writes numbers for people: line assistant, copilot, shift report, digest, incident and problem reports. One guard, not six.
5. When a sentence is dropped, the person still gets the figures as a plain table with their sources.

Tests: at least 40 swapped, shifted and sign-flipped answers, all caught; every correct answer in today's eval sets still shown (report how many are lost: the target is none). Tenants stay apart.

Owns: `packages/ai` guards and those features' answer checks, evals, tests. Not the layout editor or 3D.

Done means: tests first, FakeLLM only, own tests plus the evals, no key-shaped literals, update the matching `map/` card and `CONTEXT.md`. Normal PR; read CI with gh, fix and push until green. Report under 200 words.
