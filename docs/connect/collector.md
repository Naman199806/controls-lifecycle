# The live connection collector: a guide for plant IT

The collector is a small program on a PC or VM inside the plant network. It **reads** a line's signals from a
plant system (PLC / OPC UA server, MQTT broker, historian, MES or a read-only database) and sends them **out**
to the Controls Lifecycle API over HTTPS. That is all it does.

| | |
|---|---|
| Direction | Outbound HTTPS (TCP 443) to the API only. No inbound port, no listening socket, no VPN. |
| Plant systems | Read-only: browse, read, subscribe. There is no write, publish, call, insert or update in the code; a test (`services/collector/tests/sources/test_no_writes.py`) proves it on every build. |
| Secrets | Stay on the collector host, in environment variables. The config file holds only their **names**; the cloud never sees a plant password or token. |
| Outages | Store-and-forward: values go to a local SQLite buffer first and are sent when the API is reachable again. See [A long time offline](#a-long-time-offline). |
| Footprint | One process, ~60 MB RAM, a few MB of disk per day per line. |

One collector can run several connections (one `.toml` per line or source).

**On Windows, use the installed collector instead of the steps below** (MSI, no Python): it runs every connection
made on the web once its address and password are typed with `collector connection set <id>`. Exact steps:
[collector-install.md](../pilot/collector-install.md). The rest of this page is for Docker and for running by hand.

## 1. Create the connection in the app

*Settings › Integrations › Live connections › Connect a line.* Pick the line and the source kind and give the
endpoint a name people recognise ("Line 1 KepServer"). The wizard shows a config file with the connection's ID.

## 2. Create a read-only login on the plant system

Each source page says how: [OPC UA](opcua.md) · [MQTT / Sparkplug B](mqtt.md) · [PI Web API](pi.md) ·
[Canary](canary.md) · [MES (REST or SQL view)](mes.md) · [read-only SQL](sql.md).

## 3. Install

### Windows service

```powershell
# as an administrator, Python 3.12 installed (or the packaged installer from services/collector/packaging)
py -3.12 -m pip install "collector[opcua,windows]"          # the wheel your account team sends you
mkdir C:\ProgramData\ControlsCollector\connections
# save the wizard's config as C:\ProgramData\ControlsCollector\connections\line1.toml, fill in the address
setx /M COLLECTOR_API_KEY "<an API key with the ingest:write scope, from Settings › API keys>"
setx /M OPCUA_PASSWORD "<the read-only user's password>"
py -3.12 -m collector.mapping test --config C:\ProgramData\ControlsCollector\connections\line1.toml
py -3.12 -m collector.mapping.service --config C:\ProgramData\ControlsCollector\connections install
py -3.12 -m collector.mapping.service start
```

The service is called **ControlsLiveConnection** ("Controls Lifecycle live connection collector (read-only)").
Run it as a local service account with no rights beyond reading its own folder.

### Docker image

```dockerfile
# services/collector/Dockerfile (see the PR's integration notes)
FROM python:3.12-slim
RUN useradd --system --uid 10001 collector
COPY packages/parser /src/parser
COPY services/collector /src/collector
RUN pip install --no-cache-dir /src/parser "/src/collector[opcua]"
USER collector
VOLUME ["/etc/collector/connections", "/var/lib/collector"]
ENTRYPOINT ["python", "-m", "collector.mapping.service", "--config", "/etc/collector/connections", "foreground"]
```

```sh
docker run -d --name controls-collector --restart unless-stopped \
  -e COLLECTOR_API_KEY -e OPCUA_PASSWORD \
  -v /opt/collector/connections:/etc/collector/connections:ro \
  -v /opt/collector/state:/var/lib/collector \
  controls/collector:latest
```

Set `state_dir = "/var/lib/collector/line1"` in the config so the buffer survives a restart. No `-p`: the
container listens on nothing.

## 4. Test, map, preview, turn on

`python -m collector.mapping test --config line1.toml` connects with the read-only login, browses tags /
topics / columns and reports the result to the wizard. In the wizard a person maps each machine's run state,
good count, reject count, fault code and speed (names suggest a mapping; a person ticks each row), checks a
10 minute preview of events and KPIs, then turns the connection on.

## The config file

```toml
api_url = "https://api.example.com"        # https only
api_key_env = "COLLECTOR_API_KEY"          # an ingest:write key
connection_id = "<from the wizard>"
state_dir = "C:/ProgramData/ControlsCollector/state/line1"
flush_interval_s = 5        # how often buffered values are sent
health_interval_s = 60      # heartbeat: up / down, buffered count, clock (drift check)
map_refresh_s = 60          # how often the confirmed map is re-read

[source]
kind = "opcua"              # opcua | mqtt | sql | pi | canary | mes_rest | mes_sql
# ... the source's keys (see its page). Secrets: *_env names only; a password = "..." line is refused.
```

Unknown keys are refused, so a typo cannot silently turn something on, and there is no key that writes.

## Health

The app shows, per connection: last value seen, signals that stopped changing (stale after 10 min), gaps
longer than 5 min in the last hour, the collector's clock drift (warned above 60 s: fix NTP on the host), and
values waiting to send. A collector that reports "down" (or sends nothing for 10 min) raises
**Connection down: <endpoint> (<line>)** on the line.

## What the API does with the values

`rules.signals` (deterministic, no AI) turns state changes into run / stop events with reasons from fault
codes, counter differences into good and reject counts per hour and shift, then computes OEE, downtime by
reason and MTBF / MTTR with the same definitions as file imports (ISO 22400-2). Every number traces back to
the raw values it came from.

## A long time offline

While the server cannot be reached, values wait on the plant PC's disk.

| What | How it works |
|---|---|
| Limit | Disk space, not a count: at most **2 GB** for all connections together (`buffer_max_mb`), always leaving **1 GB** of the disk free (`buffer_free_floor_mb`). Both are in `collector.toml`. |
| How long it lasts | A packed value takes about 4 to 6 bytes. 60 machines with a part count a second and one analog value a second each fit 7 days several times over. |
| What it says | The heartbeat, `collector doctor` and the warnings say "holds about N hours at the current rate", from the measured rate. |
| At the limit | First, the oldest **speed** values (the signals mapped as speed) are thinned: each minute keeps its first, last, lowest and highest value, unchanged. Nothing is averaged. Counters, states and fault codes are never thinned. Only when that is not enough is the oldest stretch of everything dropped. |
| What the server is told | A thinned stretch appears in the connection's health log. A dropped stretch is a gap, and the numbers are worked out without it. |
| Catching up | After more than two hours offline, values read now are sent beside the backlog, so the live picture does not wait for it. |

Update the server before the collector: an older server cannot take the thinned marks (the collector keeps them until it can).

The `python -m collector.opcua` and `python -m collector.mqtt` commands use the same disk limit. They do not know which
tags are analog, so they thin nothing; dropped values are told to the server as the tag `collector_dropped_values` on the
machine. Their machine states are never dropped.
