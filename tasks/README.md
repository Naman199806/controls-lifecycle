# Parallel task board (wave 1)

| # | Brief | Owns | Model in Orca |
|---|-------|------|---------------|
| 01 | Siemens AML parser | `services/parser/src/parser/aml.py`, `tests/test_aml.py`, `tests/fixtures/*.aml` | Opus 5.5, medium |
| 02 | Mitsubishi GX Works CSV parser | `gxworks.py`, `tests/test_gxworks.py`, `tests/fixtures/gx_*` | Sonnet 5.5, medium |
| 03 | Storeroom CSV importer + matcher | `storeroom.py`, `tests/test_storeroom.py`, `tests/fixtures/storeroom_*` | Sonnet 5.5, medium |
| 04 | Ingest API (FastAPI) | `services/api/**` | Sonnet 5.5, medium |
| 05 | Web app shell (Next.js, mock data) | `apps/web/**` | Sonnet 5.5, medium |

No two briefs touch the same file. `parser/__init__.py` and CI are edited only by the lead at merge time.
Prompt to paste in each Orca workspace: `Read CLAUDE.md and tasks/0N-*.md, then do the task.`
