# Read-only toward plant systems: the proof

The rule (`CLAUDE.md`, first hard rule): **no code writes to a PLC, robot, HMI, MES or CMMS.** Here is how
each connection is built so that it cannot, and the test that fails if someone tries.

## Controllers and HMIs (OPC UA)

* The collector's OPC UA session can read, browse and subscribe, and nothing else. The underlying client is
  private and never handed out; no object with `write_value` or `call_method` leaves the module
  (`services/collector/src/collector/opcua/readonly.py`).
* Before it reads anything, the collector checks the user's access level on every mapped node and refuses
  to run if the user could write one (`check_read_only`). Use a read-only OPC UA user
  (`docs/integrations/opcua.md`).
* Tests: `services/collector/tests/opcua/test_opcua_readonly.py` (no write/call path reachable, refusal on
  a writable user), `services/collector/tests/opcua/test_opcua_alarms.py`.

## MQTT brokers

* Subscribe-only client: the wrapper has no publish method, the inner client's `publish` and `will_set`
  raise, there is no last-will message, and Sparkplug command topics (NCMD/DCMD) are refused as
  subscriptions (`services/collector/src/collector/mqtt/client.py`).
* Tests: `services/collector/tests/mqtt/test_mqtt_broker.py`, `services/collector/tests/mqtt/test_mqtt_sparkplug.py`.

## Export folders

* Files are opened read-only and never moved, changed or deleted; a read-only share is enough
  (`docs/collector.md`, `services/collector/src/collector/scanner.py`).

## Plant SQL databases

* SELECT only, allow-listed by name, read-only login and transaction, always rolled back
  (`services/collector/src/collector/sql/guard.py`, `services/collector/tests/sql/test_sql_source.py`).

## CMMS (MaintainX, Fiix)

* MaintainX: GET only. Fiix: its API is RPC over POST, so the client builds only `FindRequest` and the
  transport refuses every other RPC before sending (`packages/parser/src/parser/cmms/fiix.py`).
* Tests: `packages/parser/tests/cmms/test_clients.py` (`test_clients_have_no_write_methods`,
  `test_anything_that_could_write_is_refused_before_sending`).

## MES

* MES data arrives as CSV exports, or through an optional collector source that reads the plant's published export
  with REST `GET` or SQL `SELECT` only (`services/collector/src/collector/sources/mes.py`).

## The collector is outbound-only

* It listens on no port. It connects out over HTTPS (443) to the API URL only, or through your proxy;
  `http://` is refused unless explicitly allowed (`services/collector/src/collector/config.py`,
  `docs/collector.md`). The API key is never in the config file (DPAPI-encrypted on Windows).
* When the API is unreachable, uploads wait in a local queue and retry (`services/collector/src/collector/outbox.py`).

## Air-gapped mode

* The on-site stack (`deploy/onprem/docker-compose.yml`) runs the database, sign-in, API, worker and web app
  on one server. Only the HTTPS proxy publishes a port; there is no cloud dependency and AI is off unless
  `AI_PROVIDER` is set. A test fails if a cloud hostname appears in the compose file or a second service
  publishes a port (`tests/e2e/test_compliance.py::test_onprem_compose_runs_without_cloud_and_ai_is_optional`).

## What "write" does exist

People write records about their own work: incidents, LOTO entries, SOPs, work-order notes. Those go to our
database, never to equipment. LOTO records describe what a person did at the machine; nothing controls it
(`docs/compliance/loto.md`). AI proposes and explains; fixed rules decide, and nothing it says reaches a
controller (`packages/rules/`).
