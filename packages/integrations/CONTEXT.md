# integrations

One job: clients for outside systems, one subpackage each: `copia`, `sparetech`, `plantkit`.

## Reads
- Third-party APIs and, for `plantkit`, plant servers (OPC UA, MQTT, SQL) read-only.

## Does
Wraps each external call with timeouts and typed errors; `plantkit` is the read-only plant connector kit used by tests and the collector's sources.

## Writes
Typed results to the caller. Never writes to a plant system.

## May import
Layer `rules | jobqueue | store | cad | integrations | reports` (independent siblings): may import `parser` only. Never `api`, `worker`, `collector`, `fastapi`, `starlette`, and never a sibling.
(From `.importlinter`; `lint-imports` in the CI job `boundaries` enforces it.)

## Checked by
CI job `integrations` (`copia` and `sparetech` tests). `plantkit` runs in `.github/workflows/plantkit-real-servers.yml` against real servers.

See also: [map/AGENTS.md](../../map/AGENTS.md) (what a change here hits), [docs/ARCHITECTURE.md](../../docs/ARCHITECTURE.md).
