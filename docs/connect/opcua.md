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
