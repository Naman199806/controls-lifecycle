# Copia integration (brief 114)

Read-only. Racklore reads PLC program revisions from Copia and never writes anything back.

## Where the endpoint details come from
Everything here comes from Copia's published API documentation. Nothing was guessed.

- API reference (OpenAPI 3.1, "Copia API" version 1.9.0): https://app.copia.io/public/api/spec.json
  - Viewer: https://app.copia.io/public/api/v1/index
- Overview: https://docs.copia.io/docs/devicelink/additional-features/copia-api

The adapter keeps every endpoint in one file: `packages/integrations/copia/src/integrations/copia/endpoints.py`.

What the docs say about access:
- Base URL is `https://{Copia URL}/public/api/v1`, by default `https://app.copia.io`.
- Requests send `Authorization: Bearer <token>`. The token is a personal access token or an application token.
- The API is available to Enterprise customers.
- Rate limit: 400 requests a minute, burst 40. Over the limit, Copia returns 429 with `Retry-After`, and we honour it.
- Paging: `page` starts at 1. `limit` defaults to 30 and is capped at 50. Lists return `{data, total_count}`.

## Endpoints used (all GET)
| Endpoint | Token scope | Why |
|---|---|---|
| `/orgs/{org}/repos` | repository read | List source-control repositories to map to machines |
| `/orgs/{org}/repos/{repo}/commits` (`sha`, `since`, `page`, `limit`) | repository read | New revisions: message, author, link |
| `/orgs/{org}/sites` | site read | List DeviceLink sites |
| `/orgs/{org}/sites/{site}/devices` | site read | DeviceLink devices to map to machines |
| `/orgs/{org}/sites/{site}/job_runs` (`projectId`, `status=successful,modified`, `orderByField=ended_at`) | job read | Latest finished backup of a device |
| `/orgs/{org}/sites/{site}/job_runs/{id}/files` (`convert`) | job read | ZIP of the backup. The `.L5X` in it goes to our parser |

Endpoints not used: everything else, and every POST, PUT, PATCH or DELETE. The transport refuses any request that is not a GET to one of the endpoints listed above. A test makes sure of this.

## How it works
1. **Connect.** An admin enters the organization and an optional self-hosted Copia address (https on a DNS name only). The token is stored in Supabase Vault, or the admin names a `PARTNER_*` host secret instead. The token is never returned or logged.
2. **Map.** Each sync lists devices and repositories. A fixed name rule proposes one machine:
   - equal folded names score 1.0;
   - when one name contains the other, the score is 0.8;
   - word overlap counts when it is ≥ 0.6;
   - a proposal is made only when the best machine is unique.

   A person confirms the proposal, picks another machine, or rejects it. Nothing is imported until a person confirms.
3. **Sync.** The job runs daily, and on demand with "Sync now". For each confirmed device:
   - The latest finished job run that is new gives the backup ZIP. Converted files are tried first, raw files second. The ZIP is read with size, entry and ratio limits.
   - The `.L5X` is parsed by our existing parser and recorded as a PLC version with source `sync`.
   - The version is diffed against the previous one and saved as a PLC change (brief 97). The note carries Copia's commit message and author.
4. **View in Copia.** `GET /plc-versions/{id}/copia` returns the commit URL. `features/partners/view-in-copia.tsx` renders the link next to a cited rung or a diff.

Repository links record each new commit (message, author, link) without a program. Copia documents no file download for a commit.

## Open questions for Copia
- **Webhooks.** The API only creates Azure DevOps webhooks. The DeviceLink webhook doc covers Slack. A generic "Copia" webhook is mentioned, but its payload, signing and retries are not documented. Until they are, we sync on a schedule only.
- **Program files for source-control commits.** No endpoint to download a commit's files is documented. Can one be published?
- **Rate limits per token or per org.** Is the 400/min limit shared across a whole organization?
