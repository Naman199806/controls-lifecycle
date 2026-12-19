# 281 Tags map themselves

Why: mapping hundreds of tags by hand is what makes pilots take weeks. Racklore already parses the PLC program (L5X, AML, GX), so it knows the tag names, types, comments and logic.

Own: `packages/parser` (mapping suggestions), `apps/web/features/connections/**` mapping UI, and the collector mapping config.

1. **Suggest mappings from the program:** for each machine in the installed base, propose the running state, the part count, the fault code or fault word, a cycle-complete pulse and an e-stop, from tag names, comments, UDT types and rung logic. Fixed rules only, each with its evidence shown (the rung or comment it came from). AI may only rank or explain the candidates, never pick them.
2. **Confirm with live values:** watch a candidate for 10 minutes. A running bit that toggles with the count and a count that only goes up is confirmed; anything contradictory is flagged.
3. **One-screen review:** accept all, fix the few, and save straight to the collector config.
4. **Tests:** synthetic L5X and AML programs with known answers, and precision and recall reported in the PR.

Hard rule from CLAUDE.md: read-only toward plant systems, always. No code path may write a tag, download a program, change a mode or acknowledge an alarm; a test proves each driver has no write call. Synthetic data and simulators only. Done means: your own unit tests, tsc and lint where web is touched, and simulator tests in CI. Normal PR, report under 200 words.
