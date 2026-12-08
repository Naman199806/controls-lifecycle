# Selection spec data (brief 79)

`parts.yml` holds spec sheets for sensors and small parts that `rules.selection` matches a
structured requirement against. `schema.json` describes one file (JSON Schema, draft 2020-12).

**Everything here is synthetic.** Catalog numbers start with `SYN-`, every `source` points at
`datasheets.example`, and the numbers are made up to look like typical sensor data. Do not order
from this file. A real catalog import is later work; when it lands it must keep one `source` per
part (the datasheet the numbers came from) because every pass/fail line cites it.

Field notes:

- `range_mm` is the rated sensing range `[min, max]`. The rule wants the required distance inside it
  and gives soft points when it is at most 70 % of `max` (operating reserve).
- `response_ms` is the switching response time. When the requirement gives object speed and gap,
  the rule derives the slowest response allowed (half the time the gap takes to pass).
- `ip` lists every rating on the datasheet. `IP69K` is separate from the IP65..IP68 ladder.
- `lifecycle_status` is the datasheet's status; a confirmed lifecycle record for the plant wins over it.
- `lead_time_days` is optional; `null` means not known.
