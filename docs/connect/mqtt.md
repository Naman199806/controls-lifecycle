# Connect MQTT and Sparkplug B

Subscribe-only: the collector's MQTT client has no publish method (it is replaced by one that raises), sets no
will message, and refuses to subscribe to Sparkplug command topics (`NCMD`, `DCMD`) or host `STATE`.

## Broker account
Create a broker user with **subscribe** ACLs only on the topics you need, e.g. `spBv1.0/Plant1/#` or
`plant1/line1/#`, and **no publish** rights at all (HiveMQ: a role with `SUBSCRIBE` only; Mosquitto:
`topic read plant1/#` in the ACL file; EMQX: an ACL rule `{allow, {user, "controls-ro"}, subscribe, [...]}`).

## Config
```toml
[source]
kind = "mqtt"
host = "broker.plant.local"
port = 8883
tls = true
ca_file = "plant-ca.pem"
username = "controls-ro"
password_env = "MQTT_PASSWORD"
topics = ["spBv1.0/Plant1/+/#"]      # Sparkplug B: NBIRTH / DBIRTH / NDATA / DDATA
# plain JSON topics instead:
# topics = ["plant1/line1/+/status"]
# value_path = "value"                # where the value is in the JSON payload ("data.v" for nested)
# ts_path = "ts"                      # ISO time or epoch ms; else the time it arrived
```

Sparkplug metrics appear in the wizard as `group/edge node/device/metric` (aliases are resolved from the birth
certificates). Plain topics appear as the topic itself.

Firewall: collector → broker on 8883 (or 1883 inside a closed network). Collector → API on 443.
