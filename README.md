# controls-lifecycle

Working codename for a vendor-neutral controls lifecycle platform: it builds a plant's installed base from PLC exports, matches it to the storeroom, and ranks obsolescence risk per machine.

## Quickstart

```bash
make up
.venv/Scripts/python scripts/seed_demo.py --database-url postgresql://controls:controls@localhost:5432/controls
```

Then open <http://localhost:3000>. The full walkthrough, including what to click, is in
[docs/quickstart.md](docs/quickstart.md). A five-minute investor demo is in [docs/demo-script.md](docs/demo-script.md).

## Layout

| Path | What it is |
| --- | --- |
| `packages/parser` | Python parsers for PLC exports. L5X (Rockwell Studio 5000) is done; AML (Siemens TIA Portal) is next |
| `db/migrations` | Supabase Postgres schema: shared parts catalog + tenant installed base, locked by row-level security |
| `apps/web` | Next.js web app (to be scaffolded with the Supabase project) |
| `.github/workflows` | CI: parser tests on every push |

## Run the parser tests

```bash
cd packages/parser
pip install -e ".[dev]"
pytest -q
```

## Parse an L5X file

```python
from parser import parse_l5x

result = parse_l5x("Filler_Line3.L5X")
for device in result.devices:
    print(device.catalog_number, device.series, device.firmware, device.slot)
```

## Rules

- Read-only toward plant systems, always.
- Customer files never go in this repo. Test fixtures are synthetic or anonymized.
- Anything that decides whether a part is safe to install is a deterministic rule with a cited source.
