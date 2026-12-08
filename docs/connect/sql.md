# Connect a read-only SQL database

For a line status database, a SCADA alarm/event table or a reporting view. Same rules as the MES view:
a login with `SELECT` on the tables / views you need only, queries on the collector's allow list (SELECT only,
checked before they run), each run in a read-only transaction that is rolled back.

```toml
[source]
kind = "sql"
dialect = "postgres"
dsn_env = "LINE_DB_DSN"
allow_list = "allow_list.toml"
query = "signals"            # an allow-listed query taking :since
shape = "wide"               # wide: one row per time, a ts column and one column per signal
ts_column = "sample_time"
poll_seconds = 10
```

Long shape (one row per value) needs `address`, `ts` and `value` columns (rename with `address_column`,
`ts_column`, `value_column`).
