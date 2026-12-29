# Data flow

```mermaid
flowchart LR
  subgraph OT["Plant OT network"]
    PLC["PLCs / HMIs / SCADA<br/>(OPC UA, MQTT broker)"]
    EXP["Export folders<br/>L5X, AML, GX CSV"]
    SQL["Plant SQL (Power BI source)"]
  end
  subgraph IT["Plant IT network"]
    COL["Collector (Windows service)<br/>no listening port"]
    USR["Browsers / phones"]
  end
  subgraph SVC["Racklore: cloud region, or the on-site server"]
    PROXY["HTTPS edge (TLS)"]
    API["API (FastAPI)"]
    WRK["Worker (jobs)"]
    DB[("Postgres<br/>row-level security per company")]
    OBJ[("Object storage<br/>uploaded files, exports")]
    AUTH["Supabase Auth / GoTrue"]
  end
  IDP["Your identity provider<br/>Microsoft Entra ID / Google Workspace"]
  AI["AI provider (optional, off by default)"]
  CMMS["Your CMMS (MaintainX / Fiix)"]

  PLC -- "read / subscribe only" --> COL
  EXP -- "read-only file open" --> COL
  SQL -- "allow-listed SELECT, rolled back" --> COL
  COL -- "HTTPS 443 outbound, API key" --> PROXY
  USR -- "HTTPS 443" --> PROXY
  PROXY --> API
  API --> DB
  API --> OBJ
  WRK --> DB
  WRK --> OBJ
  USR -- "OIDC sign-in" --> AUTH
  AUTH -- "OpenID Connect" --> IDP
  API -. "only if AI is on: request text" .-> AI
  WRK -- "read-only HTTPS (GET / FindRequest)" --> CMMS
```

Arrows show who opens the connection. **Nothing opens a connection into the plant network**, and nothing
flows from the service back to a controller: there is no write path to draw.

| Flow | Opened by | Protocol | What moves | Code / config |
|---|---|---|---|---|
| Controller exports | collector | HTTPS out, `X-API-Key` | the export file | `services/collector/src/collector/upload.py`, `docs/collector.md` |
| Live state, alarms | collector | OPC UA read/subscribe, MQTT subscribe; HTTPS out | tag values, states | `services/collector/src/collector/opcua/readonly.py`, `services/collector/src/collector/mqtt/client.py` |
| Plant SQL | collector | read-only login, SELECT only | allow-listed query results as CSV | `services/collector/src/collector/sql/guard.py` |
| People | browser | HTTPS | what they type and upload | `deploy/onprem/Caddyfile` (TLS, HSTS) |
| Sign-in (SSO) | browser -> Supabase Auth -> your IdP | OpenID Connect | identity claims (email, name) | `services/api/src/api/core/sso.py`, [sso.md](sso.md) |
| CMMS import | worker | HTTPS, read-only client | assets, parts, work orders | `packages/parser/src/parser/cmms/maintainx.py`, `packages/parser/src/parser/cmms/fiix.py` |
| AI (optional) | API / worker | HTTPS | the request text only (fault text, manual excerpts) | `packages/ai/src/ai/core/config.py` |
| Tenant export | admin's browser | HTTPS, signed link | a zip of your data | `services/api/src/api/routes/tenant_admin.py` |

## What the source says about itself

A live connection's heartbeat (`POST /connections/{id}/collector/health`) also carries `identity`: what the PLC, server
or broker reports about itself (manufacturer, product, version, serial number, certificate fingerprint, namespaces,
Sparkplug node names), read only. It is plant data, stored per company. See
[source-identity](../connect/source-identity.md).

## What the plant PC says about itself

The collector's heartbeat (`POST /collector/heartbeat`, every 60 s) carries one block, `pc`, about the PC it runs on and
about our own program. **Nothing about people, the network or other programs**: no user names, no addresses, no process
or software list, no Windows event log. Outside its own folder the collector only checks that two Windows registry keys
exist and reads its own service's configuration (`services/collector/src/collector/pc_health.py`). `collector pc` on the
plant PC prints exactly what is sent.

| Field | What it is | Why it leaves the plant |
|---|---|---|
| `disk_free_bytes` | free space on the disk that holds the collector's state | to warn before the disk is full and readings are lost |
| `disk_shrink_bytes_per_day` | how fast that free space shrinks | to say how many days are left |
| `memory_bytes` | memory used by the collector itself | to diagnose a collector that crashes |
| `starts` | the collector's starts in the last 7 days: the time, and why (update, power, crash, restart, first) | to notice a PC that keeps losing power or a collector that keeps crashing |
| `windows_up_s` | how long Windows has been running | to tell a restart of the PC from a restart of the collector |
| `restart_pending` | whether Windows is waiting to restart | to warn when the service would not come back |
| `service_start` | our service's start setting (automatic, delayed, manual, disabled, not installed) | to say "will not start after a restart" before it happens |
| `utc_offset_min` | the PC's offset from UTC | to show times as the plant reads them and send no notice at night |

The same facts and the problems found in them are stored per company (`collector_pc`, row-level security).

On-site install: every box in "Racklore" runs on your server (`deploy/onprem/docker-compose.yml`); only the
proxy publishes a port, and there is no outbound connection unless you turn AI on
(`tests/e2e/test_compliance.py::test_onprem_compose_runs_without_cloud_and_ai_is_optional`).
