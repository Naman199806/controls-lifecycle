# Parallel task board

Prompt to paste in each Orca workspace: `Run: git pull origin main. Then read CLAUDE.md and tasks/NN-*.md and do the task.`
Lead-owned (only edited at merge): `parser/__init__.py`, `ai/llm.py`, `ai/fake.py`, `services/*/pyproject.toml`, CI.

## Wave 1 (merged)
01 Siemens AML parser · 02 GX Works parser · 03 Storeroom importer · 04 Ingest API · 05 Web app shell

## Wave 2 (AI-native, machine-first)
| # | Brief | Owns | Model |
|---|-------|------|-------|
| 06 | Schema v2 machine-first + AI provenance | `db/migrations/0002_*`, `db/tests/**` | Sonnet 5.5 medium |
| 07 | AI core: Anthropic client, structured output, evals | `ai/anthropic_client.py`, `ai/structured.py`, `ai/evals/**` | Opus 5.5 medium |
| 08 | Nameplate photo extractor | `ai/nameplate.py` + tests/fixtures | Sonnet 5.5 medium |
| 09 | L5X logic dependency map | `parser/l5x_logic.py` + tests/fixtures | Sonnet 5.5 medium |
| 10 | Copilot with tools | `ai/copilot.py`, `ai/tools.py` + tests | Sonnet 5.5 medium |
| 11 | OpenAI client (second provider) | `ai/openai_client.py` + tests | Sonnet 5.5 medium |
