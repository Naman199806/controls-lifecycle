# Rules for coding agents in this repo

Planning happens outside this repo (the lead architect writes the briefs in `tasks/`).
Each Orca workspace runs ONE brief. Read your brief, this file, and `docs/ARCHITECTURE.md`
(folder layout, dependency rules, error codes, logging, scale rules). It wins over habits.

## Hard rules
- Read-only toward plant systems, always. No code that writes to a PLC, MES or CMMS.
- Never commit customer files. Test fixtures are synthetic. `*.ACD`, `customer-data/` stay out.
- Untrusted XML is parsed with `defusedxml` only. Never `xml.etree` on raw input.
- Anything that decides whether a part is safe to install is a deterministic rule with a
  cited source. No LLM calls in parsers, matchers or verdicts.
- Stay inside the files your brief says you own. If you need a change elsewhere
  (for example `packages/parser/src/parser/__init__.py`), write it under
  "Integration notes" in your PR description instead of editing it.

## AI code
- AI lives in `packages/ai`. Every feature takes an `ai.core.llm.LLMClient`; tests use `ai.core.fake.FakeLLM`, never the network.
- AI proposes and explains. It never says a part is compatible or safe to install.

## Shared types
- Parsers return `parser.core.Device` objects (import it, don't copy it).
  Use `normalize_catalog_number` from `parser.core` for every catalog number.
- Import public names from a package's top level (`from parser import ...`), not deep paths, outside that package.
- Vendor names are full names: "Rockwell Automation", "Siemens", "Mitsubishi Electric".

## How to work
1. Write tests first (pytest, synthetic fixtures under your own `tests/fixtures/` names).
2. Python 3.12. On Windows, `python` may be the Store stub: use `py -3.12 -m venv .venv`.
3. Run your tests, `pytest packages/parser`, and `pytest tests/e2e` before you finish. All must pass.
   If your change adds a user-facing capability, add an e2e scenario for it in `tests/e2e/`.
4. Commit on your workspace branch with a clear message, push, and open a **draft** PR to `main`
   with `gh pr create --draft` (CI skips drafts; the lead runs it once on the integration PR). PR body: what you built, test count, integration notes, open questions.
5. Keep your final chat report under 200 words.
