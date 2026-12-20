# A year of tags, still fast (brief 293)

Sample data only. 500 tags (50 machines x 10), 90 days, compressed: raw for the 30-day retention window at one reading per
tag per 5 minutes, minute rollups built by the real `refresh_rollups`, hourly rollups for days 31-90.

| Budget (p95) | Read | Last local run (p95) |
|---|---|---|
| < 300 ms | shift inputs (8 h, 100 tags), 30-day trend (10 tags), weekly review (100 tags), shift incl. last hour | 18, 115, 31, 25 ms |

```bash
python -m tests.load.localdb --start
PERF_DATABASE_URL=postgresql://postgres:@127.0.0.1:<port>/perf python -m pytest tests/perf/timeseries -q
```
`PERF_TS_DAYS` shortens the seed (default 90). The seed takes about 5 minutes locally. Never point it at a real database.
