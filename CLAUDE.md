# Rules for coding agents in this repo

Planning happens outside this repo (the lead architect writes the briefs in `tasks/`).
Each Orca workspace runs ONE brief. Read your brief first, then this file.

## Hard rules
- Read-only toward plant systems, always. No code that writes to a PLC, MES or CMMS.
- Never commit customer files. Test fixtures are synthetic. `*.ACD`, `customer-data/` stay out.
- Untrusted XML is parsed with `defusedxml` only. Never `xml.etree` on raw input.
- Anything that decides whether a part is safe to install is a deterministic rule with a
  cited source. No LLM calls in parsers, matchers or verdicts.
- Stay inside the files your brief says you own. If you need a change elsewhere
  (for example `services/parser/src/parser/__init__.py`), write it under
  "Integration notes" in your PR description instead of editing it.

## AI code
- AI lives in `services/ai`. Every feature takes an `ai.llm.LLMClient`; tests use `ai.fake.FakeLLM`, never the network.
- AI proposes and explains. It never says a part is compatible or safe to install.

## Shared types
- Parsers return `parser.l5x.Device` objects (import it, don't copy it).
  Use `normalize_catalog_number` from `parser.catalog` for every catalog number.
- Vendor names are full names: "Rockwell Automation", "Siemens", "Mitsubishi Electric".

## How to work
1. Write tests first (pytest, synthetic fixtures under your own `tests/fixtures/` names).
2. Python 3.12. On Windows, `python` may be the Store stub: use `py -3.12 -m venv .venv`.
3. Run your tests and `pytest services/parser` before you finish. All must pass.
4. Commit on your workspace branch with a clear message, push, and open a PR to `main`
   with `gh pr create`. PR body: what you built, test count, integration notes, open questions.
5. Keep your final chat report under 200 words.
