# 257 Forms fill themselves

Why: engineers retype the same line, machine, owner and category every time.

Own: `components/form/**` additions (backwards-compatible), plus new `features/smart-defaults/**`.

1. **Defaults engine** (deterministic, no LLM): page context, then this user's last value for this form, then the team's most common value in 30 days. Each prefilled field shows a quiet 'from: this machine / your last ticket' hint and is one click to clear.
2. **Wire it** into new ticket, work order, downtime reason, PM complete, round finding and goal.
3. **Templates:** save any filled form as a template ('Weekly lube PM'); pick it from the form header. Templates are per user, optionally shared to the team.
4. **Fewer fields:** advanced fields fold under 'More' unless they're required or have a value.
5. **Tests:** defaults-precedence unit tests; spec `specs/smart-defaults.spec.ts` (second ticket on the same machine needs only a title).

Done means: your own unit tests, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own browser spec with `--workers=1`. Use the 248 tokens, 249 charts, 250 DataTable and 252 form kit. Read the existing feature first and improve it; do not build a second one. Normal PR, report under 200 words.
