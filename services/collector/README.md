# collector

On-prem folder watcher that uploads controller exports (`.L5X`, `.aml`, `.csv`) to the
Controls Lifecycle API over outbound HTTPS. Read-only toward source files, never talks to PLCs.

```
pip install -e ../../packages/parser -e .[dev]
collector doctor -c collector.toml
collector run    -c collector.toml
pytest            # no network
```

Config example: `packaging/collector.example.toml`. Windows service (NSSM or pywin32),
PyInstaller build, security posture, audit events and error codes: see `docs/collector.md`.
