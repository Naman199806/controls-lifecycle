# 186 "Ask the line" people trust

Why: the AI answer box is where Racklore feels like an engineer on the team, but only if answers are cited, honest about what they do not know, and quick to check.

Own: `features/line-assistant/**`, `features/copilot/**` (web side), the "Ask the line" page, `packages/ai` prompt or feature files for the assistant only, browser specs under your own names. AI rules from CLAUDE.md hold: AI proposes and explains, never says a part is compatible or safe; tests use `FakeLLM`.

1. Every answer shows its sources as numbered chips (manual page, PLC rung, work order, stop); clicking one opens the source at that spot. An answer with no source says so plainly and offers who to ask.
2. Suggested questions per role (manager: "Why did line 1 lose more time this week?"; maintenance: "What usually fixes F-231 on the filler?"; line owner: "What should we fix first?").
3. Feedback on each answer: Right, Partly, Wrong, with an optional note; feeds the existing review queue.
4. History: the last 20 questions for this line, re-openable.
5. Honest states: "Not enough data on this machine yet", "AI is off for this company" (with what still works), slow answer spinner with cancel.
6. Tests first: FakeLLM tests for "no source" and "AI off"; browser specs for a cited answer, opening a source, and feedback.

Done means: web tests, tsc, lint, `pytest packages/ai` if touched, your specs pass, one file at a time with `--workers=1`. Normal PR. Report under 200 words.
