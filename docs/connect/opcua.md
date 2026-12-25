# Connect OPC UA (PLC, KepServerEX, Ignition, any OPC UA server)

Read-only: the collector opens a session, **browses** the address space, **reads** and **subscribes** (data
change). It never writes a value or calls a method. Before it subscribes it checks the session's user: if the
user could write any mapped node, it refuses to run.

## Create a read-only user on the server
* **KepServerEX:** *User Manager* → new user group "Read only" with *I/O Tag Read* only (untick Write, Dynamic
  Addressing, System Tag Write); add a user in it. *OPC UA Configuration* → enable the endpoint with
  Basic256Sha256 Sign & Encrypt.
* **Ignition:** *Config › OPC UA › Security*: a user source with a role mapped to read-only tag access.
* **Siemens S7-1500 built-in server:** *Runtime licences › OPC UA*, user management with *read* rights only;
  set the exposed tags to *accessible from HMI/OPC UA* but not *writable*.

## Config
```toml
[source]
kind = "opcua"
endpoint = "opc.tcp://10.0.0.5:4840"
username = "controls-ro"          # omit for anonymous (if the server only allows read for anonymous)
password_env = "OPCUA_PASSWORD"
security = "Basic256Sha256,SignAndEncrypt"   # or "None" on an isolated test network
certificate = "client-cert.der"   # needed when security is not None
private_key = "client-key.pem"
browse_depth = 4                  # levels under Objects to list in the wizard
```

## What to map
Per machine: the state tag (e.g. `MachineState`, PackML `State.CurrentState`), the good and reject counters,
the current fault / alarm code, and speed if you have it. Values for states default to 1 running, 0 stopped,
2 idle, 3 faulted, and the words Running / Stopped / Faulted / Idle / Starved / Blocked; set your own in the map.

Firewall: collector → OPC UA server on the server's port (default 4840). Collector → API on 443.

## After a dropped link (brief 336)

The collector tries, in order: (1) it keeps its session and subscription on the server and takes them back
(*TransferSubscriptions*), so the server's queue arrives; (2) if the server has forgotten them or the queue
overflowed, it asks for the missed stretch with *HistoryRead*; (3) what neither gives back is recorded as a **gap**,
shown on the line's page and in the KPI's trust label, and counted neither as running nor as stopped. All of this
reads only. *HistoryUpdate* is never used.

```toml
[source]
queue_size = 1000        # changes per tag asked of the server; it may grant fewer
session_timeout_s = 300  # how long the server is asked to hold the session; it may grant less
```

At 1 change a second, a queue of 1000 covers about 16 minutes, but only if the server grants both the queue and a
session that long. Give the collector's user *HistoryRead* where the server keeps history.

### What each server supports

Checked 2026-12-24 against public pages. "Not verified" means we found no statement we could open; test on site.

| Server | HistoryRead | Queue / session | Source |
|---|---|---|---|
| KEPServerEX | No (vendor community reply, 21 Nov 2023) | data queue 1 to 100, default 2; retransmit queue default 10; session timeout defaults 15 s min, 60 s max | [community](https://community.ptc.com/t5/Kepware/KEPServerEX-OPC-UA-Client-Historical-Access/td-p/912857), [help](https://support.ptc.com/help/kepware/kepware_server/en/kepware/server/project-properties-opc-ua.html) |
| Ignition | No (staff forum reply; may predate 8.3) | queue not verified; durable subscriptions not planned (21 Jul 2025) | [history](https://forum.inductiveautomation.com/t/integration-of-opc-ua-ha-historical-data/90213), [durable](https://forum.inductiveautomation.com/t/opc-ua-durable-subscription-support-plan/108714) |
| Siemens S7-1500 / 1200 built-in | Not verified | Not verified | none opened |
| Rockwell Logix 5380 / 5580, FactoryTalk Linx Gateway | Not verified | Not verified | [manual 1756-UM023](https://literature.rockwellautomation.com/idc/groups/literature/documents/um/1756-um023_-en-p.pdf), not opened |
| Mitsubishi iQ-R RD81OPC96 | Not verified | Not verified | [manual](https://dl.mitsubishielectric.com/dl/fa/document/manual/plc/sh082679eng/sh082679enga.pdf), not opened |
| Mitsubishi iQ-F FX5-OPC | Not verified | monitored item queue 1 | [OPC Foundation listing](https://opcfoundation.org/products/view/melsec-iq-f-series-opc-ua-server-module) |

With KEPServerEX defaults or a queue of 1, expect a gap after most drops: raise the queue and session limits on the
server, or read a historian and backfill.
