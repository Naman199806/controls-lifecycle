# OEM and integrator portal (brief 100)

Machine builders (OEMs) and system integrators own the manuals, fault codes and know-how; plants own the field
failures. The portal lets an OEM publish to the plants that run its machines, and lets plants that choose to
share give the OEM anonymous field data back. Read-only toward plant systems: nothing here writes to a PLC,
MES or CMMS.

## Two kinds of user, kept apart

| | OEM user | Plant user |
|---|---|---|
| Signs in | Supabase account with **no tenant**; `app_metadata.scopes` holds `oem:read` (and `oem:write` for owners and publishers) | Usual tenant JWT (`plant:read` / `plant:write`) |
| Membership | `oem_member` (owner, publisher, viewer) | `tenant_member` |
| Routes | `/oem/*` (403 for plant tokens: no oem scope) | `/oem-sharing`, `/lines/{id}/oem/*` (401 for OEM tokens: no tenant) |
| Database | RLS through `my_oem_org_ids()`: own org's rows only | RLS through `my_tenant_ids()` |
| Sees tenant tables | **Never** (not a tenant member; RLS returns nothing; tested) | Own tenant only |

An OEM invite cannot be redeemed by an account that belongs to a tenant (`STORE_FORBIDDEN`), so one account is
never both. Other OEMs' orgs, products and drafts are invisible to an OEM user.

## OEM side

- **Signup is invite-only.** An operator calls `POST /oem/orgs {name}` with an admin API key; the response holds
  a one-time owner code (only its sha256 is stored, valid 14 days). The owner enters it at `/oem/join`
  (`POST /oem/invites/redeem`), which activates the org. Owners invite colleagues from the overview.
- **Models** (`oem_product`): the model names as they appear on the nameplate. A plant machine matches when
  `machine.oem` equals the org name and `machine.model` equals the product model (trimmed, case-insensitive).
  Use the full vendor name for the org ("Siemens", not "SIE").
- **Publications** (`oem_publication` + insert-only `oem_publication_version`): a manual (https link, revision,
  pages), a fault-code set (code, meaning, causes, remedy) or a service bulletin (summary, action, severity
  info / advisory / urgent). Draft -> published -> withdrawn. A new version of a published item reaches plants at
  once; old versions stay for the OEM.
- **Bulletin reach.** Publishing a bulletin tells the OEM how many companies run the model, but only from 3 up;
  below that it says "fewer than 3".
- **Field data** (`/oem/field-stats`): see below. "Recompute" runs the stats for the org.

## Plant side

- **Line-first.** `GET /lines/{line_id}/oem/publications` (and `/bulletins`) lists what the builders of that line's
  machines published, with the matched machines. `GET /lines/{line_id}/oem/fault-codes?machine_id=&code=` returns the
  OEM's fault codes for one machine, `origin: "oem"`, `rank: 0`, labelled "Published by &lt;OEM&gt;". They outrank
  codes a rule extracted (1) or AI extracted (2) from a manual (`store.oem.ORIGIN_RANK`).
- **Sharing** (`tenant_oem_share`, settings): off by default; per OEM the plant ticks what it shares:
  failure counts by fault code, part failures (days between replacements of one part number), MTBF, and root-cause
  categories of approved problem reports. **Never shared**: plant, line and machine names, people, free text
  (notes, root-cause text, summaries), documents. `DELETE /oem-sharing/{org_id}` revokes at once; the next
  recompute leaves the plant out.

## Field statistics and the anonymity rule

`rules.anonymise` is a deterministic rule with a cited source (k-anonymity, Sweeney 2002; threshold rule for
frequency tables, Hundepool et al. 2012):

1. Contributions are keyed per **company (tenant)**, so three plants of one company never pass the threshold alone.
2. A model with fewer than **3** contributing companies shows nothing.
3. Each row (fault code; part; MTBF; fault code + 6M category) needs **3 distinct companies**; otherwise it is held
   back and only counted ("suppressed").
4. Keys must be code-shaped (a digit, at most three short tokens, `A-Z 0-9 . _ - /`); parts are normalized base
   catalog numbers; fixes are one of the six 6M categories. Free text is dropped before counting.
5. Typical values are medians of per-company medians (one big plant cannot set the number).

`oem_field_stat` holds aggregates only: no tenant id, a `plant_count >= 3` check, and a key check that refuses
prose. Raw per-company contributions exist only inside `refresh_field_stats` (API process, service role) and are
never stored or returned. Definitions over the window (default 365 days): fault counts = incidents with that fault
code; part interval = days between successive "part used" events of one part number on one machine; MTBF =
machine-days / incidents; fixes = approved problem reports per fault code and root-cause category.

## Web

- `/oem` (overview: publications, models, team), `/oem/publications/new`, `/oem/publications/{id}`,
  `/oem/field-stats`, `/oem/join`. The portal has its own shell (`features/oem/oem-shell.tsx`, `data-bare-page`),
  without the plant navigation.
- Plant components, mounted by their owners: `features/oem/plant-sharing-panel.tsx` (settings) and
  `features/oem/line-oem-panel.tsx` (line tab "From the OEM").

## Not in this brief (integration notes in the PR)

Scopes in `ROUTE_SCOPES`, router registration, the access-token hook that writes OEM scopes, bulletin alerts,
troubleshooting merge of OEM fault codes, a worker job for the nightly recompute.
