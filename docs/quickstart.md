# Quickstart: local stack with demo data

Five commands from a clean checkout to a populated plant. Everything in `demo/` is synthetic.

## 1. Start the stack

```bash
make up            # postgres, redis, migrate (one-shot), api :8000, worker, web :3000
make logs          # optional: watch until "migrate" exits 0 and the api says it is listening
```

## 2. Seed the demo tenant

```bash
py -3.12 -m venv .venv && .venv/Scripts/pip install -e packages/parser -e packages/store   # once
.venv/Scripts/python scripts/seed_demo.py --database-url postgresql://controls:controls@localhost:5432/controls
```

The script prints the demo tenant and user ids. It creates:

| What | Count | From |
| --- | --- | --- |
| Plant "Demo Plant - Line 3 Bottling" | 1 | - |
| Lines (Filling, End of Line) | 2 | - |
| Machines (Filler, Capper, Case Packer) | 3 | criticality 5/4/3, downtime $12k/$9k/$4k per hour |
| Devices | 14 | `demo/controllers/*` through the real L5X, AML and GX Works2 parsers |
| Storeroom items | 8 | `demo/storeroom.csv` through the real storeroom importer |
| Pending lifecycle proposals | 2 | 1756-ENBT and 1756-L61, waiting in the review queue |

Running it again changes nothing. `--reset` deletes the demo tenant (every row cascades) and seeds
from scratch. `DATABASE_URL` works in place of `--database-url`.

## 3. Open the web app

Go to <http://localhost:3000>.

- **Signed in with Supabase:** log in as the demo user. Its id is the one the seed printed; it is
  the owner of tenant "Demo Bottling Co.".
- **Dev mode (`APP_ENV=dev`, no `SUPABASE_JWT_SECRET`):** the API answers as a fixed dev principal
  rather than as the demo user, so the demo tenant's rows are not visible yet. See "Known gap" below.

## 4. What to click

1. **Plants** → "Demo Plant - Line 3 Bottling". Two lines, three machines, ranked by criticality.
2. **Filler PLC Cell** → its 6 devices from the L5X export (catalog numbers, firmware, slots).
3. **Capper (servo)** and **Case Packer (robot)**: Siemens and Mitsubishi Electric devices from the AML and GX Works2 exports.
4. **Storeroom match** (API only, no web page yet): `POST http://localhost:8000/match` with the
   Filler's devices. Expected:
   - `1756-EN2T` (ENET_Filler): the storeroom only holds a 1756-ENBT/B, a **series mismatch**, flagged, not a spare.
   - `1756-L71` (Filler_L3) and the bowl VFD: **no spare** on the shelf.
   - the rest: **exact** matches.
   API docs: <http://localhost:8000/docs>.
5. **Review queue** (no web page or API route yet): two proposed lifecycle facts (1756-ENBT and
   1756-L61 discontinued) sit in the `extraction` table with `status = 'pending'`, each with its
   evidence. A human approves or rejects; nothing becomes a fact on its own.

`demo/nameplates/*.png` are four nameplate photos for the **Capture** page.

## Known gap

The API's dev principal uses fixed non-UUID ids (`dev-tenant`, `dev-user`), so in dev mode it cannot
see the demo tenant. Until that changes, demo the tenant through Supabase login, or set
`SUPABASE_JWT_SECRET` and sign an HS256 JWT whose `sub` is the demo user id and whose
`app_metadata.tenant_id` is the demo tenant id (see [auth](auth.md)).

## Stop

```bash
make down
```

## See the demo tenant in local dev (no login)
`seed_demo.py` prints `Demo tenant <id>  user <id>`. Put those in `.env` so the dev-mode user acts as the demo tenant:

```
APP_ENV=dev
DEV_TENANT_ID=<demo tenant id>
DEV_USER_ID=<demo user id>
```
Restart the API. The web app (mock mode off, `NEXT_PUBLIC_INGEST_URL` set) now shows the demo plant.

## Seed the hosted staging database (Supabase)
1. Supabase dashboard > Authentication > Users > **Add user** (your email + a password). This is the login you will use.
2. Supabase dashboard > **Connect** > copy the **Session pooler** connection string (IPv4), replace `[YOUR-PASSWORD]`
   with the database password. Keep it in `.env` as `DATABASE_URL=...` (never commit it).
3. From the repo root:
   ```
   pip install -e packages/parser -e packages/store
   python scripts/seed_demo.py --owner-email you@example.com
   ```
   The demo tenant is owned by that user, so signing in to the web app as them shows the demo plant.
