# Connect AVEVA / OSIsoft PI (PI Web API)

GET requests only: the collector's HTTP client refuses any other verb before it leaves the host.

## PI identity
Create a PI identity (or map a Windows / Kerberos user) with **Read** on the PI Data Archive points you need
and **no Write**. In PI Web API, allow that user Basic auth (or put PI Web API behind your reverse proxy with
Kerberos). The collector uses:

* `GET /dataservers` and `GET /dataservers/{webId}/points` to browse,
* `GET /points?path=...` and `GET /streams/{webId}/value` to read,
* `GET /streams/{webId}/recorded?startTime=...` every `poll_seconds` for new values.

## Config
```toml
[source]
kind = "pi"
base_url = "https://pi-web.plant.local/piwebapi"
username = "PLANT\\svc-controls-ro"
password_env = "PI_PASSWORD"
data_server = "PIDA01"            # optional: only this data archive
name_filter = "Line1.*"           # optional: points to list in the wizard
poll_seconds = 10
```

Digital state values (`{"Name": "Running"}`) are read as their name, so the run-state map can say
`running = ["Running"]`.
