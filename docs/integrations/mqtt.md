# MQTT and Sparkplug B live data

The on-prem collector can subscribe to an MQTT broker and turn plain JSON topics or Sparkplug B
edge-node metrics into **samples** (process values) and **machine states** (running, stopped, faulted,
idle, with a stop reason). It uploads them over HTTPS to `POST /collector/samples` and
`POST /collector/events` (the same API the OPC UA collector uses, see `opcua.md`). The live line page
(`/lines/<id>/live`) shows the result.

## Read-only by design

The collector **only subscribes**. It never publishes to the broker:

- the client wrapper has no `publish` and no `will_set`, and the inner paho client's `publish` and `will_set`
  raise `COLLECTOR_MQTT_READ_ONLY`;
- there is no last-will message, so the broker never publishes on the collector's behalf;
- it never subscribes to Sparkplug `NCMD`, `DCMD` or host `STATE` topics and never sends them. It is
  **not** a Sparkplug primary host application and does not send "Rebirth" requests: after a restart it
  waits for each edge node's next birth (edge nodes rebirth whenever they reconnect).

The only packets on the wire are MQTT protocol packets: CONNECT, SUBSCRIBE, PUBACK, PINGREQ, DISCONNECT.
`services/collector/tests/mqtt/test_mqtt_broker.py` asserts this against a real (in-process) broker.

### Give the collector a read-only broker account

Create a broker user that may subscribe to the topics below and may not publish anywhere. Examples:

- **Mosquitto** (`acl_file`): `user collector-ro` then `topic read spBv1.0/Plant1/#` and `topic read plant/line1/#`.
- **HiveMQ / EMQX**: an ACL rule that allows `subscribe` on those filters and denies `publish` on `#`.

## Configure

`mqtt.toml` next to the collector (secrets are never in the file, only the names of env vars):

```toml
batch_seconds = 5          # upload every 5 s
max_batch = 5000           # samples per upload call (API cap)

[api]
api_url = "https://api.example.com"
api_key_env = "COLLECTOR_API_KEY"   # API key with scope ingest:write

[broker]
host = "broker.plant.local"
port = 8883
tls = true                   # plain 1883 only with allow_insecure = true (broker on the same host)
ca_file = "plant-ca.pem"     # optional
client_id = "racklore-collector-line1"
username = "collector-ro"
password_env = "MQTT_PASSWORD"

# Plain JSON: one topic -> one tag
[[json_topic]]
topic = "plant/line1/press/temperature"
machine_id = "0193a0f2-...-machine-uuid"      # copy from the machine page
tag = "Press temperature"
unit = "degC"
value_key = "data.value"    # dotted path; omit for a bare number payload
ts_key = "ts"               # ISO 8601 or epoch s / ms; omit to use the receive time

# Plain JSON: a machine state (wildcards + and # are allowed)
[[json_topic]]
topic = "plant/line1/press/state"
machine_id = "0193a0f2-...-machine-uuid"
kind = "state"
value_key = "state"
reason_code_key = "reason"
reason_text_key = "reason_text"
states = { "1" = "running", "2" = "stopped", "3" = "faulted", "4" = "idle" }

# Sparkplug B: one device (omit device_id for node-level metrics)
[[sparkplug]]
group_id = "Plant1"
edge_node_id = "Line1Edge"
device_id = "Filler"
machine_id = "0193a0f2-...-machine-uuid"
state_metric = "Status/State"
reason_code_metric = "Status/StopReason"
reason_text_metric = "Status/StopText"
metrics = { "Process/Temperature" = { tag = "Filler temperature", unit = "degC" }, "Process/Level" = "Fill level" }
# all_metrics = true      # or: every numeric metric becomes a tag named after the metric
```

Check it and see the exact subscriptions: `python -m collector.mqtt --config mqtt.toml --check`.
Run it: `python -m collector.mqtt --config mqtt.toml` (with `COLLECTOR_API_KEY` and `MQTT_PASSWORD` set).

### State rule table

A raw state value maps to `running | stopped | faulted | idle` by a fixed table, overridable per binding
with `states`:

| State | Default raw values (case-insensitive) |
|---|---|
| running | running, run, producing, production, execute, executing, started, auto, `true` |
| stopped | stopped, stop, stopping, down, off, held, holding, paused, `false` |
| faulted | faulted, fault, error, alarm, aborted, aborting, tripped, e-stop, estop, emergency stop |
| idle | idle, starved, blocked, waiting, standby, ready, suspended |

Numeric codes (PackML, vendor enums) need a `states` table: `3` and `3.0` match the key `"3"`.
An event is sent only when the state changes. The stop reason is the latest reason metric / field seen
**at or before** the state change (a reason in the same message counts), so publish the reason with or
before the state.

## Sparkplug B handling

- Payloads are decoded with the Sparkplug B protobuf schema (spec 3.0, `sparkplug_b.proto`), built in
  code: no generated files. Signed integers are read as two's complement; DataSet / Template values are skipped.
- `NBIRTH` starts a node session (aliases reset, `bdSeq` recorded). `DBIRTH` adds device metrics. Births
  carry current values, which are uploaded as samples too.
- `NDATA` / `DDATA` before a birth are dropped and counted (`awaiting_birth`). Aliases resolve through the
  birth certificates; an alias from an older session is counted as `unknown_alias`.
- `seq` (0-255, per edge node) gaps are counted (`seq_gaps`) and logged; processing continues.
- `NDEATH` with the current `bdSeq` ends the session; a stale `NDEATH` (older `bdSeq`) is ignored.
- `bdSeq` and `Node Control/*` metrics are never uploaded as process values.

## Uploads and limits

Samples and events are grouped per machine and sent in calls of at most 5000. A failed upload
(network, 5xx, 401/403) stays buffered in memory and is retried on the next flush; 400/413/415/422 drops
that batch. The buffer holds at most 200 000 items (oldest dropped and counted). Payloads over 1 MB
(Sparkplug) or 256 KB (JSON) are skipped.

## Live line status

`GET /lines/{line_id}/live?params=4&day_start=<local midnight ISO>` (scope `plant:read`) returns, per
machine: current state with a text label, since when and for how long, stop reason, source (`mqtt` or
`opcua`), last data time and a `stale` flag (no data for 5 min), running % today, stops and downtime
today, and the last 30 values of up to `params` (0-8) parameters with the newest data.

**Running today** = share of the window from `day_start` to now that is not inside a stopped or faulted
event. Idle counts as available. It is arithmetic over stored events, not a rule verdict and not AI.

The web page polls every 10 s and pauses while the browser tab is hidden. Without an API configured it
animates a simulated line.

## Error codes

| Code | Meaning |
|---|---|
| `COLLECTOR_CONFIG_INVALID` | `mqtt.toml` has a problem; the message lists every issue |
| `COLLECTOR_MQTT_PAYLOAD_INVALID` | a message could not be decoded; counted and skipped |
| `COLLECTOR_MQTT_READ_ONLY` | something tried to publish or subscribe to a command topic; refused |
| `COLLECTOR_UPLOAD_FAILED` | upload to the API failed (retryable or not, see above) |
