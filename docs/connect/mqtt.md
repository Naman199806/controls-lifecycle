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

## After a dropped link (brief 336)

The collector asks for a **persistent session** and subscribes with QoS 1, so the broker holds messages while it is
away. `persistent_session = false` under `[broker]` switches this off. A broker that refuses the fixed client id gets a
clean session. Only messages published with QoS 1 or 2 are queued. If the session is not there on reconnect, or a
Sparkplug sequence number jumps, the stretch is recorded as a gap.

Sparkplug: a value flagged `is_historical` is stored with its own time and never becomes the current value; one with no
time of its own is not used. A birth message resets the node's aliases. We only listen: we are not a Sparkplug Host
Application and never publish a rebirth request.

The collector acknowledges a message before it is on disk: values in flight when the plant PC loses power can be lost.

| Broker | Queue per offline client | Source (checked 2026-12-24) |
|---|---|---|
| Mosquitto | `max_queued_messages` 1000; `persistence` off by default, so a broker restart loses the queue | [mosquitto.conf](https://mosquitto.org/man/mosquitto-conf-5.html) |
| HiveMQ | 1000; new messages are dropped when full | [configuration](https://docs.hivemq.com/hivemq/latest/user-guide/configuration.html) |
| EMQX | 1000; session expiry 2 h | [MQTT settings](https://docs.emqx.com/en/emqx/latest/configuration/mqtt.html) |
| AWS IoT Core | session expiry 3600 s, adjustable | [limits](https://docs.aws.amazon.com/general/latest/gr/iot-core.html) |

Sparkplug wording was read from the [specification sources](https://github.com/eclipse-sparkplug/sparkplug), not the
released 3.0.0 PDF.
