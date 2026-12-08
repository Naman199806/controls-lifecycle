# OPC UA live data (brief 85)

The on-prem collector reads tag values and machine states from an OPC UA server (most PLCs, SCADA
systems and gateways expose one) and sends them to the cloud. Values become process samples (the
same tables as a historian CSV import, so SPC and drift checks use them). Machine stops become downtime
events, which the line KPIs use.

**Read-only by design.** The collector can only read, browse and subscribe. Its OPC UA wrapper has no
write or method-call function, a test checks that none can be reached, and at every start it refuses
to run if its OPC UA user could write any node it reads. It opens no inbound port. It only makes
outbound HTTPS calls to the API.

```
 PLC / SCADA OPC UA server  --(read / subscribe, opc.tcp)-->  collector (plant network)
                                                                 |  disk buffer (SQLite)
                                                                 v
                                     HTTPS, X-API-Key (scope ingest:write)
                    POST /collector/samples  ·  POST /collector/events  -->  API  -->  Postgres (RLS)
```

## 1. Create a read-only OPC UA user

Use a dedicated account that can browse and read, and nothing else. Anonymous access also works
if the server only allows anonymous sessions to read. The collector checks each mapped node's
`UserAccessLevel` and stops with an error when the session could write any of them.

General recipe (every server names it slightly differently):

1. Create a user, for example `cl_reader`, with a long random password.
2. Give it a role or group that has **Browse** and **Read** (and, where listed, **Subscribe** or
   **Monitor**) on the namespace or folders you map. Do **not** grant Write, Call/Execute, History
   Update, or any configure/admin right.
3. If the server has per-tag access (Kepware, Ignition, gateway products), set the mapped tags to
   read-only for that user or role.
4. Run `python -m collector.opcua check --config opcua.toml` (see §4). It reads every mapped node
   and prints `read-only: OK` only if the user cannot write any of them.

Where to find this on common servers:

| Server | Where |
|---|---|
| Siemens S7-1500 (built-in OPC UA server) | TIA Portal: CPU properties → OPC UA → Server → user authentication; user management and roles in the project's security settings. Expose only the tags you need through a server interface marked read-only. |
| Kepware KEPServerEX / ThingWorx Kepware Server | Administration → Settings → User Manager: a user group with Read but not Write on the tags, plus OPC UA Configuration Manager for endpoints. |
| Inductive Automation Ignition | Config → OPC UA → Server Settings and Security; a user source and role with read-only tag permissions. |
| Rockwell (FactoryTalk Linx Gateway / OPC UA connector) | Security settings for the OPC UA endpoint; map the account to a role without write. |

If the server cannot make a user read-only, `allow_writable = true` starts the collector anyway.
Every start then logs a warning. The collector still never writes, but you lose the second line of
defence, so leave this setting off.

## 2. Configure

There is one TOML file with no secrets in it. The API key comes from the environment variable named
by `api_key_env`, or from the DPAPI key file that the file collector's installer writes. The OPC UA
password comes from the environment variable named by `password_env`. Each `machine_id` is the
machine's id from its page in the web app.

```toml
api_url = "https://api.example.com"
api_key_env = "COLLECTOR_API_KEY"
state_dir = "opcua-state"           # disk buffer (live.sqlite3) for offline periods
flush_interval_s = 5                # how often buffered values are uploaded
max_buffer_rows = 1000000           # past this, the oldest samples are dropped (states never are)
# proxy = "http://proxy.plant.local:8080"

[opcua]
endpoint = "opc.tcp://filler3-plc.plant.local:4840"
mode = "subscribe"                  # or "poll" for servers with weak subscription support
interval_ms = 1000                  # sampling / publishing interval (poll period in poll mode)
# username = "cl_reader"            # omit for anonymous
# password_env = "OPCUA_PASSWORD"
# security = "Basic256Sha256,SignAndEncrypt"
# certificate = "client-cert.der"
# private_key = "client-key.pem"

[[opcua.tags]]                      # numeric tags -> process samples
node_id = "ns=2;s=Filler3.FillWeight"
machine_id = "0190d0a8-6a1e-7c2b-9a3e-000000000001"
tag = "Fill weight"                 # becomes the parameter name (created on first value)
unit = "g"

[[opcua.tags]]
node_id = "ns=2;s=Filler3.LineSpeed"
machine_id = "0190d0a8-6a1e-7c2b-9a3e-000000000001"
tag = "Line speed"
unit = "bpm"

[[opcua.states]]                    # machine state -> downtime events
node_id = "ns=2;s=Filler3.State"
machine_id = "0190d0a8-6a1e-7c2b-9a3e-000000000001"
running = [1]
stopped = [0]
idle = [2]
faulted = [3, 4]
reason_node_id = "ns=2;s=Filler3.FaultCode"     # optional: read as the stop's reason code
reasons = { "F12" = "Jam at infeed", "F31" = "Low air pressure" }
```

### State rule table

Each state tag has its own table. Numbers match by value, so `3`, `3.0` and `"3"` are the same code.
Text matches ignoring case and surrounding spaces. Booleans (`true` / `false`) match only booleans.
Without a table, `true` means running, `false` means stopped, and the texts `running`, `stopped`,
`faulted` and `idle` mean those states. A value that matches no rule is logged and counted, and the
machine keeps its previous state. One value cannot map to two states, and the config check rejects it.

| State | What the API does |
|---|---|
| `stopped`, `faulted` | opens a downtime event, with the reason code and text when configured |
| `running` | closes the open event at this timestamp |
| `idle` | closes the open event too: starved or blocked is not a stop of this machine |
| a different stop while one is open | closes the open event and opens a new one |

A downtime event stays open (`is_open`, zero length) until it is closed. KPIs count it from then on.
Reason nodes are subscribed and read before state nodes, so when a fault code changes together with
the state, the code arrives first.

## 3. What gets sent

The upload format is shared with the MQTT collector (brief 86). Both calls need an API key with the
scope `ingest:write`.

```
POST /collector/samples
{"source": "opcua", "machine_id": "<uuid>",
 "samples": [{"tag": "Fill weight", "ts": "2026-12-01T06:00:00+00:00", "value": 500.2, "unit": "g"}]}

POST /collector/events
{"source": "opcua", "machine_id": "<uuid>",
 "events": [{"kind": "state", "state": "faulted", "ts": "2026-12-01T06:10:00+00:00",
             "reason_code": "F12", "reason_text": "Jam at infeed"}]}
```

- At most 5000 samples or events per call. Values must be finite numbers. Timestamps carry an offset
  and are the server's source timestamp in UTC (the server timestamp if there is none).
- A value is stored once per parameter and timestamp. A resend counts as a duplicate and never
  overwrites the stored value. States at or before the newest stored state are ignored, so a resend
  is harmless.
- The machine's `live_source` row records the tags seen, `last_seen` (the last upload) and the
  newest state. `GET /collector/sources` (scope `plant:read`) lists them for the settings page.
- Text tags, bad-quality readings, NaN and infinity are skipped and counted, never sent.

## 4. Run

```
set COLLECTOR_API_KEY=...            (or install the key with `collector configure --key-only`)
python -m collector.opcua check  --config opcua.toml      # read every mapped node once, check read-only
python -m collector.opcua browse --config opcua.toml --node "ns=2;s=Filler3"   # find node ids
python -m collector.opcua run    --config opcua.toml      # collect and upload until stopped
```

`check` prints each node's value, and for state tags the state it maps to. It exits with 0 when all
is well, 1 when some node could not be read, and 2 when the user can write.

## 5. Offline and failure behaviour

- **API or network down.** Values stay in `state_dir/live.sqlite3` and are retried after 5 s, 10 s,
  20 s and so on, up to 15 min. A 401 or 403 is retried too, so you can fix the key without losing
  data. A 400, 404, 413 or 422 (for example a `machine_id` the API does not know) drops that batch
  and counts it under `rejected`, so one bad mapping cannot block the rest.
- **OPC UA server down.** The collector reconnects after 1 s, 2 s, 4 s and so on, up to 60 s.
  Buffered data keeps uploading in the meantime. After a reconnect, the first state reading is sent
  again, and the API ignores it if nothing changed.
- **Buffer full.** Past `max_buffer_rows` samples, the oldest are dropped and counted under
  `dropped`. Machine states are never dropped.

## 6. Troubleshooting

| Symptom | Look here |
|---|---|
| `COLLECTOR_OPCUA_UNAVAILABLE` | the endpoint URL, firewall (outbound to port 4840 from the collector host), server certificate trust |
| `COLLECTOR_CONFIG_INVALID ... can write` | the OPC UA user has write rights: see §1 |
| A tag never shows up | `check` shows its value. Text and bad-quality values are skipped. |
| Stops have no reason | `reason_node_id` must be readable, and its value must change before or with the state |
| `rejected` grows | the `machine_id` in the config does not exist in this tenant (HTTP 404) |
