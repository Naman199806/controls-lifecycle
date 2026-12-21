# racklore-client

Python client for the Racklore API v1, generated from [docs/api/v1.openapi.json](../../docs/api/v1.openapi.json). Standard library only.

```bash
pip install ./clients/python
```

```python
from racklore_client import Racklore

api = Racklore("https://YOUR-API-HOST", "rk_live_...")        # a key with plant:read
for stop in api.iter_stops(from_="2026-01-31T00:00:00Z", to="2026-02-01T00:00:00Z"):
    print(stop["started_at"], stop["duration_seconds"], stop["reason_text"])
```

- One method per route (`list_stops`, `bulk_assets`, `create_webhook`, ...); `iter_*` follows `next_cursor` for you.
- `from` is spelled `from_` (a Python keyword). Fields you leave out are not sent; pass `None` to clear a field on `patch_asset`.
- Errors raise `RackloreError` with `.status`, `.code` (e.g. `NOT_FOUND`), `.message`, `.request_id`.
- Example: [examples/oee_to_csv.py](examples/oee_to_csv.py), yesterday's OEE for every line to CSV, ten lines.
- Regenerate with `python clients/python/generate.py` after the contract changes (CI checks it is current).
