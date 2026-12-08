# On-site install runbook (single server)

Everything runs on one server inside the plant network: database, sign-in, file storage, API, background
worker and web app. Nothing needs the internet. The only optional outbound connection is an AI provider;
leave `AI_PROVIDER` empty and every AI feature falls back to its manual or rule-based path (the core app,
rules, LOTO, audit trail and evidence export never need AI).

Read-only toward plant systems, always: the product never writes to a PLC, robot, HMI, MES or CMMS. The
on-prem collector (docs/runbooks/collector-install.md) sends data to this server over HTTPS; nothing here
connects to machines.

## 1. Server

| | Minimum | Comfortable (5+ lines) |
|---|---|---|
| CPU / RAM | 4 vCPU / 16 GB | 8 vCPU / 32 GB |
| Disk | 200 GB SSD | 500 GB SSD + backup target |
| OS | Any Linux with Docker Engine 24+ and Compose v2 (Ubuntu 24.04 LTS, RHEL 9) |

Network: allow TCP 443 (and 80 for the redirect) from the plant/office network to the server. No inbound
rule from the internet. Outbound: none, unless you turn AI on (then HTTPS to that provider only).

## 2. Configure

```bash
git clone <your copy of the release> /opt/racklore && cd /opt/racklore/deploy/onprem
cp .env.example .env && chmod 600 .env
openssl rand -hex 32   # -> POSTGRES_PASSWORD
openssl rand -hex 32   # -> JWT_SECRET
```

Make `ANON_KEY` (a public JWT with role `anon`, signed with `JWT_SECRET`):

```bash
docker run --rm -e S="$(grep ^JWT_SECRET .env | cut -d= -f2)" python:3.12-alpine python -c "
import base64,hashlib,hmac,json,os,time
b=lambda d: base64.urlsafe_b64encode(json.dumps(d,separators=(',',':')).encode()).rstrip(b'=')
h,p=b({'alg':'HS256','typ':'JWT'}),b({'role':'anon','iss':'racklore-onprem','iat':int(time.time()),'exp':int(time.time())+10*365*86400})
s=base64.urlsafe_b64encode(hmac.new(os.environ['S'].encode(),h+b'.'+p,hashlib.sha256).digest()).rstrip(b'=')
print((h+b'.'+p+b'.'+s).decode())"
```

TLS: copy the plant's certificate for `SITE_HOST` to `certs/site.crt` and `certs/site.key`, or edit the
Caddyfile to `tls internal` and trust Caddy's root CA on the plant PCs.

## 3. Start

```bash
docker compose up -d --build
docker compose ps            # all healthy; "migrate" exited 0
curl -k https://$SITE_HOST/api/health
```

`migrate` applies `db/migrations` once each (it is safe to re-run) after the sign-in service created its
`auth` schema.

## 4. First company and people

Sign-up is off. Create the first admin with the sign-in service's admin API (from the server):

```bash
SR=$(docker run --rm -e S="$(grep ^JWT_SECRET .env | cut -d= -f2)" python:3.12-alpine python -c "
import base64,hashlib,hmac,json,os,time
b=lambda d: base64.urlsafe_b64encode(json.dumps(d,separators=(',',':')).encode()).rstrip(b'=')
h,p=b({'alg':'HS256','typ':'JWT'}),b({'role':'service_role','exp':int(time.time())+600})
print((h+b'.'+p+b'.'+base64.urlsafe_b64encode(hmac.new(os.environ['S'].encode(),h+b'.'+p,hashlib.sha256).digest()).rstrip(b'=')).decode())")
docker compose exec auth wget -qO- --header "Authorization: Bearer $SR" --header "Content-Type: application/json" \
  --post-data '{"email":"admin@plant.example","password":"<temporary>","email_confirm":true}' http://localhost:9999/admin/users
```

Then sign in at `https://$SITE_HOST`, create the company in onboarding, and invite the team from
Settings > Team. Without SMTP, set `AUTH_AUTOCONFIRM=true` and create each person the same way.

## 5. Backups and retention

`./backup.sh` (cron it nightly) writes a database dump and a tar of stored files to `./backups`, runs the
audit-log retention purge (each company's setting, never under one year), and keeps 30 days of backups.
Copy `./backups` to the plant's backup system.

Restore on a clean server: configure as in step 2, then

```bash
docker compose up -d postgres
docker compose exec -T postgres pg_restore -U racklore -d racklore --clean --if-exists < backups/racklore-<stamp>.dump
docker compose run --rm --no-deps -v "$(pwd)/backups:/backups" --entrypoint sh api \
  -c "tar -C /data -xzf /backups/documents-<stamp>.tar.gz"
docker compose up -d
```

## 6. Upgrade

```bash
git pull && docker compose up -d --build   # migrate applies only new migrations (additive)
```

Take a backup first. Migrations are additive (expand, migrate, contract), so a failed upgrade rolls back by
redeploying the previous release on the same database.

## 7. Turning AI on (optional)

Set `AI_PROVIDER` (`anthropic` or `openai`), its key and optionally `AI_MODEL` in `.env`, allow HTTPS from
the server to that provider only, then `docker compose up -d api worker`. AI proposes and cites; a person
confirms; rules decide. Turning it off again is the same edit with the values emptied.

## 8. Data export and deletion

* A company admin downloads everything from Settings > Audit trail > "Export all company data" (one JSON
  file per table plus stored files; key and token hashes are never exported).
* Deleting a company is an operator action, documented in `docs/compliance/retention.md`.

## Known limits

* The web image bakes `NEXT_PUBLIC_*` values in at build time; `apps/web/Dockerfile` must declare the
  `NEXT_PUBLIC_SUPABASE_URL` and `NEXT_PUBLIC_SUPABASE_ANON_KEY` build args (brief-101 integration note).
* This compose file is validated by `tests/e2e/test_compliance.py` (structure, no cloud endpoints, only the
  proxy published, AI optional). A full `docker compose up` was not run in CI.
