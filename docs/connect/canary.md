# Connect a Canary historian

GET requests only, to the Canary read API (v2) with a **read-only API token**.

## Token
In Canary Admin: *Views › Configuration › API Tokens* → new token, scoped to the views / datasets of the line,
read only. Put it in an environment variable on the collector host.

The collector uses `GET /browseTags`, `GET /getLiveData` and `GET /getTagData` (polled every `poll_seconds`).
Values with OPC quality below 192 (Good) are skipped.

## Config
```toml
[source]
kind = "canary"
base_url = "https://canary.plant.local:55236/api/v2"
token_env = "CANARY_API_TOKEN"
path = "Plant1.Line1"         # where to browse from
poll_seconds = 10
```
