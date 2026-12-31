# Security overview (for plant IT and OT security)

This document explains what Controls Lifecycle (Racklore) touches, what leaves the plant, where it
is stored, how long it is kept and how it is protected. Each technical statement names the file or
test that implements it, so your team can check it. Where something is not built, we say so.
We hold **no security certification today** (no SOC 2, no ISO 27001). SOC 2 is planned; see
`docs/pilot/security-questionnaire.md`, section A. Last checked against the code: 2026-12-21.

Paths are relative to the repository root. `tests/security/test_pilot_docs.py` fails when a file
cited here no longer exists.

## 1. What the product works with

The product covers **all plant equipment**, not only PLCs. It starts from files the plant already has:

| Input | Typical source | How it arrives | Code |
|---|---|---|---|
| Asset / equipment list | IBM Maximo, SAP PM, Fiix, or any CSV / Excel list | Browser upload | `packages/parser/src/parser/assets` |
| PLC project exports | Studio 5000 `.L5X`, TIA Portal `.aml`, GX Works2/3 `.csv` | Browser upload, or the optional on-site collector | `packages/parser/src/parser`, `services/collector/src/collector/scanner.py` |
| OEM manuals and spare-parts lists | PDF | Browser upload | `packages/parser/src/parser/documents/pdf.py` |
| Nameplate photos | JPEG / PNG / WebP | Browser upload | `packages/ai/src/ai/features/nameplate.py` |

Every picture uploaded (nameplate, capture, ticket, handover, rounds, documents) is written again
from its pixels before it is stored: location (GPS), camera data, comments and embedded thumbnails are
gone, and it is turned the right way up first. HEIC, AVIF, TIFF and camera raw are refused because
they cannot be cleaned here.

Pictures **inside** a PDF, Word, Excel or PowerPoint upload also lose their location, author, camera and comment
records, without being drawn again, so the file opens the same (`packages/parser/src/parser/core/documents.py`,
`packages/parser/tests/test_clean_documents.py`). In Office files this covers JPEG and PNG pictures; in a PDF, JPEG
pictures stored as they are (the usual case for scans and inserted photos). We do **not** clean: signed or
password-protected files; pictures a PDF has compressed a second time or keeps in another format; GIF, TIFF, EMF and
WMF pictures; files embedded inside files; the old .doc, .xls and .ppt formats; a document's own properties (its
author and title) or separate metadata records; and documents stored before this change.

A manual that is only pictures (a scan) is read by an OCR program (Tesseract) inside our own worker: the page is not
sent to any outside service or AI model. Every value read this way waits for a person's yes, with a picture of the
place it came from. Pictures stored
before this are cleaned once by `scripts/clean_stored_images.py`, which reports how many it changed
(`packages/parser/src/parser/core/images.py`, `tests/e2e/test_clean_photos.py`).
| Storeroom list and work-order history | CSV | Browser upload, or an optional read-only CMMS connection (section 2) | `packages/parser/src/parser/workorders` |

People also type records into the product (stops, fixes, shift notes, procedures). Some optional
features read live values from equipment or connect to chat tools; all are off until someone sets
them up. `docs/pilot/data-request.md` lists what to export for a pilot and what to strip first.

## 2. Read-only toward plant systems

The rule is **no code writes to a PLC, robot, HMI, MES or CMMS**. A pilot needs no connection to any
of them: a person exports a file and uploads it. These optional connections exist, and each can only read:

| Claim | Evidence |
|---|---|
| The rule is written down and binds all code. | `CLAUDE.md`, `docs/security/read-only.md` |
| Uploading a file is enough; export folders are opened read-only and files are never moved, changed or deleted. | `services/collector/src/collector/scanner.py`, `docs/collector.md` |
| Optional PLC reads (Rockwell, Siemens, Mitsubishi, Modbus) have no write method. | `services/collector/src/collector/sources/plc/base.py`, `services/collector/tests/sources/plc/test_plc_no_writes.py` |
| Optional OPC UA reads refuse a user that could write a mapped node. | `services/collector/src/collector/opcua/readonly.py`, `services/collector/tests/opcua/test_opcua_readonly.py` |
| Optional MQTT is subscribe-only. | `services/collector/src/collector/mqtt/client.py`, `services/collector/tests/mqtt/test_mqtt_broker.py` |
| Optional plant SQL is `SELECT` only, from an allow list. | `services/collector/src/collector/sql/guard.py`, `services/collector/tests/sql/test_sql_source.py` |
| Optional MES export reading uses `GET` or `SELECT` only. | `services/collector/src/collector/sources/mes.py` |
| Optional CMMS connections (MaintainX, Fiix) only read; anything that could write is refused before it is sent. | `packages/parser/src/parser/cmms/transport.py`, `packages/parser/tests/cmms/test_clients.py` |
| The collector listens on no port. | `services/collector/tests/test_no_listener.py` |
| No AI feature can act on plant systems. | `docs/security/read-only.md`, `packages/ai/src/ai/features/copilot/tools.py` |

## 3. Data flow and where data lives

```mermaid
flowchart LR
  subgraph Plant["Plant (customer)"]
    USER["Plant user<br/>browser"]
    COL["Collector (optional)<br/>Windows service<br/>outbound only"]
  end
  NET["Netlify<br/>web app code"]
  API["Render<br/>API + background jobs<br/>(US East, Virginia)"]
  DB[("Supabase Postgres<br/>row-level security")]
  ST[("Supabase Storage<br/>private bucket")]
  AUTH["Supabase Auth<br/>sign-in"]
  LLM["AI provider<br/>(AI features only)"]

  USER -- "loads the app (HTTPS)" --> NET
  USER -- "signs in (HTTPS)" --> AUTH
  USER -- "uploads and reads data (HTTPS + token)" --> API
  COL -- "HTTPS 443, API key" --> API
  API --> DB
  API --> ST
  API -. "only what an AI feature needs (section 6)" .-> LLM
```

The browser sends data **directly to the API on Render**; uploaded files and records do not pass
through Netlify.

| Component | Provider | What it holds | Evidence |
|---|---|---|---|
| Web app | Netlify | App code only | `apps/web/netlify.toml`, `apps/web/lib/api/client.ts` |
| API and jobs | Render (region `virginia`) | Nothing permanent. Jobs run in the API process; job status is kept in memory and lost on restart. | `infra/render/render.yaml`, `services/api/src/api/core/inline_jobs.py` |
| Database | Supabase Postgres | All your records: equipment, work, people's names and emails, AI usage counts | `db/migrations` |
| Files | Supabase Storage (private bucket `documents`) | Uploaded files and photos, under a `<tenant_id>/` folder | `packages/jobqueue/src/jobqueue/storage_s3.py`, `docs/runbooks/deploy-free.md` |
| Sign-in | Supabase Auth | User email, sign-in records | `docs/auth.md` |

The Supabase project region is fixed when the project is created; we tell you the region in writing
before the pilot starts.

**The whole uploaded file is kept, not only the extracted part list.** An `.L5X` export includes
program logic and tag names; a manual may be confidential to the OEM. Upload only what the pilot needs.

## 4. Encryption

| Path | Protection | Evidence |
|---|---|---|
| Browser to Netlify, Render and Supabase | HTTPS (TLS) | `docs/security/encryption.md` |
| Collector to API | HTTPS. `http://` is refused unless a lab-only setting allows it. | `services/collector/src/collector/config.py`, `services/collector/src/collector/client.py` |
| API to Supabase | TLS to Postgres and to the Storage endpoint | `docs/runbooks/deploy-free.md` |
| Database and files at rest | Encrypted by Supabase (the provider's control, not our code) | [supabase.com/security](https://supabase.com/security) |
| API keys and invite tokens | Stored only as SHA-256 hashes | `services/api/src/api/core/auth.py`, `packages/store/src/store/tenants.py` |

Customer-managed encryption keys are not supported on this stack.

## 5. Tenant isolation (row-level security)

Each customer is a tenant. **The database enforces isolation, not only application code.**

| Claim | Evidence |
|---|---|
| Every table with a `tenant_id` has row-level security and a policy; a test fails otherwise. | `db/tests/test_migrations.py` |
| User requests run in a database session bound to the caller's tenant. | `packages/store/src/store/session.py` |
| The tenant comes from the verified sign-in token or API key, never from the request body or URL. | `services/api/src/api/core/auth.py`, `docs/security-review-2026-12.md` |
| Tests show tenant B cannot read tenant A through the repositories. | `packages/store/tests/test_store_repos_db.py` |
| A file reference that would leave the tenant's folder is refused. | `packages/jobqueue/src/jobqueue/documents.py` |

## 6. AI usage

**AI proposes; a person confirms; fixed rules decide.**

| Claim | Evidence |
|---|---|
| Parsers, spare matching, risk scores and compatibility verdicts are fixed rules. AI never says a part is compatible or safe to install. | `CLAUDE.md`, `packages/rules/src` |
| A new company starts with AI **off**. Guided setup says what AI does, what is sent and to whom, and an admin turns it on or not. The sample and demo company start on. Companies that existed before this kept their setting. | `db/migrations/0323_ai_off_for_new_companies.sql`, `apps/web/features/onboarding/ai-step.tsx`, `tests/e2e/test_ai_off.py` |
| An admin can turn AI off for the whole company in Settings > Security. Every AI route and background job then refuses before anything is sent, screens say so, rule-based results keep working, and the change is in the audit trail. | `packages/ai/src/ai/core/switch.py`, `services/api/src/api/routes/ai_switch.py`, `tests/e2e/test_ai_off.py` |
| AI features also need the `ai:use` permission, including asset-list clean-up and the manual readers. | `services/api/src/api/routes/assets.py`, `services/api/src/api/routes/manuals.py`, `tests/e2e/test_ai_off.py` |
| The AI usage log stores feature, model, token counts and cost, not the prompt or the reply. | `db/tests/test_migrations.py` |

Text that AI drafts, suggestions waiting for review, and questions asked in connected chat tools are
saved as your company's records.

We do not train or fine-tune models. The provider is **OpenAI or Anthropic** (`packages/ai/src/ai/core/config.py`);
which one your pilot uses is agreed in writing, and its API terms on training and retention apply
([OpenAI](https://openai.com/enterprise-privacy/), [Anthropic](https://privacy.anthropic.com/)).
With no provider configured, nothing is sent.

### What is sent to the provider

Only when someone uses the feature, or when the feature's own automatic step runs (for example a
summary when an incident is resolved). **Prompts are not scrubbed:** text your people typed, including
names, goes as written. Do not rely on AI features being free of personal or confidential data.

| Kind of feature | What can be sent | Code |
|---|---|---|
| Imports: asset-list clean-up, column mapping | Rows the rules could not read (description, manufacturer, model, category); column headers with a few sample values | `packages/ai/src/ai/features/asset_normalize.py`, `packages/ai/src/ai/features/table_mapping` |
| Manual readers: parts, fault codes, PM tasks | Lines of the manual | `packages/ai/src/ai/features/manual_parts.py`, `packages/ai/src/ai/features/troubleshoot` |
| Nameplate reader | The photo, with its location and camera data already removed, and an optional hint. Whatever is visible in the picture goes. | `packages/ai/src/ai/features/nameplate.py` |
| Assistants: copilot, line questions, troubleshooting, voice | The question and history, and the records looked up to answer it: devices (including IP addresses), parts and stock, work orders, manual text, PLC rung text and tag values, names | `packages/ai/src/ai/features/copilot`, `packages/ai/src/ai/features/line_assistant`, `packages/ai/src/ai/features/troubleshoot` |
| Incidents and reports: summaries, job briefs, 8D, SOP drafts, shift reports | The incident's timeline, fixes, handover notes and the names in them | `packages/ai/src/ai/features` |
| PLC code help: change summaries, rung explanations | Rung text, comments, tags, live values, I/O addresses | `packages/ai/src/ai/features` |
| Buying: supplier quote reading | The supplier's reply email | `packages/ai/src/ai/features` |
| Planning: migration plan, proposals, roadmap summary | Device records, candidate parts and rule verdicts, costs, downtime | `packages/ai/src/ai/features/migration/plan.py` |
| Chat tools (Slack, Teams), if you connect them | The message and machine names. Anyone in a connected channel can trigger this. | `services/api/src/api/routes/chat.py` |

Never sent: whole export files, API keys and passwords.

## 7. Authentication and access

| Who | How | Evidence |
|---|---|---|
| Plant users | Supabase Auth: email link or Google sign-in. The API checks signature, expiry, audience and issuer and pins the algorithm. | `services/api/src/api/core/auth.py`, `docs/auth.md` |
| Single sign-on (OpenID Connect) | Microsoft Entra ID or Google Workspace per company domain; can be made required | `services/api/src/api/core/sso.py`, `docs/security/sso.md` |
| Collector | API key made by a tenant admin, shown once, stored hashed, scoped, revocable | `services/api/src/api/routes/api_keys.py` |
| Roles and permissions | `owner`, `admin`, `member`; each protected route names a permission | `docs/auth.md`, `services/api/src/api/core/auth.py` |
| Our staff | Production secrets live only in the Render, Netlify and Supabase dashboards. The people with access are named in the pilot agreement. | `docs/runbooks/deploy-free.md` |

**SAML SSO is not built for pilots, and MFA is not enforced.** There is SAML settings code, checked
only against a mock identity provider (`tests/e2e/test_it_security_pack.py`); no real SAML sign-in has been
run, so do not plan on it. MFA comes only from your identity provider when you sign in through it.

### Who can change what

Every route that changes something is in one group, listed in `services/api/src/api/core/write_rules.py` and enforced by
one guard on every request (`services/api/tests/test_write_rules_roles.py`). A route with no group fails the build
(`services/api/tests/test_write_route_permissions.py`, which also generates the table below).

* A person's permissions come from the **job** an owner or admin gave them (or their identity provider): Operator,
  Technician, Supervisor, Engineer, Manager, Quality or Controls. A member without a job has floor work only.
* What a person **sees** is their own choice (their view). Changing it never changes what they may do, and no route lets
  a member give themselves a job (`tests/e2e/test_job_is_given.py`; the database refuses it too).
* Someone who is on lines only as operator or viewer gets no plant setup, whatever their job. "Viewer" is a company role
  that only reads.
* An admin can take a permission away from a role in Settings > Permissions, never add one.
* API keys and service principals are decided by their scopes.

<!-- write-access:start (generated, do not edit) -->

| What can be changed | Owner, admin | Manager | Technician | Supervisor, engineer | Quality | Controls | Operator, or no job yet | Viewer | Routes: areas |
|---|---|---|---|---|---|---|---|---|---|
| Company setting: change company settings | yes | no | no | no | no | no | no | no | 85: ai switch, ai usage, api keys, audit, case studies, chat, contribution, data lifecycle, data retention, embed, integrations, it review, kpi library, line book, line hub, line members, moc, notifications, oem, papercuts, partners, person onboarding, personas, plans, references, report schedules, sandbox, sidebar, tenant admin, v1 webhooks |
| Company setting: manage links that need no login | yes | no | no | no | no | no | no | no | 2: permissions |
| Company setting: change who can do what | yes | no | no | no | no | no | no | no | 23: access, collector fleet, org, permissions, rollup, security routes |
| Plant setup: edit live connections | yes | yes | no | no | no | yes | no | no | 11: connections, signal groups, source clock |
| Plant setup: edit plant settings | yes | yes | no | no | no | no | no | no | 24: go live, kpi check, loss tree, one source, pilot, pilot ready, plans, plants |
| Plant setup: import plant data files | yes | yes | yes | yes | yes | yes | no | no | 17: assets, day one, hmi, ingest, jobs, known names, kpis, machine ingest, migration, process, table import, work orders |
| Plant setup: set quality limits and baselines | yes | yes | no | yes | yes | yes | no | no | 3: process |
| Plant setup: set up lines, stations and machines | yes | yes | yes | yes | no | yes | no | no | 61: alerts quality, bulk, changeovers, day one, draft layout, floor, hmi, layout, layout import, line 3d, line setup, line sim, machine models, machine sizes, machines, plant map, plants, shifts, sops, v1 assets |
| Plant setup: edit maintenance plans and machine records | yes | yes | yes | yes | no | yes | no | no | 50: bulk, bulletins, cad, day one, library, loto, machine record, manuals, plc versions, pm, rounds, sops, troubleshoot, usage meters |
| Plant setup: publish a line's layout | yes | yes | yes | yes | no | yes | no | no | 2: layout |
| Plant setup: manage spares, stock and buying | yes | yes | yes | yes | no | yes | no | no | 20: sourcing, spares book, storeroom, storerooms v3 |
| Plant setup: edit projects | yes | yes | no | yes | no | yes | no | no | 40: changeovers, department work, line sim, migration, person onboarding, project board, project health, projects, proposals, roadmaps |
| Plant setup: edit teams, routing rules and owners | yes | yes | no | no | no | no | no | no | 8: routing |
| Floor work | yes | yes | yes | yes | yes | yes | yes | no | 136: alerts, alerts quality, alerts rules, carry, changeovers, day one, derived stops, fault history, floor, handover, hmi, incidents, input checks, job notes, jobs, kpi check, kpi library, library, line 3d, line book, line hub, line sim, loto, machine help, machine tests, manuals, moc, partners, pilot, plans, plc versions, problem reports, review, risk, rounds, routing, shifts, sop from fix, sops, spares book, stop reasons, suggestions, ticket views, tickets, troubleshoot, usage meters, voice, walkdowns, weekly review meeting, work orders |
| Floor work: edit general line-book sections | yes | yes | yes | yes | yes | yes | yes | no | 6: line book |
| Floor work: propose a change to a controlled section | yes | yes | yes | yes | yes | yes | yes | no | 5: line book |
| Floor work: post a project status | yes | yes | yes | yes | yes | yes | yes | no | 2: project board, projects |
| Floor work: assign or reassign a ticket | yes | yes | yes | yes | no | yes | yes | no | 5: routing, tickets |
| Floor work: comment on a ticket | yes | yes | yes | yes | yes | yes | yes | no | 8: department work, ticket files, tickets |
| Floor work: create a ticket | yes | yes | yes | yes | yes | yes | yes | no | 6: department work, ticket files, tickets, weekly review meeting |
| Own record | yes | yes | yes | yes | yes | yes | yes | preferences only | 57: access, admin health, alerts, alerts rules, answer feedback, contribution, floor settings, focus, line 3d, line hub, my lines, my team, notifications, papercuts, person onboarding, personas, report schedules, security routes, sidebar, ticket views, tickets |

| Keeps its own rule | Routes: areas |
|---|---|
| Racklore staff only (the admin API scope, which no company role gets) | 27: admin health, collector fleet, collector releases, loi, oem, pipeline |
| Slack or Teams, checked by their request signature | 2: chat |
| any signed-in person; the route checks their company role | 6: tenants |
| changes nothing: it computes or previews an answer (the API scope decides) | 42: answer feedback, assets, availability, cad, copilot, derived stops, fault history, fault trace, import recheck, input checks, known names, kpi library, kpis, layout import, library, line assistant, loss tree, match, migration, nameplate, plant map, plc versions, pm, process, proposals, retrofit, risk, roadmaps, selection, sourcing, table import, troubleshoot, verdict, what changed, work orders |
| public link: the token in the link (or the rate limit) is the access | 11: case studies, it review, notifications, report schedules, roi, routing, sandbox |
| the equipment builder's own portal roles | 8: oem |
| the on-site collector's API key and its scope | 9: collector fleet, collector ingest, connections, telemetry ops |
| the people named on that record (owner, approver, steward); the server checks | 20: goals, line hub, line members, loss tree, moc |

<!-- write-access:end -->

## 8. Logging and records of use

| Claim | Evidence |
|---|---|
| API logs are JSON lines with request id, tenant id, event, duration and error code; no headers, bodies, file contents, tokens or prompts. | `services/api/src/api/core/logging.py`, `tests/security/test_exposure_and_logs.py` |
| Changes are recorded in an audit trail you can read and export. | `db/migrations/0035_audit.sql`, `services/api/src/api/routes/audit.py` |
| The collector keeps a local log of what it sent or skipped, on your host. | `services/collector/src/collector/audit.py` |
| Product analytics (a count of first steps, to see where new users get stuck) is kept in the user's own browser; nothing is sent to our servers. Each company can switch it off. | `apps/web/features/adoption-funnel/store.ts`, `apps/web/features/adoption-funnel/logic.ts` |

## 9. Export, retention and deletion

| Claim | Evidence |
|---|---|
| An owner or admin exports everything themselves: all your tables and files in one archive, by a signed link that works for 7 days. | `packages/store/src/store/tenant_export.py`, `tests/e2e/test_tenant_lifecycle.py` |
| An owner or admin can ask for the company to be deleted. A second owner or admin must approve, then there is a 7-day hold, then rows and files are deleted and a signed certificate is issued. | `services/api/src/api/routes/tenant_admin.py`, `services/worker/src/worker/jobs_tenant_delete.py`, `tests/e2e/test_tenant_lifecycle.py` |
| Retention can be set: audit trail (7 years by default, at least 1), photos, and machine readings. | `services/api/src/api/routes/data_lifecycle.py`, `services/api/src/api/routes/data_retention.py` |
| Raw machine readings older than your setting (30 days by default, 1 to 60) are removed by a daily job, however they arrived, late and replayed ones included. So one can outlast the setting by up to a day. Hourly figures are built first. Readings from history files you import are not removed by this schedule. Values read over a live connection (OPC UA, MQTT, PLC, historian) go by the same setting; for each signal its newest value and the one in force at the removal line are kept. While a plant PC is cut off for longer than the setting, the last hour received before the outage stays until what it held has arrived and been counted. | `db/migrations/0322_retention_every_row.sql`, `packages/store/tests/timeseries/test_retention_property_db.py`, `tests/e2e/test_zz_live_retention.py` |
| Otherwise records are kept until the company is deleted. | `docs/security/retention-and-deletion.md` |

Backups age out on Supabase's schedule; we tell you the date by which the last one expires. Logs
follow Render's retention. The collector's queue and logs stay on your host.

## 10. Subprocessors

| Subprocessor | What it does for us | Data it handles | Security information |
|---|---|---|---|
| Supabase | Database, file storage, sign-in | All stored data, user emails | [supabase.com/security](https://supabase.com/security) |
| Render | Runs the API and background jobs | All data in transit through the API; logs | [render.com/security](https://render.com/security) |
| Netlify | Serves the web app's code | Page requests (IP address, browser) | [netlify.com/security](https://www.netlify.com/security/) |
| OpenAI or Anthropic (optional) | AI features | Only what section 6 lists | [OpenAI](https://openai.com/security-and-privacy/), [Anthropic](https://trust.anthropic.com/) |

Features you turn on can add others, for example an email service for invites and reports, Slack or
Teams, or your identity provider. We name them in writing before they receive your data.

## 11. Independent checks

| Claim | Evidence |
|---|---|
| Internal attacker-style review with regression tests (XML bombs, token confusion, tenant injection, SSRF, log exposure, spreadsheet formulas). | `docs/security-review-2026-12.md`, `tests/security` |
| Dependencies and container images are scanned, and an SBOM is made per release. | `.github/workflows/security.yml` |
| Untrusted XML is parsed with `defusedxml` only; PDFs are read as text. | `tests/security/test_xml_entities.py`, `packages/parser/src/parser/documents/pdf.py` |

No external penetration test has been done; one is planned and not yet scheduled.

**What we tried ourselves.** In December 2026 we attacked our own platform, started on our own test machines, as a stranger, an operator, another company's admin, and someone holding a stolen, expired or revoked key or a shared link. Every route is walked on each code change; uploads, links, sign-in and the plant PC collector are attacked weekly (`tests/security/break_in/`). We found and fixed: records that could name another company's plant, line, machine or file; a collector key that reached more than a collector uses; spreadsheet formulas in one export; and several requests that made the server fail instead of refusing. Also closed since: a collector key now names the lines it serves and answers only for those; a person named on a ticket, team or incident action must belong to the company; and connecting a chat workspace no longer says whether another company holds it. Keys made before still open every line until your admin ties them (the keys page marks them and proposes the lines they really sent for). Nothing from that round is open. No outside company has tested it yet.
