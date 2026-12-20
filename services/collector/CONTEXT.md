# collector

One job: the on-prem, read-only agent on a plant PC: watches export folders and reads PLC, OPC UA, MQTT, SQL and MES sources, then uploads over HTTPS.

## Reads
- Export folders and plant sources (`src/collector/sources/`, `opcua/`, `mqtt/`, `mapping/`), read only.
- The signal map a person confirmed, fetched from the API (`mapping/uplink.py`).

## Does
Normalises values (`normalize/normaliser.py`), keeps them in a local SQLite buffer (`mapping/buffer.py`) and outbox (`outbox.py`), uploads oldest-first with frozen batch ids.

## Writes
HTTP requests to the API only; its own local SQLite state. Never writes to a PLC, MES or CMMS.

## May import
Layer `api | worker | collector`: may import `parser` for local pre-checks. Forbidden: `api`, `worker`, `ai`, `store`, `rules`, `jobqueue` (contract `collector-http-only`).
(From `.importlinter`; `lint-imports` in the CI job `boundaries` enforces it.)

## Checked by
CI job `collector` in `.github/workflows/ci.yml` (`pytest -q`). Installer: `.github/workflows/collector-installer.yml`.

See also: [map/AGENTS.md](../../map/AGENTS.md) (what a change here hits), [docs/ARCHITECTURE.md](../../docs/ARCHITECTURE.md).
