# OT network fit: where it sits, what to open, what to give it

For the OT network engineer. Everything here is **read-only toward the plant** and **outbound-only from the
plant**: nothing opens a connection into your OT network, and nothing the service does can write to a controller
([read-only.md](read-only.md)). Rules apply to both options; pick the one your zoning policy prefers.

`<api-host>` is the address of your Racklore API (we tell you at onboarding; on-site installs: your own server).
Run the [pre-flight tool](preflight/README.md) on the collector host before the change window and attach its report.

## Option A: cloud, outbound-only HTTPS from level 3 / 3.5

The collector runs on one Windows host in the site's Level 3 (operations) or the Level 3.5 DMZ. It reads from
Level 2 and below and connects **out** to the cloud API over HTTPS 443. No inbound port, no listening socket
(proved by `services/collector/tests/test_no_listener.py`).

```mermaid
flowchart TB
  subgraph L5["Level 4-5: enterprise / internet"]
    API["Racklore API<br/>(HTTPS 443)"]
    USR["Plant users' browsers"]
  end
  subgraph DMZ["Level 3.5: industrial DMZ"]
    FW["Firewall<br/>allow OUT tcp/443 to api-host only<br/>deny all IN from level 4-5"]
  end
  subgraph L3["Level 3: site operations"]
    COL["Collector host<br/>(Windows service, no listening port)"]
    OPCSRV["OPC UA aggregation server<br/>Kepware / Ignition / FactoryTalk Linx / Siemens"]
  end
  subgraph L2["Level 2 and below: control"]
    PLC["PLCs, HMIs, drives"]
  end
  PLC --> OPCSRV
  COL -- "OPC UA read / browse / subscribe<br/>(tcp/4840, inside the plant)" --> OPCSRV
  COL -- "outbound HTTPS 443, API key" --> FW
  FW --> API
  USR -- "HTTPS 443" --> API
```

* The collector talks to the **aggregation server**, not to controllers. That server already holds your tag security.
* Arrows show who opens the connection. Nothing crosses the DMZ inward.

## Option B: DMZ relay (nothing from level 3 reaches the internet directly)

When policy forbids a level-3 host from reaching the internet, run a forward proxy or the on-site Racklore server
in the Level 3.5 DMZ. The collector then connects to the relay **inside** the plant; only the relay goes out.

```mermaid
flowchart TB
  subgraph L5["Level 4-5"]
    API["Racklore cloud API<br/>(or leave the DMZ server standalone: air-gapped)"]
  end
  subgraph DMZ["Level 3.5: industrial DMZ"]
    RELAY["Relay: HTTPS forward proxy<br/>or on-site Racklore server (deploy/onprem)"]
    FW2["Firewall: OUT tcp/443 from relay to api-host only"]
  end
  subgraph L3["Level 3"]
    COL["Collector host"]
    OPCSRV["OPC UA aggregation server"]
  end
  subgraph L2["Level 2 and below"]
    PLC["PLCs, HMIs"]
  end
  PLC --> OPCSRV
  COL -- "OPC UA read-only (tcp/4840)" --> OPCSRV
  COL -- "HTTPS 443 (proxy setting or direct to on-site server)" --> RELAY
  RELAY --> FW2 --> API
```

Relay choices: (1) an authenticated HTTP proxy in the DMZ, set as `proxy` in the collector config
([collector.md](../collector.md)); (2) the on-site server from `deploy/onprem/` placed in the DMZ, which needs no
internet at all (AI stays off) and is the air-gapped mode ([README.md](README.md)).

## The exact firewall rules

Direction is from the initiator. "Default" = everything not listed is denied.

| # | From | To | Port | Dir | Option | Why |
|---|---|---|---|---|---|---|
| 1 | Collector host (L3) | `<api-host>` | tcp/443 | out | A | uploads and live data over TLS |
| 2 | Collector host (L3) | DMZ relay | tcp/443 or the proxy's port (3128, 8080) | in-plant | B | same traffic, through the relay |
| 3 | DMZ relay | `<api-host>` | tcp/443 | out | B | the relay's only internet rule |
| 4 | Collector host (L3) | OPC UA server | tcp/4840 (or the server's port, e.g. 49320 Kepware, 62541 Ignition) | in-plant | A, B | read / browse / subscribe only |
| 5 | Collector host | DNS server | udp+tcp/53 | in-plant | A, B | resolve `<api-host>` |
| 6 | Collector host | time source | udp/123 | in-plant | A, B | TLS and OPC UA certificates need a correct clock |
| 7 | Users' browsers | `<api-host>` | tcp/443 | out (IT network) | A | the web app |
| 8 | anything | Collector host | none | in | A, B | **no inbound rule exists; do not add one** |
| 9 | anything on OT | the internet | any | out | A, B | **denied**; only rule 1 or 3 is allowed |

* TLS 1.2 or newer; certificate from a public CA. If a gateway inspects TLS, exempt `<api-host>` (simplest) or
  install the gateway CA on the collector host; the pre-flight tool tells you which case you are in.
* Allow-list by name where your firewall supports FQDN objects; the address may change.
* Optional, off by default: tcp/443 to an AI provider from the server (on-site only). Not needed for the collector.
* Optional MQTT (tcp/1883 or 8883, subscribe-only) and SQL (tcp/1433 etc., allow-listed SELECT) sources add one
  in-plant rule each, from the collector to that broker or database; see [read-only.md](read-only.md).

## Read-only account recipes

Create a dedicated account for the collector. Grant **read, browse and subscribe on the nodes you map; nothing
else.** The collector checks every mapped node's access level at start and **refuses to run** if the account
could write one (`services/collector/src/collector/opcua/readonly.py`), so a mistake here stops the collector
instead of widening access. Test the account with the pre-flight tool, then
`collector doctor` ([collector.md](../collector.md)).

### Kepware (KEPServerEX / ThingWorx Kepware Server)

1. Settings > User Manager > create user group `racklore_readonly`, user `svc_racklore`.
2. On the group set **Browse: Allow**, **Read: Allow**, **Write: Deny**, **Dynamic address: Deny**.
   Under Project Permissions leave "Edit project properties", "Modify channels" and "Modify devices" Denied.
3. OPC UA Configuration Manager: enable one endpoint with **SignAndEncrypt** (Basic256Sha256), disable
   **None** and anonymous login, trust the collector's client certificate on the *Trusted Clients* tab.
4. Verify: sign in as the user in the Quick Client and try a write: it must say *Bad_UserAccessDenied*.

### Ignition (Inductive Automation)

1. Config > Security > User Sources: create user source (or a role in your existing one) `racklore_readonly`.
2. Config > OPC UA > Server Settings: security policy **Basic256Sha256 / SignAndEncrypt**, anonymous off; add the
   collector's certificate under *Security* > *Quarantined* > Trust.
3. Config > Tag Security (Tag Provider > Security): for the tag folders to share, **Read Only** = role
   `racklore_readonly`; **Read/Write**, **Edit** = your own engineering roles only.
4. Config > OPC UA > Server Settings: set *Allow remote tag writes* to off if the project does not need it.
5. Verify: from the Designer's OPC Browser as that role, a write is refused.

### FactoryTalk / Rockwell (FactoryTalk Linx OPC UA, FactoryTalk Security)

1. FactoryTalk Administration Console > System > Users and Groups: create group `Racklore Read Only`, user `svc_racklore`.
2. System > Policies > Security Policy > *Securable Actions* > Common > **Read** allowed, **Write** *denied*
   for that group at the area / data-server level; deny "Alarm and Event" acknowledge too.
3. FactoryTalk Linx Gateway / OPC UA Server: enable the UA endpoint with **Basic256Sha256 SignAndEncrypt**,
   anonymous off; trust the collector's certificate in the endpoint's certificate store.
4. Controllers are not touched: no CIP Security change, no RSLogix / Studio 5000 access for this account.
5. Verify: a write from a test client as that user returns a security error.

### Siemens (S7-1200/1500 OPC UA server, SIMATIC NET, or a WinCC/UA gateway)

1. TIA Portal, PLC properties > OPC UA > Server > Security: enable **Sign & Encrypt**, disable *Guest* (anonymous)
   authentication, create user `svc_racklore` (Runtime user management).
2. Only the variables you share get *Accessible from HMI/OPC UA* with **Read** access level; keep *Writable* off.
   (This is per-variable in the PLC's data block, so engineering controls exactly what the collector can see.)
3. PLC > OPC UA > Server > Secure channel > trust the collector's client certificate (Certificate Manager).
4. Compile only the OPC UA section change; do not change the program. Download in a maintenance window.
5. Verify: a client write to a shared variable returns *Bad_NotWritable*.

For every server: no write role, no method-call right, no historical-edit right, certificate pinned to the collector
host, account password in the collector's secret store (Windows Credential Manager under the service account;
`services/collector/src/collector/service.py`), rotated on your normal schedule.

## Standards mapping

How the product meets IEC 62443-3-3 system requirements and the NIST Cybersecurity Framework controls that apply to
a read-only monitoring system, with an honest *met* or *planned* (with a date): [controls-mapping.md](controls-mapping.md).
