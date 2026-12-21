# Read the plant's historian (brief 300)

Many plants already keep years of machine data in a historian. Racklore reads it, so a new line has months of history on day one
instead of starting empty, and it asks IT for something they already allow: **one read-only account and one URL**.
**Read-only, always:** no code path writes, annotates, deletes or creates anything in a historian. Tests prove it (see "Proof").

```
 historian (PI Web API / Canary / InfluxDB / Ignition) --GET (Influx: one read-only query)--> collector on the plant PC
      tag names + metadata  --> suggested roles (fixed rules, evidence shown) --> a person confirms the map
      recorded values, day by day, resumable --> edge buffer (SQLite) --> HTTPS, oldest first, flagged "late" --> API
```

## What IT needs to grant

| Historian | One account | One URL | What we do with it |
|---|---|---|---|
| AVEVA / OSIsoft PI Web API | A read-only PI identity (read access to the points you choose, no write, no annotate) | `https://<server>/piwebapi` | `GET /dataservers`, `/dataservers/{id}/points`, `/points?path=`, `/streams/{id}/value`, `/streams/{id}/recorded` |
| Canary | A read-only API token | `https://<server>:55236/api/v2` | `GET /browseTags`, `/getLiveData`, `/getTagData` |
| InfluxDB v2 | An API token with **read** permission on one bucket (nothing else) | `https://<server>:8086` | `GET /health`; `POST /api/v2/query` with Flux text built by the collector (see below) |
| Ignition | Either a read-only WebDev resource on the gateway (script below) **or** a read-only database login on the historian database | the gateway URL, or the database DSN | gateway: `GET .../tags`, `.../history`; SQL: allow-listed `SELECT`s on `sqlth_te` and `sqlt_data_*` |

The account and token **stay on the plant PC**. The collector config holds only the *name* of the environment variable that carries
them (`password_env`, `token_env`); a literal secret in the file is refused. Nothing connects in from outside: the collector makes
outbound requests to the historian on your network and outbound HTTPS to Racklore, and listens on nothing.

### InfluxDB: the one POST

InfluxDB reads through `POST /api/v2/query`: a query is a POST there. It is the only POST the collector ever sends to a plant system, and
it is locked three ways: the token can only read; the HTTP client refuses every request except `GET` and a `POST` to exactly that path
(`/api/v2/write` and `/api/v2/delete` fail before they leave the PC); and the Flux text is checked first, with only
`from range filter group sort limit first last keep` allowed. `to()`, `http.post()`, `sql.to()` and `import` are refused. Names in
the query are escaped, so a measurement called `to(bucket)` is just a name.

### Ignition: a read-only gateway resource (optional)

Ignition has no built-in history REST endpoint, so the gateway route is a small WebDev resource your Ignition admin adds. Two `doGet`
scripts, no `doPost`:

- `tags?path=<folder>` returns `{"tags": [{"path", "description", "units", "dataType"}]}` from `system.tag.browse`.
- `history?path=&start=<epoch ms>&end=<epoch ms>&limit=` returns `{"records": [{"t": <epoch ms>, "v": <value>, "q": <quality>}]}` from
  `system.tag.queryTagHistory`, quality 192 and above being good.

If you would rather not add a script, use the SQL route: a read-only login on the historian database and the allow list that
`ignition_allow_list()` writes for the months you ask for (one `SELECT` that reads one tag's values, one that lists tag names). The same
SELECT-only guard as any other SQL source applies, and every session is rolled back.

## 1. Find and map the tags

```
python -m collector.sources.historian tags --config historian.toml --write-map signal-map-draft.toml
```

It lists the historian's tags and suggests the running state, good count, fault code, cycle pulse and e-stop for each machine, with the
evidence for each (the tag name, its description, its type). The same fixed rules as the PLC-program suggestions (brief 281):
**AI never picks.** The machine is the path segment before the leaf (`Plant1.Line1.Filler3.GoodCount` is machine `Filler3`). A historian has
names and a little metadata, not a program, so the suggestions are weaker than from a PLC export: review the draft, then confirm it in the
wizard (or use it as `signal_map_file`). A tag with no machine in its name is listed apart, never dropped.

## 2. Backfill a date range

```
python -m collector.sources.historian backfill --config historian.toml --from 2026-03-10 --to 2026-06-07
```

```toml
api_url = "https://api.example.com"
api_key_env = "COLLECTOR_API_KEY"
connection_id = "<uuid from the wizard>"
state_dir = "C:/ProgramData/ControlsCollector/historian"

[source]
kind = "pi"                                   # pi | canary | influx | ignition
base_url = "https://pi.plant.local/piwebapi"
username = "racklore-readonly"
password_env = "PI_PASSWORD"

[backfill]
page_size = 1000                              # values per request
requests_per_second = 5                       # never more than this against your historian
window_days = 1                               # read all mapped tags a day at a time, so uploads arrive in time order
```

- **Pages and rate.** Each request asks for at most `page_size` values of one tag in one window. At most `requests_per_second` requests a second.
- **Resumable.** Progress (per tag: the newest time handed on, and the last window read to its end) is a small JSON file in `state_dir`. Stop it,
  reboot the PC, lose the network or restart the historian, and the same command continues where it stopped. The only repeat is the page in flight at a
  crash; the API stores each (connection, address, time) once, so that page is harmless.
- **Same path as live data.** Values go into the same edge buffer (brief 283): frozen batches with a batch id, oldest first, resent unchanged until the
  API accepts them. The uplink flags a batch older than five minutes `late`, so history is marked as history. The API stores it in the same
  partitions (brief 293) and builds stops from it exactly as it does for live values.
- **Ingest guards (brief 292).** The collector drops a repeated or out-of-order reading; the API's rules guard counters (rollover, reset), units and gaps
  as for any value. A reading with bad quality, no value or a non-finite value is **skipped, never turned into a number**: a gap stays unknown.
- **The buffer is never flooded.** Backfill pauses at half the buffer's disk cap and lets the uplink drain it, so history cannot push live values out. If the uplink
  cannot drain it, the run stops with status `paused` and can be resumed.
- **Limits.** One run covers at most two years; run longer ranges in parts. A range is a new job (its own progress), so re-running a finished range reads
  nothing, and running an overlapping range sends repeats the API ignores.

## What the plant sees

Nothing changes in the historian: no new tags, points, annotations, tasks or users. In the historian's own audit or access log the collector appears as the one read-only
account, reading the mapped tags a page at a time.

## Proof

| Claim | Where it is checked |
|---|---|
| No module in `collector/sources/historian/` calls a write, post, put, patch or delete (the Influx query and the progress file are the two named exceptions) or holds SQL that changes data | `services/collector/tests/sources/historian/test_historian_no_writes.py` |
| A reader exposes `tags`, `read_page`, `close` and nothing else | the same file |
| The HTTP clients refuse every verb but `GET` (Influx: and the query `POST`) | the same file, `test_historian_readers.py` |
| Flux that writes or imports is refused before it is sent | `test_historian_readers.py` |
| Backfill is paged, rate limited, resumable, skips bad quality and never evicts live data | `test_historian_backfill.py` |
| The simulated PI and InfluxDB record any write attempt, and there is none across 90 days of backfill | `services/plantsim/tests/test_historian_sim.py`, `tests/e2e/test_historian_backfill.py` |
| After a 90-day backfill every stop is stored once, the weekly availability trend and part counts match the line's ground truth, a second backfill changes nothing, and a historian restart mid-run loses nothing | `tests/e2e/test_historian_backfill.py` |

## Simulated historians (for tests only)

`services/plantsim/src/plantsim/servers/historian.py` plays a PI Web API and an InfluxDB v2 holding 90 days of one sample packaging line.
**SAMPLE DATA, labelled as such, never a real plant.** They run in-process and nothing leaves the machine.

## Known limits

- Canary and Ignition are covered by recorded, synthetic answers, not by a simulated server.
- The suggestions rely on tag names and descriptions; a historian with opaque names (`T0042`) gets few suggestions. Map those by hand.
- InfluxDB cannot tell an empty string from a missing value in its CSV answer, so an empty fault-code string reads as "no value". Publish a code (`OK`, `0`) when there is no fault.
- The API rebuilds stops from the first value of each uploaded batch to now. That is correct, and time-ordered backfill keeps each rebuild short, but a backfill of years makes many rebuilds: run long ranges in parts.
