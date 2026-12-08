# Connect an MES (Ignition, FactoryTalk, any other): REST export or SQL view

The MES already knows machine states, counts and fault codes. The collector reads an export the MES team
publishes; it never calls anything that changes the MES.

## REST export (GET only)
The endpoint returns a JSON list of records (optionally under a key such as `items`) and accepts
`since=<ISO time>` so a poll only returns new records.

| profile | record fields |
|---|---|
| `ignition` | WebDev endpoint over tag history: `tagPath`, `value`, `timestamp` (epoch ms) |
| `factorytalk` | ProductionCentre / Optix REST export: `Name`, `Value`, `TimeStamp` |
| `generic` | `address`, `value`, `ts` (override any with `address_field`, `value_field`, `ts_field`) |

```toml
[source]
kind = "mes_rest"
base_url = "https://mes.plant.local"
path = "/system/webdev/mes/line1-status"
profile = "ignition"
token_env = "MES_TOKEN"            # sent as a Bearer token; or username + password_env for Basic
records_path = ""                  # "items" if the list sits under a key
poll_seconds = 15
```

## SQL view (SELECT only)
Ask the MES team for a reporting view and a login with `SELECT` on that view only. The query goes on the
collector's allow list (a file plant IT owns); anything that is not a single SELECT is refused before it runs,
and every query runs in a read-only transaction that is rolled back.

```toml
# allow_list.toml
[queries.line_status]
sql = "SELECT TagName AS address, EventTime AS ts, Value AS value FROM mes.v_line_status WHERE EventTime > :since"
params = ["since"]
max_rows = 50000
```
```toml
[source]
kind = "mes_sql"
dialect = "mssql"                  # mssql | postgres | mysql | sqlite
dsn_env = "MES_SQL_DSN"            # the ODBC / libpq connection string, on this host only
allow_list = "allow_list.toml"
query = "line_status"
shape = "long"                     # long: (address, ts, value) rows; wide: ts + one column per signal
```
